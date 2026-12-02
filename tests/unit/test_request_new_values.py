"""The walk names what a request carries that Latet does not know yet as a new part (``notes/unknown-values-design.md``
§1 and §2): a control value outside its member's list, an ID or a cache key outside the forms with a shape Latet can
name, a model outside the vocabulary in a family Latet reads, a member no profile declares, D6's strings. Under
``unknown_members: check`` each is read by the new rule and passes, save a new model, which is a part there too; under
``ask`` each is a part (``BodyInspection.new_parts``), its texts read with the full detection; under ``refuse`` each is
refused by its kind's code. What stays closed in every mode stays so: discriminators, handling values, stored
resources, new model families."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from latet.gateway import coverage, request_audit
from latet.gateway.body_coverage import (
    _SAFE_CODES,
    CONTROL_VALUES,
    D6,
    NEW_MEMBER_RULE,
    BodyInspection,
    BodyRefused,
    Ledger,
    UnknownMembers,
    inspect_body,
)
from latet.gateway.body_selectors import BodyGrant, BodyGrants, BodySelector, exception_rule
from latet.gateway.new_parts import NewPart
from latet.gateway.routes import DEFAULT_UPSTREAMS
from latet.protocols.base import BodyScan

from .test_request_claude_code_body import ANTHROPIC, claude_code_body
from .test_request_codex_body import UUID7, codex_172_body, codex_body
from .test_request_hermes import CHATGPT, hermes_body
from .test_request_new_members import inspect, refused

MODES: tuple[UnknownMembers, ...] = ("check", "ask", "refuse")
OPENROUTER = next(route for route in DEFAULT_UPSTREAMS if route.name == "openrouter")
# A model outside the vocabulary in OpenAI's family: gpt-6.3-sol is in it (model_ids' Codex 0.172.0 words).
NEW_MODEL = "gpt-6.3-nova"


def _effort(value: Any) -> dict[str, Any]:
    body = codex_body()
    body["reasoning"]["effort"] = value
    return body


def _hermes(body: dict[str, Any], mode: UnknownMembers, **options: Any) -> BodyInspection:
    return inspect_body(body, "responses", CHATGPT, BodyScan(), False, Ledger(), unknown_members=mode, **options)


def _claude_code(body: dict[str, Any], mode: UnknownMembers, **options: Any) -> BodyInspection:
    return inspect_body(body, "anthropic", ANTHROPIC, BodyScan(), True, Ledger(), unknown_members=mode, **options)


def _refused(call: Any, *args: Any, **options: Any) -> BodyRefused:
    with pytest.raises(BodyRefused) as caught:
        call(*args, **options)
    return caught.value


# --- control values ---------------------------------------------------------------------------------------------------


def test_a_new_reasoning_effort_in_each_mode():
    checked = inspect("responses", _effort("ultra"))
    assert checked.problem is None and NEW_MEMBER_RULE in checked.rules and "ultra" in checked.new_members
    assert checked.new_parts == []
    asked = inspect("responses", _effort("ultra"), unknown_members="ask")
    assert asked.new_parts == [
        NewPart("value", "/reasoning/effort", "", "string", "ultra", 5, "responses.reasoning.effort")
    ]
    assert "ultra" in asked.new_members and NEW_MEMBER_RULE not in asked.rules
    error = refused("responses", _effort("ultra"), unknown_members="refuse")
    assert (error.code, str(error)) == ("body-new-value", "request body refused (new value in reasoning control)")
    assert error.safe_code == "body-new-value" and "ultra" not in str(error)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("value", ["ultra high", "u" * 65, "to mario.rossi@acme.com", 3, None, ["ultra"]])
def test_a_value_outside_the_token_grammar_is_refused_in_every_mode(value, mode):
    assert refused("responses", _effort(value), unknown_members=mode).code == "body-control"
    body = codex_172_body()
    body["reasoning"]["context"] = value  # Known before 0.16.0: read as an unknown member then
    assert refused("responses", body, unknown_members=mode).code == "body-control"
    body = claude_code_body()
    body["thinking"]["display"] = value
    assert _refused(_claude_code, body, mode).code == "body-control"


RESOURCES = [
    "conv_68ab12cd",
    "ft:gpt-4o:acme:custom",
    "resp_abc123",
    "urn:acme:payroll",
    "arn:aws:bedrock:us-east-1:12345678:x",
]


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("value", RESOURCES)
@pytest.mark.parametrize("member", ["context", "effort", "service_tier"])
def test_a_token_naming_a_resource_or_a_destination_is_refused_in_every_mode(member, value, mode):
    """A stored resource's id, an account's model or a URI is never a new value, read as a member no profile declares
    is read (``new_members.refusal``), before any part is made: a control value outside its list, in every mode."""
    seen: list[NewPart] = []
    body = codex_172_body()
    if member == "service_tier":
        body["service_tier"] = value
    else:
        body["reasoning"][member] = value
    error = refused("responses", body, unknown_members=mode, observe_part=seen.append)
    assert error.code == "body-control" and value not in str(error) and seen == []


@pytest.mark.parametrize("value", ["XHIGH", "high123456789"])
def test_a_token_no_card_can_show_is_refused_under_ask(value):
    """A control value is approved exactly, by its value: one a card cannot show (capitals, a run of more than 8 digits)
    gets no part, and is refused under ``ask`` as under ``refuse``; under ``check`` it passes, read by the new rule."""
    checked = inspect("responses", _effort(value))
    assert checked.problem is None and value in checked.new_members
    for mode in ("ask", "refuse"):
        error = refused("responses", _effort(value), unknown_members=mode)
        assert error.code == "body-new-value" and value not in str(error)


@pytest.mark.parametrize("mode", MODES)
def test_every_control_value_is_known_by_its_rule(mode):
    assert set(CONTROL_VALUES) == {
        "anthropic.output_config.effort",
        "anthropic.context_management.keep",
        "anthropic.tool_result.error_code",
        "anthropic.thinking.display",
        "responses.action.button",
        "responses.item.status",
        "responses.message.phase",
        "request.service_tier",
        "responses.truncation",
        "responses.reasoning.effort",
        "responses.reasoning.summary",
        "responses.reasoning.context",
        "responses.text.verbosity",
        "embeddings.encoding_format",
        "gemini.taskType",
    }
    # Each known value passes in every mode, with no part.
    for value in CONTROL_VALUES["responses.reasoning.effort"]:
        inspection = inspect("responses", _effort(value), unknown_members=mode)
        assert inspection.problem is None and inspection.new_parts == []


def _claude_code_places() -> list[tuple[str, str, Any, str]]:
    """Anthropic's effort at its three places, and the other Claude Code control values: (place, edit, rule)."""

    def top(body: dict[str, Any]) -> None:
        body["output_config"]["effort"] = "ultra"

    def system(body: dict[str, Any]) -> None:
        body["messages"][1]["output_config"]["effort"] = "ultra"

    def fallback(body: dict[str, Any]) -> None:
        body["fallbacks"] = [{"model": "claude-sonnet-4-5", "output_config": {"effort": "ultra"}}]

    def keep(body: dict[str, Any]) -> None:
        body["context_management"]["edits"][0]["keep"] = "ultra"

    def display(body: dict[str, Any]) -> None:
        body["thinking"]["display"] = "ultra"

    return [
        ("/output_config/effort", "", top, "anthropic.output_config.effort"),
        ("/messages/*/output_config/effort", "message:system", system, "anthropic.output_config.effort"),
        ("/fallbacks/*/output_config/effort", "", fallback, "anthropic.output_config.effort"),
        ("/context_management/edits/*/keep", "", keep, "anthropic.context_management.keep"),
        ("/thinking/display", "", display, "anthropic.thinking.display"),
    ]


