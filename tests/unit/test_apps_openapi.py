"""docs/public/apps-api.openapi.json, the applications API's description published with the documentation, says what
the server answers: the four operations by POST alone, the most texts (or values to forget) a call takes, the kinds of
text, unmask's shown and the places it answers, and for each operation exactly the statuses it can answer."""

import json
from pathlib import Path
from typing import Any, get_args

from latet.bridge.apps import APPS_API, KINDS, MOST_TEXTS
from latet.engine.guard import Reason
from latet.engine.types import EntityClass

OPENAPI = Path(__file__).resolve().parents[2] / "docs" / "public" / "apps-api.openapi.json"

# The statuses of each operation (``bridge.apps`` and the server's gate, ``ServerGate._apps``): 400 a body that is not
# one, 401 no token or a wrong one, 403 a page's request, a person's token or a permission the token lacks, 413 past
# ``max_request_mb``, 422 texts naming more of the vault than one call may weigh, 429 past a limit, 500 a failure, 503 a
# store that does not answer (or, for unmask, the administration log that did not take it), 507 a full vault, which
# only mask can fill. 404 (another path under the prefix) and 405 (another method) belong to no operation. A forget
# (Task 11b) weighs no candidates and fills no vault: no 422 and no 507; its 503 is also a log that did not take it.
_COMMON = {"200", "400", "401", "403", "413", "422", "429", "500", "503"}
STATUSES = {"scan": _COMMON, "mask": _COMMON | {"507"}, "unmask": _COMMON, "forget": _COMMON - {"422"}}
TEXTS = ("scan", "mask", "unmask")  # the operations that take texts


def _spec() -> dict[str, Any]:
    return json.loads(OPENAPI.read_text(encoding="utf-8"))


def _resolved(spec: dict[str, Any], node: Any) -> Any:
    """``node`` with its ``$ref`` followed, as many times as it takes (a reference into this file only)."""
    while isinstance(node, dict) and "$ref" in node:
        ref = node["$ref"]
        assert ref.startswith("#/"), ref
        node = spec
        for part in ref[2:].split("/"):
            node = node[part]
    return node


def _body(spec: dict[str, Any], operation: str) -> dict[str, Any]:
    post = spec["paths"][f"{APPS_API}/{operation}"]["post"]
    content = _resolved(spec, post["requestBody"])["content"]["application/json"]
    return _resolved(spec, content["schema"])


def test_the_file_is_an_openapi_description():
    spec = _spec()
    assert spec["openapi"].startswith("3.1.")
    assert spec["info"]["title"]
    assert spec["info"]["version"]


def test_it_has_the_four_operations_by_post_alone():
    spec = _spec()
    assert set(spec["paths"]) == {f"{APPS_API}/{operation}" for operation in STATUSES}
    for path, item in spec["paths"].items():
        assert set(item) == {"post"}, path


def test_every_operation_asks_for_an_api_keys_token():
    spec = _spec()
    schemes = spec["components"]["securitySchemes"]
    for operation in STATUSES:
        post = spec["paths"][f"{APPS_API}/{operation}"]["post"]
        (requirement,) = post.get("security", spec.get("security"))
        (name,) = requirement
        assert schemes[name]["type"] == "http"
        assert schemes[name]["scheme"].lower() == "bearer"


def test_a_call_takes_as_many_texts_as_the_server_does():
    spec = _spec()
    for operation, field in [*((operation, "texts") for operation in TEXTS), ("forget", "values")]:
        body = _body(spec, operation)
        assert body["required"] == [field], operation
        listed = _resolved(spec, body["properties"][field])
        assert listed["maxItems"] == MOST_TEXTS, operation
        assert listed["minItems"] == 1, operation
        assert _resolved(spec, listed["items"])["type"] == "string"


def test_a_forget_answers_two_counts():
    spec = _spec()
    answer = spec["paths"][f"{APPS_API}/forget"]["post"]["responses"]["200"]["content"]["application/json"]
    schema = _resolved(spec, answer["schema"])
    assert set(schema["required"]) == {"forgotten", "unknown"} == set(schema["properties"])
    assert set(answer["example"]) == {"forgotten", "unknown"}


def test_scan_and_mask_take_the_kinds_the_server_knows_and_unmask_none():
    spec = _spec()
    for operation in ("scan", "mask"):
        kind = _resolved(spec, _body(spec, operation)["properties"]["kind"])
        assert set(kind["enum"]) == set(KINDS), operation
        assert kind["default"] == "prose"
    assert "kind" not in _body(spec, "unmask")["properties"]
    assert "kind" not in _body(spec, "forget")["properties"]


