"""What one read of the record of who met each company field found (``latet.ee.new_part_met.MetFound``), answered
place by place: no database, in the Enterprise suite, as the record is Latet Enterprise's."""

from __future__ import annotations

from latet.ee.new_part_met import Met, MetFound
from latet.gateway.cards import Tally

from .test_new_part_met import COMPANY, SUMMARY, XHIGH, place
from .test_new_parts_company import CHATGPT, EFFORT, PROFILE


def test_what_was_found_answers_each_place():
    """``MetFound``: a place by its value or its field, a tally by its own place, and every requester it holds."""
    tally = Tally("t0123456789", COMPANY, CHATGPT, PROFILE, EFFORT, ("u_cat",), 1, (), (), 0)
    found = MetFound(
        {place(EFFORT).key(): {"u_ann": frozenset()}, place(XHIGH, wide=True).key(): {"k": frozenset({"u_dan"})}},
        {"u_eve": frozenset()},
    )
    assert found.of_tally(tally) == found.met(place(EFFORT)) == Met({"u_ann": frozenset()}, {"u_eve": frozenset()})
    assert found.met(place(SUMMARY, wide=True)).requesters == {}
    assert found.met(place(EFFORT, wide=True)).requesters == {"k": frozenset({"u_dan"})}  # the field of EFFORT
    assert found.requesters() == {"u_ann", "k", "u_eve"}
    assert Met({}, {}) == Met.EMPTY and MetFound({}, {}).requesters() == frozenset()
    assert "u_ann" not in repr(found) and "ultra" not in repr(place(EFFORT)) and PROFILE not in repr(place(EFFORT))


def test_a_field_row_answers_every_value_of_its_field():
    """``MetFound.fields`` (spec addendum A.2): whom the record keeps by a field alone answers a place of any value of
    that field, asked by its value or as any text, as a field's requester and never as one of a value, and is among
    every requester it holds; a place of another field finds nobody there. Its repr counts them and names none."""
    found = MetFound({}, {}, {place(EFFORT).field_key(): {"k": frozenset({"u_dan"})}})
    assert found.met(place(XHIGH)).fields == found.met(place(EFFORT, wide=True)).fields == {"k": frozenset({"u_dan"})}
    assert found.met(place(XHIGH)) == Met({}, {}, {"k": frozenset({"u_dan"})})
    assert found.met(place(SUMMARY)).fields == {} and found.requesters() == {"k"}
    assert repr(found) == "MetFound(places=0, closed=0, fields=1)"
    assert repr(found.met(place(XHIGH))) == "Met(requesters=0, closed=0, fields=1)"