@pytest.mark.parametrize(("place", "holder", "edit", "rule"), _claude_code_places(), ids=lambda value: str(value)[:32])
def test_claude_code_s_new_control_values_in_each_mode(place, holder, edit, rule):
    body = claude_code_body()
    edit(body)
    checked = _claude_code(copy.deepcopy(body), "check")
    assert checked.problem is None and NEW_MEMBER_RULE in checked.rules and D6 not in checked.rules
    asked = _claude_code(copy.deepcopy(body), "ask")
    assert asked.new_parts == [NewPart("value", place, holder, "string", "ultra", 5, rule)]
    assert _refused(_claude_code, body, "refuse").code == "body-new-value"


def test_a_provider_item_s_new_control_value_keeps_the_item_s_bounds():
    """``button``, in a computer action the provider ran: a new value is a part there too, within the item's bounds
    (``new_members.PROVIDER_LEAVES`` leaves in all of its unknown members and new values)."""
    body = codex_body()
    action = {"type": "click", "x": 1, "y": 2, "button": "middle"}
    body["input"].append({"type": "computer_call", "id": "cu_1", "call_id": "call_1", "action": action})
    asked = inspect("responses", copy.deepcopy(body), unknown_members="ask")
    assert asked.new_parts == [
        NewPart("value", "/input/*/action/button", "computer_call:", "string", "middle", 6, "responses.action.button")
    ]
    assert inspect("responses", copy.deepcopy(body)).problem is None
    over = copy.deepcopy(body)
    extra = {f"x{index}": index for index in range(32)}  # the item's 32 leaves: the new value is past them
    over["input"][-1]["action"] = {"type": "click", "x": 1, "y": 2, **extra, "button": "middle"}
    for mode, code in [
        ("check", "body-control"),
        ("ask", "body-control"),
        ("refuse", "body-unknown-member-no-exception"),
    ]:
        assert refused("responses", copy.deepcopy(over), unknown_members=mode).code == code


