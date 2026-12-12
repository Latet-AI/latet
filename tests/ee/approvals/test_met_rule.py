"""The requesters' rule (``latet.ee.new_parts.may_approve``) weighing the record of who met each company field
(``latet.ee.new_part_met.Met``, ``notes/company-met-record-design.md`` §5.4): who met a part in the last 30 days counts,
whatever became of their card; a key counts the decider who stood behind it when it met the part, and, standing for
nobody now, counts as the people who stood behind it then; requesters that stand for nobody either way (a key nobody
controls nor did, an identity gone) count together as one other, however many they are (R39(3)); a closed record, and a
field row (some value of the part's field, met past the bound of values), find the decider among a part's requesters
and never make anyone an other; the requesters are weighed uncut. No database, in the Enterprise suite, as the rule is
Latet Enterprise's."""

from __future__ import annotations

import random
from collections.abc import Collection, Mapping
from collections.abc import Set as AbstractSet

from latet.ee import new_parts
from latet.ee.new_part_met import Met
from latet.gateway.cards import Tally
from latet.server.identities import IDENTITY_ID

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


def test_identities_gone_count_together_as_one():  # R39(3)
    """Requesters who stand for nobody now and whom the record names nobody behind count together as one other: two
    identities gone are one, and a person makes the second."""
    named = {"x": frozenset(), "y": frozenset(), "c": {"c"}, "d": {"d"}}
    assert not rule("d", T("x", "y", "d"), frozenset(), named, M({}))
    assert rule("d", T("x", "y", "c", "d"), frozenset(), named, M({}))


def test_keys_nobody_controls_count_together_as_one():  # R39(3)
    """Mark holds the tokens of two keys nobody controls nor did ("CI docs", "CI test") and met the part with his
    identity and both keys: the keys are one other between them, not two, so he may not approve it alone. With Bob too,
    two others (Bob, and the keys together), and he may, however many such keys there are."""
    named = {"mark": {"mark"}, "bob": {"bob"}, "docs": frozenset(), "test": frozenset(), "lint": frozenset()}
    record = M({"docs": set(), "test": set(), "lint": set(), "mark": set()})  # nobody behind either key
    assert not rule("mark", T("mark", "docs", "test"), frozenset(), named, record)
    assert not rule("mark", T("mark", "docs", "test", "lint"), frozenset(), named, record)
    assert not rule("mark", T("mark", "docs", "test"), frozenset(), named, M({}))  # no record of them at all
    assert rule("mark", T("mark", "docs", "bob"), frozenset(), named, record)
    assert rule("mark", T("mark", "docs", "test", "bob"), frozenset(), named, record)
    assert rule("dan", T("mark", "docs", "test"), frozenset(), named, record)  # not among them: dan may


def test_an_identity_gone_and_a_key_nobody_controls_are_one_other():  # R39(3)
    """A person deleted since, whom the record keeps nobody behind, and a key nobody controls: one other between
    them."""
    named = {"gone": frozenset(), "k": frozenset(), "c": {"c"}, "d": {"d"}}
    assert not rule("d", T("gone", "k", "d"), frozenset(), named, M({}))
    assert not rule("d", T("gone", "k", "d"), frozenset(), named, M({"gone": set(), "k": set()}))
    assert rule("d", T("gone", "k", "c", "d"), frozenset(), named, M({}))


def test_keys_past_their_bound_that_fold_into_nobody_counted_are_one_other():  # R39(3), A.2
    """Keys that stand for nobody now, whose meetings the record keeps by the part's field alone (or by a closed record)
    with people behind them who are not counted, join the requesters that count as themselves: one other between them
    all, never one for each."""
    named = {"c": {"c"}, "d": {"d"}, "k": frozenset(), "j": frozenset(), "x": frozenset()}
    assert not rule("d", T("k", "j", "d"), frozenset(), named, M({}, fields={"k": {"q"}, "j": {"r"}}))
    assert not rule("d", T("k", "j", "d"), frozenset(), named, M({}, fields={"k": {"q"}}, closed={"j": {"r"}}))
    assert not rule("d", T("k", "x", "d"), frozenset(), named, M({}, fields={"k": {"q"}}))  # x counts as itself
    assert rule("d", T("k", "j", "c", "d"), frozenset(), named, M({}, fields={"k": {"q"}, "j": {"r"}}))


def test_a_may_not_stays_a_may_not():  # the change narrows only
    """Where the rule said no before requesters counted together, it still says no: the decider with one such key, a
    key the decider stood behind, or two keys of one person; and Rita, deleted since, who met the part herself and
    through her key, which nobody controls now: she counts as herself and the key as her, one other, never the key as
    Rita and Rita as the requesters counted together (two). The same for her key past its bound of values."""
    named = {"d": {"d"}, "k": frozenset(), "j": frozenset(), "p": {"p"}, "rita": frozenset()}
    assert not rule("d", T("d", "k"), frozenset(), named, M({}))
    assert not rule("d", T("d", "k", "j"), frozenset(), named, M({"k": {"d"}, "j": set()}))
    assert not rule("d", T("d", "k", "j", "p"), frozenset(), named, M({"k": {"p"}, "j": {"p"}}))
    assert not rule("d", T("d", "rita", "k"), frozenset(), named, M({"rita": set(), "k": {"rita"}}))
    assert not rule("d", T("d", "rita", "k"), frozenset(), named, M({"rita": set()}, fields={"k": {"rita"}}))
    assert rule("d", T("d", "rita", "k", "j"), frozenset(), named, M({"rita": set(), "k": {"rita"}}))  # j: a second


