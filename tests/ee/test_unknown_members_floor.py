"""A company's policy may force `unknown_members: ask` or `refuse` (Latet Enterprise, locked rules): the settings in
use are raised to it, a person's own looser value is below it, a stricter one is kept, and it stays in force once the
license ends (what protects never depends on a license's days: ``Licensing.licensed``), a trial's end included."""

from latet.config import Config, ProjectEntry
from latet.ee.license import Licensing
from latet.ee.policy import below_floor, parse_policy, policy_json, raise_to_floor
from latet.ee.policy_server import ServerPolicy, StoredPolicy
from latet.projects import effective_config
from latet.protection import effective_unknown_members

from .licenses import TRIAL, Clock, MemoryLicenses, at

LOWERED = "new request members, values, ID forms and cache key forms pass after the check, with no approval"
ASKED = "new request members, values, ID forms, cache key forms and models can be approved instead of refused"
POLICY = "latet_rules: 1\nunknown_members: refuse\n"
CHECK = Config(unknown_members="check")  # a person on `check`, which is no longer the default since 0.16.0 (`ask` is)


def test_a_policy_that_says_refuse_raises_check_and_finds_check_below_it():
    floor = parse_policy(POLICY)
    assert floor.keys == {"unknown_members"} and floor.notices == ()
    assert policy_json(floor)["unknown_members"] == "refuse"
    raised = raise_to_floor(floor, Config())
    assert raised.unknown_members == "refuse" and effective_unknown_members(raised, None) == "refuse"
    assert below_floor(floor, CHECK) == [LOWERED]
    assert below_floor(floor, Config()) == [ASKED]  # the default, `ask`, is below `refuse` too
    assert below_floor(floor, Config(unknown_members="refuse")) == []
    assert below_floor(floor, raised) == []


def test_every_project_is_raised_with_it():
    floor = parse_policy(POLICY)
    raised = raise_to_floor(floor, Config(projects=[ProjectEntry(path="C:/work/shop", profile="max")]))
    assert effective_config(raised, None, raised.projects[0])[0].unknown_members == "refuse"


def test_a_company_policy_may_force_ask(signer):
    """Locked, `ask` raises a person on `check` to `ask` and keeps a person's `refuse`; it stays once the license ends."""
    text = "latet_rules: 1\nunknown_members: ask\n"
    floor = parse_policy(text)
    assert floor.keys == {"unknown_members"} and floor.unread == frozenset() and floor.notices == ()
    assert policy_json(floor)["unknown_members"] == "ask"
    raised = raise_to_floor(floor, Config())
    assert raised.unknown_members == "ask" and effective_unknown_members(raised, None) == "ask"
    kept = raise_to_floor(floor, Config(unknown_members="refuse"))
    assert kept.unknown_members == "refuse" and effective_unknown_members(kept, None) == "refuse"
    assert below_floor(floor, CHECK) == [LOWERED] and below_floor(floor, raised) == []
    assert below_floor(floor, Config()) == []  # the default, `ask`, is at the floor
    assert below_floor(floor, Config(unknown_members="refuse")) == []
    # A project of yours that asks or refuses is raised with your settings, never lowered.
    projects = [ProjectEntry(path="C:/work/shop"), ProjectEntry(path="C:/work/billing", unknown_members="refuse")]
    raised = raise_to_floor(floor, Config(projects=projects))
    assert [effective_config(raised, None, entry)[0].unknown_members for entry in raised.projects] == ["ask", "refuse"]
    # Once the trial ends, the forced `ask` stays.
    clock = Clock(at("2026-11-01"))
    licensing = Licensing(MemoryLicenses(), clock=clock, count_users=lambda: None, keys=signer.keys)
    licensing.install(signer.make(**TRIAL))
    policy = _policed(licensing, clock, text)
    clock.now = at("2026-12-03")
    assert not licensing.manageable() and licensing.licensed("locked-rules")
    policy.refresh()
    lapsed = policy.floor()
    assert lapsed is not None and below_floor(lapsed, CHECK) == [LOWERED]
    assert effective_unknown_members(raise_to_floor(lapsed, CHECK), None) == "ask"


def test_a_policy_that_forces_refuse_finds_ask_below_it():
    floor = parse_policy(POLICY)
    assert below_floor(floor, Config(unknown_members="ask")) == [ASKED]
    assert raise_to_floor(floor, Config(unknown_members="ask")).unknown_members == "refuse"


def test_a_policy_that_says_check_locks_nothing_and_is_said():
    floor = parse_policy("latet_rules: 1\nunknown_members: check\n")
    assert floor.keys == frozenset() and floor.unread == {"unknown_members"}
    assert [notice.split(":")[0] for notice in floor.notices] == ["unknown_members"]
    assert raise_to_floor(floor, CHECK).unknown_members == "check" and raise_to_floor(floor, Config()) == Config()


class _Store:
    """ee_policy in memory: one row."""

    def __init__(self):
        self.kept = None

    def stamp(self, *, conn=None):
        return None if self.kept is None else (self.kept.etag, self.kept.set_at)

    def load(self):
        return self.kept

    def save(self, policy, *, conn=None):
        self.kept = policy

    def delete(self, *, conn=None):
        had, self.kept = self.kept is not None, None
        return had


def _policed(licensing, clock, text=POLICY):
    """A server's policy, ``text`` (forcing `refuse`), its floor weighed with ``licensing`` at each look."""
    store = _Store()
    floor = parse_policy(text)
    store.kept = StoredPolicy(text, floor.etag, clock(), "admin:t_ab12")
    return ServerPolicy(
        store, publish=lambda channel, message: True, origin="https://latet.acme.lan",
        licensed=lambda: licensing.licensed("locked-rules"), clock=clock,
    )  # fmt: skip


def test_the_forced_refuse_stays_once_a_trial_ends(signer):
    clock = Clock(at("2026-11-01"))
    licensing = Licensing(MemoryLicenses(), clock=clock, count_users=lambda: None, keys=signer.keys)
    licensing.install(signer.make(**TRIAL))
    policy = _policed(licensing, clock)
    assert effective_unknown_members(raise_to_floor(policy.floor(), Config()), None) == "refuse"
    clock.now = at("2026-12-03")  # the trial's last day was 2026-12-02: no grace
    assert not licensing.manageable() and licensing.licensed("locked-rules")
    policy.refresh()
    floor = policy.floor()
    assert floor is not None and effective_unknown_members(raise_to_floor(floor, Config()), None) == "refuse"


def test_the_forced_refuse_stays_once_a_paid_license_ends_and_its_grace_with_it(signer):
    clock = Clock(at("2027-03-01"))
    licensing = Licensing(MemoryLicenses(), clock=clock, count_users=lambda: None, keys=signer.keys)
    licensing.install(signer.make())  # its last day 2027-10-31, then 30 days of grace, then the pause
    policy = _policed(licensing, clock)
    clock.now = at("2028-01-15")
    policy.refresh()
    floor = policy.floor()
    assert floor is not None and below_floor(floor, CHECK) == [LOWERED]
    assert effective_unknown_members(raise_to_floor(floor, CHECK), None) == "refuse"
