"""A company's policy may lock `leftovers: hold` (Latet Enterprise, locked rules; plan 2's Task 12b, design section 6:
"a locked rule on a server with Enterprise, as other rules are"): `hold` is the stricter value. The settings in use and
every project of yours are raised to it, a person's own `report` is below it and a change to it is refused, never held;
a policy that says `report` locks nothing."""

from latet.config import Config, ProjectEntry
from latet.ee.policy import below_floor, floor_view, parse_policy, policy_json, raise_to_floor
from latet.floor import fresh_reasons
from latet.projects import effective_config

LOWERED = "tool calls where a fake may be left: no longer held"
POLICY = "latet_rules: 1\nleftovers: hold\n"
HOLD = Config(leftovers="hold")
SHOP = "C:/work/shop"


def test_a_policy_that_says_hold_raises_report_and_finds_report_below_it():
    floor = parse_policy(POLICY)
    assert floor.keys == {"leftovers"} and floor.notices == () and floor.unread == frozenset()
    assert policy_json(floor)["leftovers"] == "hold"
    assert floor_view(floor)["rules"]["leftovers"] == "hold"  # what a person is told is locked
    raised = raise_to_floor(floor, Config())
    assert raised.leftovers == "hold"
    assert below_floor(floor, Config()) == [LOWERED]
    assert below_floor(floor, HOLD) == below_floor(floor, raised) == []
    assert raise_to_floor(floor, HOLD) == HOLD  # at the floor: nothing changes


def test_every_project_of_yours_is_raised_with_it():
    floor = parse_policy(POLICY)
    mine = HOLD.model_copy(
        update={"projects": [ProjectEntry(path=SHOP, leftovers="report"), ProjectEntry(path="C:/b")]}
    )
    raised = raise_to_floor(floor, mine)
    assert [entry.leftovers for entry in raised.projects] == ["hold", None]
    assert [effective_config(raised, None, entry)[0].leftovers for entry in raised.projects] == ["hold", "hold"]
    assert below_floor(floor, mine) == [f"project shop: {LOWERED}"]


def test_a_change_to_report_below_it_is_refused_with_its_reason():
    floor = parse_policy(POLICY)
    assert fresh_reasons(floor, HOLD, Config()) == [LOWERED]
    assert fresh_reasons(floor, Config(), HOLD) == []


def test_a_policy_that_says_report_locks_nothing():
    """As a policy's `ocr: off` does: the key is read, and nobody is lowered to it or below it."""
    floor = parse_policy("latet_rules: 1\nleftovers: report\n")
    assert floor.notices == ()
    assert raise_to_floor(floor, Config()) == Config() and below_floor(floor, Config()) == []
    assert below_floor(floor, HOLD) == []
    assert raise_to_floor(floor, HOLD).leftovers == "hold"
