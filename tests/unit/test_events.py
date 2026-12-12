"""An event of what happens in Latet: counts, categories, codes and ids, never a value or a text. make_event checks
the shape of each field, so a text cannot go where a code or an id goes."""

import pytest

from latet.events import EVENT_TYPES, EVENT_VERSION, exchange_event, make_event

FIELDS = {"v", "id", "ts", "type", "identity", "kind", "group", "agent", "project", "masked", "stopped", "reason"}
FIELDS |= {"outcome", "by", "rule", "chain", "leftovers"}


def test_an_event_has_the_schemas_fields_and_its_time_in_utc():
    event = make_event(
        "exchange", clock=lambda: 1793697164.0, identity="u_7f3a2b9c1d", kind="person", group="g_payments",
        agent="claude-code", project="billing-api", masked={"EMAIL": 3, "IBAN": 1},
    )  # fmt: skip
    assert set(event) == FIELDS
    assert (event["v"], event["type"], event["ts"]) == (1, "exchange", "2026-11-03T09:12:44Z")
    assert event["masked"] == {"EMAIL": 3, "IBAN": 1} and event["stopped"] == 0 and event["by"] is None
    assert len(event["id"]) == 32 and make_event("license")["id"] != event["id"]


def test_the_types_are_the_schemas():
    assert EVENT_TYPES == (
        "exchange", "stopped", "approval", "change", "policy", "sync", "sign-in", "license", "admin", "apps",
        "leftover",  # plan 2's Task 10b: a tool input the Claude Code plugin restored with a place, no request
    )  # fmt: skip


@pytest.mark.parametrize("kind", ["exchanges", "", "License"])
def test_an_unknown_type_is_refused(kind):
    with pytest.raises(ValueError, match="unknown event type"):
        make_event(kind)


def test_a_field_the_schema_does_not_have_is_refused():
    with pytest.raises(ValueError, match="no field text"):
        make_event("stopped", text="Emily Carter's IBAN")


@pytest.mark.parametrize("reason", ["sent Emily Carter's IBAN", "IBAN GB82WEST12345698765432", "a" * 81, "Blocked"])
def test_a_reason_is_a_code_never_a_text(reason):
    with pytest.raises(ValueError, match="reason is a code"):
        make_event("stopped", reason=reason)


@pytest.mark.parametrize("masked", [{"emily.carter@acme.com": 1}, {"EMAIL": -1}, {"EMAIL": "3"}, {"EMAIL": True}])
def test_masked_counts_values_by_type(masked):
    with pytest.raises(ValueError, match="counts values by type"):
        make_event("exchange", masked=masked)


@pytest.mark.parametrize("masked", [5, "EMAIL", ["EMAIL"], [("EMAIL", 1)]])
def test_masked_is_a_mapping(masked):
    with pytest.raises(ValueError, match="an event's masked counts values by type"):
        make_event("exchange", masked=masked)


@pytest.mark.parametrize(
    "project",
    [
        "src/billing-api",
        "C:/Users/emily/billing-api",
        "billing\N{REVERSE SOLIDUS}api",
        "billing" + chr(10) + "api",
        "billing" + chr(0),
        chr(0x1F) + "billing",
        "billing" + chr(0x7F),
        "",
        "b" * 201,
    ],
)
def test_a_project_is_a_name_never_a_path(project):
    with pytest.raises(ValueError, match="an event's project"):
        make_event("exchange", project=project)


def test_a_projects_name_may_hold_spaces_and_letters_of_any_language():
    name = "Billing API (Zahlungsverkehr " + chr(0xFC) + "berall)"
    assert make_event("exchange", project=name)["project"] == name


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("identity", "Emily Carter"),
        ("by", "the security team"),
        ("group", "payments"),
        ("kind", "machine"),
        ("stopped", -1),
    ],
)
def test_ids_kinds_and_counts_have_their_shapes(field, value):
    with pytest.raises(ValueError, match=f"an event's {field}"):
        make_event("stopped", **{field: value})


def test_leftovers_count_the_places_of_an_answer_by_reason_and_are_empty_by_default():
    """Plan 2's Task 10b: the places in an answer where a fake may be left, counted by reason code; additive, so the
    schema's version stays 1."""
    assert EVENT_VERSION == 1 and make_event("exchange")["leftovers"] == {}
    counts = {"ambiguous": 2, "not-checked": 1}
    event = make_event("exchange", leftovers=counts)
    assert event["leftovers"] == counts and event["leftovers"] is not counts  # a copy


@pytest.mark.parametrize(
    "leftovers", [{"Ettore Zanardi": 1}, {"ambiguous": -1}, {"ambiguous": "2"}, {"ambiguous": True}, ["ambiguous"]]
)
def test_leftovers_are_codes_and_counts_never_a_text(leftovers):
    with pytest.raises(ValueError, match="an event's leftovers counts places by reason"):
        make_event("exchange", leftovers=leftovers)


def test_an_exchanges_event_carries_its_summarys_leftovers():
    summary = {"ts": 1793697164.0, "flags": ["leftover"], "leftovers": {"ambiguous": 2, "digits": 0}}
    assert exchange_event(summary)["leftovers"] == {"ambiguous": 2}  # the zeros left out
    assert exchange_event({"ts": 1793697164.0})["leftovers"] == {}
    # What is not a reason code is never copied, its places counted as `other`; a count that is none is left out: an
    # exchange's event is made all the same (one an exchange, always).
    odd = exchange_event({"ts": 1793697164.0, "leftovers": {"Ettore Zanardi": 1, "number": "x", "digits": 1}})
    assert odd["leftovers"] == {"other": 1, "digits": 1}
