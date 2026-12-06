"""The requesters' rule (``latet.ee.new_parts.may_approve``) weighing the record of who met each company field
(``latet.ee.new_part_met.Met``, ``notes/company-met-record-design.md`` §5.4): who met a part in the last 30 days counts,
whatever became of their card; a key counts the decider who stood behind it when it met the part, and, standing for
nobody now, counts as the people who stood behind it then; a closed record, and a field row (some value of the part's
field, met past the bound of values), find the decider among a part's requesters and never make anyone an other; the
requesters are weighed uncut. No database, in the Enterprise suite, as the rule is Latet Enterprise's."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from collections.abc import Set as AbstractSet

from latet.ee import new_parts
from latet.ee.new_part_met import Met
from latet.gateway.cards import Tally

from .test_new_part_met import COMPANY
from .test_new_parts_company import CHATGPT, EFFORT, PROFILE


def T(*requesters: str) -> Tally:
    """A tally of the part, kept for ``requesters``."""
    return Tally("t0123456789", COMPANY, CHATGPT, PROFILE, EFFORT, requesters, len(requesters), (), (), 1)


def M(
    requesters: Mapping[str, AbstractSet[str]],
    closed: Mapping[str, AbstractSet[str]] | None = None,
    fields: Mapping[str, AbstractSet[str]] | None = None,
) -> Met:
    """What the record says of the part: its ``requesters``, ``closed`` records and those it keeps by the part's field
    alone (``fields``), each with who stood behind it."""

    def frozen(whom: Mapping[str, AbstractSet[str]]) -> dict[str, frozenset[str]]:
        return {one: frozenset(behind) for one, behind in whom.items()}

    return Met(frozen(requesters), frozen(closed or {}), frozen(fields or {}))


def rule(
    decider: str,
    tally: Tally | None,
    controlled: Collection[str],
    people: Mapping[str, AbstractSet[str]] | None = None,
    met: Met | None = None,
) -> bool:
    """The rule itself (``new_parts.may_approve``), ``people`` written as sets."""
    named = None if people is None else {one: frozenset(them) for one, them in people.items()}
    return new_parts.may_approve(decider, tally, controlled, named, met)


def test_a_requester_the_record_holds_finds_the_decider():  # gaps 1 to 4
    """The decider met the part, as the record says, though no tally keeps them: they need two others."""
    assert not rule("d", T("c"), frozenset(), {"c": {"c"}, "d": {"d"}}, M({"d": set(), "c": set()}))
    assert rule("d", T("c"), frozenset(), {"c": {"c"}}, M({"c": set()}))


def test_a_key_the_decider_stood_behind_finds_them():  # spec test 7
    """A key the decider controlled when it met the part finds them, deleted since or no longer theirs."""
    named = {"k": frozenset(), "c": {"c"}}  # k deleted, or no controller left
    assert not rule("d", T("k", "c"), frozenset(), named, M({"k": {"d"}}))
    named = {"k": {"q"}, "c": {"c"}}  # q controls k now, d did at the meeting
    assert not rule("d", T("k", "c"), frozenset(), named, M({"k": {"d"}}))


def test_a_key_that_stands_for_nobody_counts_as_the_people_behind_it():  # spec test 7b
    """P met the part themselves and through their key K, which stands for nobody now: P and K are one other."""
    named = {"p": {"p"}, "k": frozenset(), "d": {"d"}}
    assert not rule("d", T("p", "k", "d"), frozenset(), named, M({"k": {"p"}}))
    named["k"] = {"q"}  # a key that stands for someone now counts as them, whoever stood behind it then
    assert rule("d", T("p", "k", "d"), frozenset(), named, M({"k": {"p"}}))


def test_an_identity_gone_counts_as_itself():  # Review Focus 4
    """Requesters who stand for nobody now and whom the record names nobody behind count as themselves."""
    named = {"x": frozenset(), "y": frozenset(), "d": {"d"}}
    assert rule("d", T("x", "y", "d"), frozenset(), named, M({}))


def test_a_closed_record_finds_the_decider_and_is_never_an_other():  # spec test 6
    """A closed record of the decider or of a key of theirs makes them a requester of every part; one of someone else
    adds no other to a part they did not meet."""
    named = {"c": {"c"}, "e": {"e"}, "d": {"d"}}
    assert not rule("d", T("c"), frozenset(), named, M({}, closed={"d": set()}))
    assert not rule("d", T("c"), frozenset({"k"}), named, M({}, closed={"k": set()}))
    assert rule("d", T("c", "e"), frozenset(), named, M({}, closed={"d": set()}))
    assert not rule("d", T("c", "d"), frozenset(), named, M({}, closed={"e": set()}))  # e is no other


def test_a_field_row_finds_the_decider_and_is_never_an_other():  # spec addendum A.2
    """A field row (the record past its bound of values: some value of the part's field) of the decider, of a key they
    control now or of one they stood behind, makes them a requester of every value of that field, and they need two
    others; one of someone else adds no other to a part they did not meet."""
    named = {"c": {"c"}, "e": {"e"}, "d": {"d"}, "k": frozenset()}
    assert not rule("d", T("c"), frozenset(), named, M({"c": set()}, fields={"d": set()}))
    assert not rule("d", T("c", "d"), frozenset(), named, M({}, fields={"e": set()}))  # e is no other
    assert not rule("d", T("c"), frozenset(), named, M({}, fields={"k": {"d"}}))  # k deleted, d stood behind it
    assert not rule("d", T("c"), frozenset({"k"}), named, M({}, fields={"k": set()}))  # a key d controls now
    assert rule("d", T("c", "e"), frozenset(), named, M({}, fields={"d": set()}))
    assert rule("d", T("c"), frozenset(), named, M({}, fields={"e": set()}))  # not d's: d is no requester


def test_a_key_past_its_bound_that_stands_for_nobody_folds_into_the_people_behind_it():  # spec test 7b, A.2
    """P met the part themselves and through their key K, past K's bound of values, so that the record keeps K's
    meeting by the part's field alone (or K's record is closed); K stands for nobody now. K folds into P, who stood
    behind it: one other, as with a value row. Two such keys of one person count once; a key whose field row names
    only people not counted counts once, as itself, and those people are never others."""
    named = {"p": {"p"}, "c": {"c"}, "d": {"d"}, "k": frozenset(), "j": frozenset()}
    assert not rule("d", T("p", "k", "d"), frozenset(), named, M({}, fields={"k": {"p"}}))  # K folds into P
    assert not rule("d", T("p", "k", "d"), frozenset(), named, M({}, closed={"k": {"p"}}))  # the same, closed
    assert not rule("d", T("k", "j", "d"), frozenset(), named, M({}, fields={"k": {"q"}, "j": {"q"}}))  # two of Q's
    assert not rule("d", T("k", "j", "d"), frozenset(), named, M({}, fields={"k": {"q"}}, closed={"j": {"q"}}))
    assert not rule("d", T("k", "d"), frozenset(), named, M({}, fields={"k": {"q"}}))  # K once: Q is no other
    assert not rule("d", T("k", "d"), frozenset(), named, M({}, closed={"k": {"q", "r"}}))  # nor are Q and R
    assert rule("d", T("k", "c", "d"), frozenset(), named, M({}, fields={"k": {"q"}}))  # K, as itself, and C


def test_a_closed_record_of_a_key_the_decider_stood_behind_finds_them():
    """A key whose record closed while the decider controlled it finds them, deleted since or no longer theirs, and
    they need two others; one someone else stood behind does not find them."""
    named = {"k": frozenset(), "c": {"c"}, "e": {"e"}}  # k deleted, or no controller left
    assert not rule("d", T("c"), frozenset(), named, M({}, closed={"k": {"d"}}))
    named["k"] = {"q"}  # q controls k now, d did when it met parts past the bound
    assert not rule("d", T("c"), frozenset(), named, M({}, closed={"k": {"d"}}))
    assert rule("d", T("c", "e"), frozenset(), named, M({}, closed={"k": {"d"}}))
    assert rule("d", T("c"), frozenset(), named, M({}, closed={"k": {"q"}}))


def test_a_closed_record_s_behind_makes_no_other():
    """A key that stands for nobody now counts among the others as the people who stood behind it when it met the
    part, never as those its closed record names besides: P behind its meeting is one other, not P and Q."""
    named = {"k": frozenset(), "d": {"d"}}  # k deleted, or no controller left
    assert not rule("d", T("k", "d"), frozenset(), named, M({"k": {"p"}}, closed={"k": {"p", "q"}}))


def test_the_requesters_are_weighed_uncut():  # spec test 8
    """64 keys of one person fill the tally before the decider meets the part: the record still finds the decider."""
    keys = [f"k{n}" for n in range(64)]
    named = {key: frozenset({"p"}) for key in keys} | {"d": frozenset({"d"})}
    record = M({**{key: {"p"} for key in keys}, "d": set()})
    assert not rule("d", T(*keys), frozenset(), named, record)  # the tally holds 64, d not among them


def test_without_a_record_the_rule_is_as_before():
    """No record given: the decider, a key they control, and the others, as the tally alone says."""
    assert rule("m", T("m", "k", "e"), frozenset())
    assert not rule("m", T("m", "k", "e"), frozenset({"k"}))
