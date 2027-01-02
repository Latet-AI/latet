"""E5's tests: E3's cluster of two instances of one licensed server, its clock (E1's licenses are valid then), and the
company of four that asks and decides in many of them."""

import pytest

from latet.ee.roles import Role

from ..people.server_support import BY_HAND, Clock, add_person, start, stop


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def cluster(instances, licensed, clock):
    found = start(instances, licensed, clock)
    try:
        yield found
    finally:
        stop(found)


@pytest.fixture
def company_of_four(cluster):
    """Emily asks; Mark and Daniel decide for the security team; Alice is an auditor. Who decides: the security team."""
    emily = add_person(cluster, "Emily Carter", "emily.carter@acme.com")
    mark = add_person(cluster, "Mark Ellis", "mark.ellis@acme.com", Role.SECURITY)
    daniel = add_person(cluster, "Daniel Hayes", "daniel.hayes@acme.com", Role.SECURITY)
    alice = add_person(cluster, "Alice Wong", "alice.wong@acme.com", Role.AUDITOR)
    both = {"changes": "security", "live_review": "security"}
    cluster.server.edition.settings_store.set_section("approvals", both, actor=BY_HAND)
    for server in cluster.servers:
        server.edition.refresh()
    return cluster, emily, mark, daniel, alice