def _closed() -> list[tuple[str, str, dict[str, Any], bool]]:
    """A discriminator or a handling value outside its list: (name, protocol, body, verify)."""
    item = codex_body()
    item["input"].append({"type": "brand_new_item", "id": "msg_1"})
    role = {"model": "gpt-4o", "messages": [{"role": "narrator", "content": "hello"}]}
    source = {"type": "base64", "media_type": "image/avif", "data": "AAAA"}
    media = claude_code_body()
    media["messages"][0]["content"].append({"type": "image", "source": source})
    detail = codex_body()
    image = {"type": "input_image", "image_url": "data:image/png;base64,AAAA", "detail": "ultra"}
    detail["input"][-1]["content"].append(image)
    version = claude_code_body()
    version["anthropic_version"] = "bedrock-2026-11-29"
    return [
        ("item type", "responses", item, False),
        ("role", "chat", role, False),
        ("media type", "anthropic", media, True),
        ("detail", "responses", detail, False),
        ("anthropic_version", "anthropic", version, True),
    ]


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize(("name", "protocol", "body", "verify"), _closed(), ids=lambda value: str(value)[:16])
def test_discriminators_and_handling_values_stay_closed(name, protocol, body, verify, mode):
    error = refused(protocol, copy.deepcopy(body), verify=verify, unknown_members=mode)
    assert not error.code.startswith("body-new-") and error.code != "body-unknown-member"


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("role", ["tools", "assistant"])
def test_the_tools_item_role_is_closed_again(role, mode):
    body = codex_172_body()
    body["input"][0]["role"] = role
    assert refused("responses", body, unknown_members=mode).code == "body-control"


# --- IDs and cache keys -----------------------------------------------------------------------------------------------

NEW_ID = "toolcallx_" + UUID7


def test_a_new_id_shape():
    body = codex_body()
    body["input"][0]["id"] = NEW_ID
    checked = inspect("responses", copy.deepcopy(body))
    assert checked.problem is None and checked.new_parts == []
    # Read by the new rule as every new value is (design §1), its pass named.
    assert NEW_ID in checked.new_members and NEW_MEMBER_RULE in checked.rules
    assert checked.new_member_refusal == ("input item", False)
    asked = inspect("responses", copy.deepcopy(body), unknown_members="ask")
    assert asked.new_parts == [
        NewPart("id", "/input/*/id", "message:developer", "string", "toolcallx_<uuid>", len(NEW_ID), "responses.id")
    ]
    assert NEW_ID in asked.new_members
    error = refused("responses", body, unknown_members="refuse")
    assert (error.code, str(error)) == ("body-new-id", "request body refused (new ID form in input item)")
    assert NEW_ID not in str(error)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("value", ["thread_" + "A1b2" * 6, "a.b.c", "file-" + "A1b2" * 6, "vlt_" + "a1" * 12])
def test_a_denied_prefix_and_a_shapeless_id_stay_refused(value, mode):
    body = codex_body()
    body["input"][0]["id"] = value
    inspection = inspect("responses", body, unknown_members=mode)
    assert inspection.problem == "request body refused (correlation identifier)" and inspection.new_parts == []


