"""The company's approvals of new parts follow central approvals licence state by licence state
(``notes/unknown-values-design.md`` §4, Task 14 of ``notes/unknown-values-plan.md``): while a license is valid, ending
soon, in its grace or paused, the security team decides and its approvals apply; after a trial, cards wait, nobody
decides and the company's approvals stop applying; only a logged removal of the license hands the decisions back to
each person, and the company's approvals stop applying then too."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from ...server.test_new_parts_space import provider
from ..licenses import at
from ..people.server_support import API, BY_HAND, SERVER_TESTS, UI, add_person, end_trial, license, on_trial, paused
from .test_new_parts_company import approved_by_security, asking, codex, decide, listed, machine, waited
from .test_routes import company  # noqa: F401 - the fixture: Emily asks, Mark and Daniel are security, Alice audits

pytestmark = SERVER_TESTS


def _valid(cluster) -> None:
    return None


def _expiring(cluster) -> None:
    license(cluster, expires="2027-03-20")  # 19 days left on the fixture's day, 2027-03-01


def _grace(cluster) -> None:
    license(cluster, expires="2027-03-10")
    cluster.clock.now = at("2027-03-20")  # ten days past its last day, within the 30 of grace
    for server in cluster.servers:
        server.edition.refresh()


def _state(cluster) -> str:
    return cluster.server.edition.standing().state.value


DECIDING: dict[str, Callable[..., None]] = {
    "valid": _valid,
    "expiring": _expiring,
    "grace": _grace,
    "paused": paused,
}


def _unusable(cluster) -> None:
    """The license's row as a damaged one leaves it (or one signed with a key this release does not know): a document
    that does not verify, beside the features its installer verified, which what protects keeps (M1). Every instance
    reads it again."""
    with cluster.server.db.transaction() as conn:
        conn.execute("UPDATE ee_license SET document = %s, version = version + 1 WHERE id = 1", (b"not a license",))
    for server in cluster.servers:
        server.edition.refresh()


@pytest.mark.parametrize("state", [*DECIDING, "trial-ended", "invalid", "removed"])
def test_licence_states(company, monkeypatch, state):  # noqa: F811
    cluster, emily, mark, _, _ = company
    sent = provider(monkeypatch)
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    if state == "trial-ended":
        on_trial(cluster)
    elif state in DECIDING:
        DECIDING[state](cluster)
        assert _state(cluster) == state
    hers, his = machine(cluster, emily), machine(cluster, bob)
    asking(cluster, emily)
    asking(cluster, bob)
    waited(codex(cluster, hers))
    approved_by_security(cluster, mark)  # while the license lets the security team decide
    assert codex(cluster, hers).status_code == 200 and codex(cluster, his).status_code == 200
    if state in DECIDING:  # the security team decides, and its approvals apply
        waited(codex(cluster, his, "mega"))
        [card] = listed(cluster, mark)
        assert decide(cluster, mark, card["id"]).status_code == 200
        assert codex(cluster, his, "mega").status_code == 200 and len(sent) == 3
        return
    if state == "trial-ended":  # cards wait, nobody decides, the company's approvals stop applying
        end_trial(cluster)
        assert _state(cluster) == "trial-ended"
        waited(codex(cluster, hers))
        [card] = listed(cluster, mark)
        refused = decide(cluster, mark, card["id"])
        assert refused.status_code == 403 and refused.json()["code"] == "trial-ended", refused.text
        waited(codex(cluster, hers))
        assert len(sent) == 2
        return
    if state == "invalid":  # R39 (c): a file that cannot be used keeps protecting, and widens nothing
        _unusable(cluster)
        assert _state(cluster) == "invalid" and cluster.server.edition.licensing.licensed("approvals")
        waited(codex(cluster, hers))  # the company's approval no longer lets her through; her card waits
        [card] = listed(cluster, mark)
        assert decide(cluster, mark, card["id"]).status_code == 403  # nobody decides for the company on it
        waited(codex(cluster, his))
        assert len(sent) == 2
        return
    # A logged removal: each person decides on their own, and the company's approvals stop applying.
    assert cluster.server.edition.remove_license(actor=BY_HAND)
    for server in cluster.servers:
        server.edition.refresh()
    waited(codex(cluster, his), security=False)
    waited(codex(cluster, hers), security=False)
    from ..events.servers import company_session

    company_session(cluster, emily, "code")
    [card] = cluster.a.get(f"{API}/new-parts").json()["cards"]
    assert (card["scope_kind"], card["waiting_for"]) == ("identity", "you")
    mine = cluster.a.post(f"{API}/new-parts/{card['id']}", json={"action": "approve"}, headers=UI)
    assert mine.status_code == 200, mine.text
    assert codex(cluster, hers).status_code == 200
    waited(codex(cluster, his), security=False)
    assert len(sent) == 3