def test_the_requesters_counted_together_are_no_identity():
    """The one requester they all count as is no identity's id (people and API keys alike: ``u_`` and ten base32
    characters), so that it is never a person counted besides, nor the decider."""
    assert not IDENTITY_ID.fullmatch(new_parts.TOGETHER)
    assert IDENTITY_ID.fullmatch("u_markabcdef")  # the pattern itself, as the tests' people have it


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
    behind it: one other, as with a value row. Two such keys of Q, who is counted in person or through a key that
    stands for Q now, fold into Q, never one other more; a key whose field row names only people not counted counts
    once, as itself, and those people are never others."""
    named = {"p": {"p"}, "q": {"q"}, "c": {"c"}, "d": {"d"}, "k": frozenset(), "j": frozenset(), "m": {"q"}}
    assert not rule("d", T("p", "k", "d"), frozenset(), named, M({}, fields={"k": {"p"}}))  # K folds into P
    assert not rule("d", T("p", "k", "d"), frozenset(), named, M({}, closed={"k": {"p"}}))  # the same, closed
    assert not rule("d", T("q", "k", "j", "d"), frozenset(), named, M({}, fields={"k": {"q"}, "j": {"q"}}))  # Q's two
    assert not rule("d", T("m", "k", "j", "d"), frozenset(), named, M({}, fields={"k": {"q"}}, closed={"j": {"q"}}))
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
    """No record given: the decider, a key they control, and the others, as the tally alone says. Requesters the rule
    is not told whom they stand for stand for nobody, and count together as one other."""
    named = {"m": {"m"}, "k": {"q"}, "e": {"e"}}
    assert rule("m", T("m", "k", "e"), frozenset(), named)
    assert not rule("m", T("m", "k", "e"), frozenset({"k"}), named)
    assert not rule("m", T("m", "k", "e"), frozenset())


# --- a renewal, weighed as the decision was and as things stand now ----------------------------------------------------

PEOPLE = ("p1", "p2", "p3", "p4", "p5")
KEYS = ("k1", "k2", "k3")
GONE = ("g1", "g2")  # identities gone already at the decision
EVERYONE = (*PEOPLE, *KEYS, *GONE)
CASES = 200_000


def _some(rng: random.Random, most: int) -> frozenset[str]:
    return frozenset(rng.sample(PEOPLE, rng.randint(0, most)))


def _named(rng: random.Random, deleted: float) -> dict[str, frozenset[str]]:
    """Whom each identity stands for: a person themselves, or nobody once deleted (``deleted`` of them); a key a few
    people, or nobody (controlled by nobody, or deleted); an identity gone, nobody."""
    named = {person: frozenset() if rng.random() < deleted else frozenset({person}) for person in PEOPLE}
    named |= {key: _some(rng, 2) if rng.random() < 0.7 else frozenset() for key in KEYS}
    return named | {gone: frozenset() for gone in GONE}


def _record(rng: random.Random, chance: float) -> Met:
    """What the record holds of the part: requesters (some no tally keeps: a card dropped, a request let through by
    one's own approval), field rows and closed records, of anyone, each key with the people behind it."""

    def entries(odds: float) -> dict[str, frozenset[str]]:
        return {one: frozenset() if one in PEOPLE else _some(rng, 2) for one in EVERYONE if rng.random() < odds}

    return Met(entries(chance), entries(chance / 6), entries(chance / 3))


def renewals(cases: int, seed: int = 20261208) -> dict[str, int]:
    """``cases`` generated decisions, each weighed for every person as a decision then and as a renewal at a state of
    its own (the record lapsed or not, keys handed on, deleted or controlled by nobody, people deleted), the renewal on
    both the inputs the approval kept (``weighed``, ``as_weighed``) and as things stand now: how many renewals the
    decision allowed (``allowed``) and refused (``refused``), how many renewals were allowed (``renewed``), and among
    those the decision refused how many the renewal allowed (``widened``). The renewer is a person now."""
    rng = random.Random(seed)
    counts = {"allowed": 0, "refused": 0, "renewed": 0, "widened": 0}
    for _ in range(cases):
        tally = T(*rng.sample(EVERYONE, rng.randint(1, 6)))
        then, record_then = _named(rng, 0.0), _record(rng, 0.4)
        kept = new_parts.weighed(tally.requesters, then, record_then)
        now = _named(rng, 0.15)
        record_now = Met.EMPTY if rng.random() < 0.5 else _record(rng, 0.25)
        for renewer in PEOPLE:
            standing = now | {renewer: frozenset({renewer})}
            keys_then = frozenset(key for key in KEYS if renewer in then[key])
            keys_now = frozenset(key for key in KEYS if renewer in standing[key])
            decided = new_parts.may_approve(renewer, tally, keys_then, then, record_then)
            renewed = new_parts.may_approve(renewer, tally, keys_now, standing, record_now) and new_parts.as_weighed(
                renewer, tally, keys_now, kept
            )
            counts["allowed" if decided else "refused"] += 1
            counts["renewed"] += renewed
            counts["widened"] += renewed and not decided
    return counts


def test_a_renewal_never_allows_a_renewer_the_decision_would_have_refused():
    """For every renewer, a renewal is allowed only where the decision, taken then by the renewer, would have allowed
    them: it weighs the rule on the inputs the approval kept, as the decision weighed them, besides as things stand
    now. Generated decisions and renewals, each state of its own, a fixed seed."""
    counts = renewals(CASES // len(PEOPLE))
    assert counts["widened"] == 0, counts
    assert counts["allowed"] and counts["refused"], counts
    # And renewals are allowed, most of them: a rule that refused everyone would not pass.
    assert counts["renewed"] >= CASES // 2, counts