@pytest.mark.parametrize("mode", MODES)
def test_a_reference_still_needs_its_declaration(mode):
    output = {"type": "function_call_output", "call_id": NEW_ID, "output": "done"}
    body = codex_body()
    body["input"].append(output)
    if mode == "refuse":
        assert refused("responses", copy.deepcopy(body), unknown_members=mode).code == "body-new-id"
    else:
        inspection = inspect("responses", copy.deepcopy(body), unknown_members=mode)
        assert inspection.problem == "request body refused (correlation reference)"
    call = {"type": "function_call", "call_id": NEW_ID, "name": "exec_command", "arguments": "{}"}
    body["input"].insert(-1, call)
    if mode == "refuse":
        assert refused("responses", body, unknown_members=mode).code == "body-new-id"
    elif mode == "check":
        assert inspect("responses", body).problem is None
    else:
        inspection = inspect("responses", body, unknown_members=mode)
        assert inspection.new_parts == [
            NewPart("id", "/input/*/call_id", "function_call:", "string", "toolcallx_<uuid>", 46, "responses.id"),
            NewPart(
                "id", "/input/*/call_id", "function_call_output:", "string", "toolcallx_<uuid>", 46, "responses.id"
            ),
        ]
        assert inspection.problem is None


def test_a_new_cache_key_shape():
    key = "pcx_" + "0f" * 16
    checked = _hermes(hermes_body(prompt_cache_key=key), "check")
    assert checked.problem is None and checked.new_parts == []
    assert key in checked.new_members and NEW_MEMBER_RULE in checked.rules
    asked = _hermes(hermes_body(prompt_cache_key=key), "ask")
    assert asked.new_parts == [
        NewPart("cache-key", "/prompt_cache_key", "", "string", "pcx_<hex:32>", 36, "responses.prompt_cache_key")
    ]
    error = _refused(_hermes, hermes_body(prompt_cache_key=key), "refuse")
    assert (error.code, str(error)) == ("body-new-cache-key", "request body refused (new cache key form in top-level)")


@pytest.mark.parametrize("mode", MODES)
def test_a_cache_key_with_no_shape_and_a_response_id_stay_closed(mode):
    inspection = _hermes(hermes_body(prompt_cache_key="pck_mario.rossi"), mode)
    assert inspection.problem == "request body refused (prompt_cache_key)" and inspection.new_parts == []
    inspection = _hermes(hermes_body(previous_response_id="pcx_" + "0f" * 16), mode)
    assert inspection.problem == "request body refused (previous_response_id)" and inspection.new_parts == []


# --- models -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["check", "ask"])
def test_a_new_model_is_a_part_under_check_too(mode):
    body = codex_body()
    body["model"] = NEW_MODEL
    inspection = inspect("responses", body, unknown_members=mode)
    assert inspection.new_parts == [NewPart("model", "/model", "", "string", NEW_MODEL, 12, "model.openai")]
    assert inspection.problem is None and NEW_MODEL in inspection.new_members


def test_a_new_model_is_refused_under_refuse():
    body = codex_body()
    body["model"] = NEW_MODEL
    error = refused("responses", body, unknown_members="refuse")
    assert (error.code, str(error)) == ("body-new-model", "request body refused (new model in top-level)")


@pytest.mark.parametrize("mode", MODES)
def test_a_new_family_stays_refused(mode):
    body = codex_body()
    body["model"] = "mistral-large-3"
    inspection = inspect("responses", body, unknown_members=mode)
    assert inspection.problem == "request body refused (model resource)" and inspection.new_parts == []
    routed = {"model": "google/gemma-4", "messages": [{"role": "user", "content": "hello"}]}
    inspection = inspect_body(routed, "chat", OPENROUTER, BodyScan(), False, Ledger(), unknown_members=mode)
    assert inspection.problem == "request body refused (model resource)" and inspection.new_parts == []


def test_a_known_model_is_no_part():
    for mode in MODES:
        assert inspect("responses", codex_body(), unknown_members=mode).new_parts == []


# --- D6's strings, and new members ------------------------------------------------------------------------------------