def test_unmask_takes_shown_and_answers_unrestored_and_shown_mismatch():
    """Unmask's ``shown`` (a list as long as ``texts``, each the masked text the model was given or null), which scan
    and mask do not take; each result's ``unrestored``, the places of the guard (``engine.guard.Place``: a type, a class,
    where, and one of its reasons), there when the unmask was checked (an unchecked one answers as 0.17 did, its text
    and how many values); and ``shown_mismatch``, there only when true."""
    spec = _spec()
    shown = _resolved(spec, _body(spec, "unmask")["properties"]["shown"])
    assert shown["type"] == "array" and (shown["minItems"], shown["maxItems"]) == (1, MOST_TEXTS)
    assert set(_resolved(spec, shown["items"])["type"]) == {"string", "null"}
    assert _body(spec, "unmask")["required"] == ["texts"]
    for operation in ("scan", "mask"):
        assert "shown" not in _body(spec, operation)["properties"], operation
    answer = spec["paths"][f"{APPS_API}/unmask"]["post"]["responses"]["200"]["content"]["application/json"]
    result = _resolved(spec, _resolved(spec, answer["schema"])["properties"]["results"]["items"])
    assert set(result["required"]) == {"text", "restored"}
    assert set(result["properties"]) == {"text", "restored", "restored_parts", "unrestored", "shown_mismatch"}
    mismatch = _resolved(spec, result["properties"]["shown_mismatch"])
    assert (mismatch["type"], mismatch["const"]) == ("boolean", True)
    unrestored = _resolved(spec, result["properties"]["unrestored"])
    assert unrestored["type"] == "array"
    place = _resolved(spec, unrestored["items"])
    assert set(place["required"]) == set(place["properties"]) == {"type", "class", "start", "end", "reason"}
    assert set(place["properties"]["reason"]["enum"]) == set(get_args(Reason))
    # As a value's place is answered (``bridge.apps._place``), or "" where none is known (`not-checked`).
    assert set(place["properties"]["class"]["enum"]) == {eclass.name.lower() for eclass in EntityClass} | {""}
    for example in answer["example"]["results"]:
        assert {"text", "restored", "restored_parts", "unrestored"} <= set(example) <= set(result["properties"])


def test_unmask_takes_check_and_a_keys_setting_and_answers_restored_parts_and_number():
    """Plan 2 (Ruling P2-1; ``bridge.apps``): unmask's ``check``, a boolean that is false where the body has none; the
    API key's ``check_every_unmask``, an administrator's setting the description names; each checked result's
    ``restored_parts``, a count (never required: an unchecked unmask answers as 0.17 did), said to count each part put
    back, not values; and the reason ``number`` (Task 6), with its words, among the reasons tied to ``guard.Reason``."""
    spec = _spec()
    check = _resolved(spec, _body(spec, "unmask")["properties"]["check"])
    assert (check["type"], check["default"]) == ("boolean", False)
    assert "check_every_unmask" in check["description"]
    assert "check_every_unmask" in spec["info"]["description"]
    for operation in ("scan", "mask", "forget"):
        assert "check" not in _body(spec, operation)["properties"], operation
    post = spec["paths"][f"{APPS_API}/unmask"]["post"]
    assert post["requestBody"]["content"]["application/json"]["example"]["check"] is True
    answer = post["responses"]["200"]["content"]["application/json"]
    result = _resolved(spec, _resolved(spec, answer["schema"])["properties"]["results"]["items"])
    parts = _resolved(spec, result["properties"]["restored_parts"])
    assert (parts["type"], parts["minimum"]) == ("integer", 0)
    assert "restored_parts" not in result["required"]
    assert "each place" in parts["description"].lower() and "not a count of values" in parts["description"]
    assert "restored_parts" in post["description"]  # the administration log's count
    place = _resolved(spec, _resolved(spec, result["properties"]["unrestored"])["items"])
    reason = place["properties"]["reason"]
    assert "number" in reason["enum"] and "number" in get_args(Reason)
    assert "number: " in reason["description"]


def test_each_operation_lists_exactly_the_statuses_it_answers():
    spec = _spec()
    for operation, statuses in STATUSES.items():
        responses = spec["paths"][f"{APPS_API}/{operation}"]["post"]["responses"]
        assert set(responses) == statuses, operation
        for status, response in responses.items():
            assert _resolved(spec, response)["description"], (operation, status)
