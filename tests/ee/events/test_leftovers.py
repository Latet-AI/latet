"""An exchange's leftovers (plan 2's Task 10b): the places in its answer where a fake may be left, counted by reason
code. The schema's check keeps them (codes and counts, never a text), the SIEM's queue and its outputs carry them, the
events Latet makes for the administration log and its gaps carry none (`{}`), and the hourly event log does not keep
them: its rows are the same with or without."""

import json
import ssl
import uuid

import pytest

from latet.ee.events.admin import admin_event
from latet.ee.events.schema import NotAnEvent, checked
from latet.ee.events.siem import HttpOutput, trial_event
from latet.ee.events.store import count_rows, gap_event, queued
from latet.ee.settings import SiemOutput
from latet.events import FIELDS, exchange_event, make_event

from ..memory_stores import MemoryEvents
from .fakes import Entry

T0 = 1_790_000_000.0
ORIGIN = "https://latet.acme.lan"
SUMMARY = {"ts": T0, "agent": "claude-code", "flags": ["leftover"], "new_by_type": {"PERSON": 2}}
SUMMARY |= {"leftovers": {"ambiguous": 2, "not-checked": 1}}


def test_the_schemas_check_keeps_an_exchanges_leftovers_and_leaves_the_zeros_out():
    event = exchange_event(SUMMARY, "u_emilycarte", "person")
    assert checked(event) == event and event["leftovers"] == {"ambiguous": 2, "not-checked": 1}
    assert list(checked(event)) == list(FIELDS)
    assert checked(event | {"leftovers": {"ambiguous": 0, "digits": 3}})["leftovers"] == {"digits": 3}
    assert checked(event | {"leftovers": None})["leftovers"] == {}  # an event made before it: none


@pytest.mark.parametrize(
    "leftovers", [{"Ettore Zanardi": 1}, {"Ambiguous": 1}, {"ambiguous": -1}, {"ambiguous": "2"}, ["ambiguous"]]
)
def test_the_schemas_check_refuses_leftovers_that_are_not_codes_and_counts(leftovers):
    with pytest.raises(NotAnEvent, match="leftovers counts places by reason"):
        checked(make_event("exchange", clock=lambda: T0) | {"leftovers": leftovers})


def test_the_siem_carries_an_exchanges_leftovers():
    event = checked(exchange_event(SUMMARY, "u_emilycarte", "person"))
    [(_, _, kind, text, _)] = queued(["hook"], [event], T0)
    assert kind == "exchange" and json.loads(text)["leftovers"] == {"ambiguous": 2, "not-checked": 1}
    store = MemoryEvents()
    assert store.write(uuid.uuid4().hex, [event], ["hook"], at=T0)
    [(_, sent)] = store.peek("hook", 10)
    assert sent["leftovers"] == {"ambiguous": 2, "not-checked": 1}
    output = HttpOutput(
        SiemOutput(name="hook", kind="webhook", url="https://siem.acme.lan/in"), None, ssl.create_default_context()
    )
    _, body, _ = output.request([sent])
    assert json.loads(body)[0]["leftovers"] == {"ambiguous": 2, "not-checked": 1}


def test_the_gap_admin_and_test_events_carry_no_leftovers():
    gap = gap_event(1, 3, 3, "", "a" * 64, origin=ORIGIN, at=T0)
    entry = admin_event(Entry(7, T0, "admin:3f9a", "person.added", prev="a" * 64, hash="b" * 64), origin=ORIGIN,
                        kind_of=lambda _: "person", group_of=lambda _: None, administers=lambda _: True,
                        people="named", pseudonym=lambda identity: "p_" + identity[2:12])  # fmt: skip
    trial = trial_event(lambda: T0)
    for event in (gap, entry, trial):
        assert event["leftovers"] == {} and set(event) == set(FIELDS)
    assert checked(gap) == gap and checked(entry) == entry


def test_the_hourly_event_log_keeps_no_leftovers():
    """The log counts events by the hour and by kind of value: an exchange's leftovers add no row, no dimension, no
    count; the SIEM alone carries them."""
    event = exchange_event(SUMMARY, "u_emilycarte", "person")
    assert count_rows([event]) == count_rows([event | {"leftovers": {}}])
    store = MemoryEvents()
    store.write(uuid.uuid4().hex, [checked(event)], at=T0)
    rows = store.query(T0 - 3600, T0 + 3600)
    assert rows and not any("leftover" in json.dumps(row) or "ambiguous" in json.dumps(row) for row in rows)