def test_d6_strings_in_each_mode():
    body = claude_code_body()
    body["context_hint"] = "brief"
    checked = _claude_code(copy.deepcopy(body), "check")
    assert checked.problem is None and D6 in checked.rules and checked.new_parts == []
    assert "brief" in checked.checked and "brief" not in checked.new_members
    asked = _claude_code(copy.deepcopy(body), "ask")
    assert asked.new_parts == [NewPart("member", "/context_hint", "", "string", "brief", 5, "member")]
    assert D6 not in asked.rules and "brief" in asked.new_members and "brief" not in asked.checked
    error = _refused(_claude_code, body, "refuse")
    assert (error.code, str(error)) == ("body-unknown-member", "request body refused (unknown member in top-level)")


def test_d6_s_list_of_strings_under_ask_is_a_part_per_string():
    body = claude_code_body()
    body["context_hints"] = ["brief", "A longer note."]
    asked = _claude_code(body, "ask")
    assert asked.new_parts == [
        NewPart("member", "/context_hints/*", "", "string", "brief", 5, "member"),
        NewPart("member", "/context_hints/*", "", "string", None, 14, "member"),
    ]
    assert "briefA longer note." in asked.new_members  # joined, as the new rule reads a list


def _grants(pointer: str, value: Any) -> BodyGrants:
    kind = "number" if isinstance(value, int) else "string"
    return BodyGrants((BodyGrant("rx-1", (BodySelector(pointer, kind),)),))


def _by_the_mode(protocol: str, body: dict[str, Any], value: Any, mode: UnknownMembers, **options: Any) -> None:
    """A value outside its list read as with no exception: a token by the mode, anything else a control value."""
    if value != "headlines":
        assert refused(protocol, body, unknown_members=mode, **options).code == "body-control"
    elif mode == "refuse":
        assert refused(protocol, body, unknown_members=mode, **options).code == "body-new-value"
    else:
        inspection = inspect(protocol, body, unknown_members=mode, **options)
        assert inspection.exceptions == set()
        assert [part.kind for part in inspection.new_parts] == ([] if mode == "check" else ["value"])


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("value", ["headlines", "Headlines in full", 3])
def test_an_exception_admits_a_value_outside_its_list_where_it_did_in_0_15(value, mode):
    """Rulings R17 and R17b (design §2, review m-5): at thinking.display and reasoning.context, whose outside values
    0.15 read as members no profile declares, an exception admits one by its kind, before the token grammar and the
    mode, with no part; without one, the walk reads the value as before."""
    body = claude_code_body()
    body["thinking"]["display"] = value
    inspection = _claude_code(copy.deepcopy(body), mode, grants=_grants("/thinking/display", value))
    assert inspection.exceptions == {"rx-1"} and exception_rule("rx-1") in inspection.rules
    assert inspection.new_parts == [] and inspection.problem is None
    context = codex_172_body()
    context["reasoning"]["context"] = value
    grants = _grants("/reasoning/context", value)
    inspection = inspect("responses", copy.deepcopy(context), unknown_members=mode, grants=grants)
    assert inspection.exceptions == {"rx-1"} and inspection.new_parts == [] and inspection.problem is None
    _by_the_mode("responses", context, value, mode)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("value", ["headlines", "Headlines in full", 3])
@pytest.mark.parametrize("pointer", ["/reasoning/effort", "/text/verbosity", "/service_tier"])
def test_an_exception_admits_nothing_where_the_list_was_closed(pointer, value, mode):
    """Ruling R17b (design Goal 9): at the 13 places that were closed lists in 0.15, an exception admits nothing, as
    then, so that an upgrade widens no exception: the outside value goes by the mode as with no exception."""
    body = codex_body()
    if pointer == "/reasoning/effort":
        body["reasoning"]["effort"] = value
    elif pointer == "/text/verbosity":
        body["text"] = {"verbosity": value}
    else:
        body["service_tier"] = value
    _by_the_mode("responses", body, value, mode, grants=_grants(pointer, value))


@pytest.mark.parametrize("mode", MODES)
def test_no_exception_admits_a_role_outside_its_set(mode):
    """The tools item's role is a closed set (a discriminator): an exception at its place admits nothing."""
    grants = BodyGrants((BodyGrant("rx-1", (BodySelector("/input/*/role", "string"),)),))
    body = codex_172_body()
    body["input"][0]["role"] = "tools"
    error = refused("responses", body, unknown_members=mode, grants=grants)
    assert error.code == "body-control"


@pytest.mark.parametrize("mode", MODES)
def test_an_exception_admits_before_d6(mode):
    grants = BodyGrants((BodyGrant("rx-1", (BodySelector("/context_hint", "string"),)),))
    body = claude_code_body()
    body["context_hint"] = "brief"
    inspection = _claude_code(body, mode, grants=grants)
    assert inspection.exceptions == {"rx-1"} and exception_rule("rx-1") in inspection.rules
    assert D6 not in inspection.rules and inspection.new_parts == [] and inspection.problem is None


def test_a_new_member_object_is_read_leaf_by_leaf():
    body = codex_body()
    body["hint"] = {"a": "x", "b": [1, "y"], "c": True, "d": None}
    asked = inspect("responses", copy.deepcopy(body), unknown_members="ask")
    assert asked.new_parts == [
        NewPart("member", "/hint/a", "", "string", "x", 1, "member"),
        NewPart("member", "/hint/b/*", "", "number", None, 1, "member"),
        NewPart("member", "/hint/b/*", "", "string", "y", 1, "member"),
        NewPart("member", "/hint/c", "", "boolean", None, 4, "member"),
        NewPart("member", "/hint/d", "", "null", None, 4, "member"),
    ]
    assert asked.new_members == ["hint", "a", "x", "b", "1", "y", "c", "d"]
    assert NEW_MEMBER_RULE not in asked.rules and asked.problem is None
    checked = inspect("responses", body)
    assert checked.new_parts == [] and NEW_MEMBER_RULE in checked.rules and checked.problem is None


@pytest.mark.parametrize("member", [{"naïve": 1}, {"x_ctx": {"naïve": 1}}, {"x ctx": "a"}, {"x_ctx": {"a b": True}}])
def test_a_member_named_outside_token_is_refused_under_ask(member):
    body = codex_body()
    body.update(member)
    error = refused("responses", copy.deepcopy(body), unknown_members="ask")
    assert (error.code, str(error)) == ("body-unknown-member", "request body refused (unknown member in top-level)")
    assert inspect("responses", body).problem is None


@pytest.mark.parametrize(
    ("member", "parts"),
    [
        ({"hint": {}}, [("/hint", "object")]),
        ({"hint": []}, [("/hint", "array")]),
        ({"hint": {"a": {}, "b": [[]]}}, [("/hint/a", "object"), ("/hint/b/*", "array")]),
        ({"hint": {"a": 1, "b": []}}, [("/hint/a", "number"), ("/hint/b", "array")]),
    ],
    ids=["object", "array", "nested", "beside a leaf"],
)
def test_an_empty_object_or_array_is_a_part_of_its_own(member, parts):
    """Ruling R15: an empty object or array is a leaf of its own under ``ask`` (shown None, length 2), so that a
    member that is or holds one never leaves unseen and is never refused for good where ``check`` lets it through; a
    key added inside it later is a new part, leaf by leaf."""
    body = codex_body()
    body.update(member)
    asked = inspect("responses", copy.deepcopy(body), unknown_members="ask")
    assert [(part.place, part.leaf) for part in asked.new_parts] == parts
    assert all(part.shown is None and part.length == 2 for part in asked.new_parts if part.leaf in {"object", "array"})
    assert asked.problem is None
    checked = inspect("responses", copy.deepcopy(body))
    assert checked.problem is None and checked.new_parts == [] and NEW_MEMBER_RULE in checked.rules
    error = refused("responses", body, unknown_members="refuse")
    assert error.code == "body-unknown-member"


def test_an_empty_list_in_d6_s_string_case_is_a_part_under_ask():
    body = claude_code_body()
    body["context_hints"] = []
    assert _claude_code(body, "ask").new_parts == [NewPart("member", "/context_hints", "", "array", None, 2, "member")]


def test_an_empty_container_counts_as_a_leaf_of_a_provider_item():
    """In a provider's item, an empty object or array is one of its 32 leaves under ``ask``."""
    body = codex_body()
    call = {"type": "web_search_call", "id": "ws_a", "action": {"type": "search", "query": "weather"}}
    body["input"].append({**call, "x": list(range(31)), "y": {}})  # 32 leaves with the empty object
    asked = inspect("responses", copy.deepcopy(body), unknown_members="ask")
    assert ("/input/*/y", "object") in [(part.place, part.leaf) for part in asked.new_parts]
    body["input"][-1]["z"] = []  # the 33rd
    error = refused("responses", copy.deepcopy(body), unknown_members="ask")
    assert error.code == "body-unknown-member-no-exception"
    assert inspect("responses", body).problem is None  # under check, as before


def test_a_provider_item_member_under_ask_keeps_the_item_caps():
    body = codex_body()
    call = {"type": "web_search_call", "id": "ws_a", "action": {"type": "search", "query": "weather"}}
    body["input"].append({**call, "x": list(range(33))})
    error = refused("responses", copy.deepcopy(body), unknown_members="ask")
    assert (error.code, str(error)) == (
        "body-unknown-member-no-exception",
        "request body refused (unknown member in provider item)",
    )
    body["input"][-1]["x"] = {"kind": "direct"}
    asked = inspect("responses", body, unknown_members="ask")
    assert asked.new_parts == [
        NewPart("member", "/input/*/x/kind", "web_search_call:", "string", "direct", 6, "member")
    ]


@pytest.mark.parametrize("mode", ["check", "ask"])
def test_a_resource_in_a_new_member_is_refused_as_today(mode):
    body = codex_body()
    body["x_ctx"] = {"thread": "conv_abc"}
    assert refused("responses", body, unknown_members=mode).code == "body-unknown-member"


# --- where a part is, and who holds it --------------------------------------------------------------------------------


def test_the_holder_is_the_nearest_item_or_message():
    """A Responses item's type and role; a Chat or Anthropic message's role; an Anthropic block's type with its
    message's role; "" at the top level."""
    responses = codex_body()
    responses["input"][-1]["x_meta"] = "a"
    responses["input"][-1]["content"][0]["x_meta"] = "b"
    asked = inspect("responses", responses, unknown_members="ask")
    assert [(part.place, part.holder) for part in asked.new_parts] == [
        ("/input/*/content/*/x_meta", "message:user"),
        ("/input/*/x_meta", "message:user"),
    ]
    chat = {"model": "gpt-4o", "messages": [{"role": "user", "content": "hello", "x_meta": "a"}]}
    asked = inspect("chat", chat, unknown_members="ask")
    assert [(part.place, part.holder) for part in asked.new_parts] == [("/messages/*/x_meta", "message:user")]
    anthropic = claude_code_body()
    anthropic["messages"][0]["content"][0]["x_meta"] = "a"
    anthropic["messages"][1]["content"][1]["x_meta"] = "b"
    anthropic["system"][0]["x_meta"] = "c"
    asked = _claude_code(anthropic, "ask")
    assert sorted((part.place, part.holder) for part in asked.new_parts) == [
        ("/messages/*/content/*/x_meta", "text:user"),
        ("/messages/*/content/*/x_meta", "tool_addition:system"),
        ("/system/*/x_meta", "text:"),
    ]


FREE = "Mario Rossi lives at Via Roma 1, Milano; tel 333 1234567"


def test_a_holder_names_a_declared_role_alone():
    """A holder is "<item type>:<role>" from closed sets: an item's role where its kind declares one and the value is
    one of them, else nothing; never the client's text, in a part as in what ``observe_part`` is told."""
    body = codex_body()
    call = {"type": "function_call", "call_id": "call_1", "name": "exec_command", "arguments": "{}", "role": FREE}
    body["input"].append(call)
    seen: list[NewPart] = []
    asked = inspect("responses", body, unknown_members="ask", observe_part=seen.append)
    assert [(part.place, part.holder) for part in asked.new_parts] == [("/input/*/role", "function_call:")]
    assert seen == asked.new_parts and all(FREE not in part.holder for part in seen)
    body = codex_body()
    body["input"][0] = {"type": "message", "x_meta": "a", "role": "narrator", "content": "hello"}
    seen.clear()
    assert refused("responses", body, unknown_members="ask", observe_part=seen.append).code == "body-control"
    assert [part.holder for part in seen] == ["message:"]


def test_a_chat_message_s_role_outside_its_set_names_no_holder():
    body = {
        "model": "gpt-4o",
        "messages": [{"content": "hello", "x_meta": "a", "role": "to mario.rossi@example.com"}],
    }
    seen: list[NewPart] = []
    assert refused("chat", body, unknown_members="ask", observe_part=seen.append).code == "body-control"
    assert [(part.place, part.holder) for part in seen] == [("/messages/*/x_meta", "message:")]


def test_an_anthropic_block_s_holder_names_a_declared_role_alone():
    body = claude_code_body()
    body["messages"].append({"content": [{"type": "text", "text": "hi", "x_meta": "a"}], "role": "to " + FREE})
    seen: list[NewPart] = []
    assert _refused(_claude_code, body, "ask", observe_part=seen.append).code == "body-control"
    assert [(part.place, part.holder) for part in seen] == [("/messages/*/content/*/x_meta", "text:")]


def test_a_gemini_content_s_holder_names_a_declared_role_alone():
    body = {"contents": [{"parts": [{"text": "hello", "x_meta": "a"}], "role": FREE}]}
    seen: list[NewPart] = []
    assert refused("gemini", body, unknown_members="ask", observe_part=seen.append).code == "body-control"
    assert [part.holder for part in seen] == ["message:"]


def test_a_frame_s_place_is_its_body_s():
    nested = {"type": "response.create", "response": _effort("ultra")}
    flat = {"type": "response.create", **_effort("ultra")}
    for frame in (nested, flat):
        asked = inspect("responses", frame, unknown_members="ask", excepted=False)
        assert [part.place for part in asked.new_parts] == ["/reasoning/effort"]


def test_strings_no_card_can_show_at_one_place_are_one_part():
    body = codex_body()
    body["hint"] = ["A note.", "A longer note.", "brief"]
    asked = inspect("responses", body, unknown_members="ask")
    assert asked.new_parts == [
        NewPart("member", "/hint/*", "", "string", None, 7, "member"),
        NewPart("member", "/hint/*", "", "string", "brief", 5, "member"),
    ]
    assert {"A note.", "A longer note."} <= set(asked.new_members)  # each read all the same


def test_a_part_met_twice_is_one_part():
    body = claude_code_body(effort="ultra")
    body["messages"].append(copy.deepcopy(body["messages"][1]))
    asked = _claude_code(body, "ask")
    assert [(part.place, part.holder) for part in asked.new_parts] == [
        ("/messages/*/output_config/effort", "message:system"),
        ("/output_config/effort", ""),
    ]


# --- what a caller is told --------------------------------------------------------------------------------------------


def test_every_part_is_observed():
    body = codex_body()
    body["model"] = NEW_MODEL
    body["reasoning"]["effort"] = "ultra"
    body["input"][0]["id"] = NEW_ID
    body["hint"] = {"a": "x"}
    seen: list[NewPart] = []
    asked = inspect("responses", body, unknown_members="ask", observe_part=seen.append)
    assert seen == asked.new_parts and len(seen) == 4
    assert {part.kind for part in seen} == {"model", "value", "id", "member"}
    seen.clear()
    error = refused("responses", _effort("ultra"), unknown_members="refuse", observe_part=seen.append)
    assert error.code == "body-new-value" and seen == []


def test_the_walk_names_the_parts_and_leaves_the_waiting_to_the_decision():
    """The walk refuses no part for waiting: it names each (``new_parts``), its texts in ``new_members`` for the final
    check's full detection, and the request's decision holds it while one waits (``outcome.finalize``,
    tests/unit/test_mediate_new_parts.py): under ``ask`` any part, under ``check`` a new model."""
    asked = inspect("responses", _effort("ultra"), unknown_members="ask")
    assert (
        asked.problem is None and [part.kind for part in asked.new_parts] == ["value"] and "ultra" in asked.new_members
    )
    assert inspect("responses", _effort("ultra")).problem is None
    body = codex_body()
    body["model"] = NEW_MODEL
    checked = inspect("responses", body)
    assert checked.problem is None and [part.kind for part in checked.new_parts] == ["model"]
    assert inspect("responses", codex_body(), unknown_members="ask").new_parts == []


def test_the_new_codes_are_in_every_table():
    codes = ("body-new-value", "body-new-id", "body-new-cache-key", "body-new-model")
    assert set(codes) <= _SAFE_CODES
    numbers = [request_audit._REASON_CODES[code] for code in codes]
    assert len(set(numbers)) == 4 and not set(numbers) & {
        number for code, number in request_audit._REASON_CODES.items() if code not in codes
    }
    assert all(coverage.ENVELOPE_STATUSES[code] == 400 for code in codes)
    with pytest.raises(ValueError, match="unknown one"):
        BodyRefused("top-level", new="member")
