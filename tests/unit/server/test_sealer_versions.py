"""A keyed hash made with a version of the key that the sealer names (``Sealer.keyed_at``): what a record keyed by
hashes needs to find its rows again once a version of the master key is added (``ee.new_part_met``, spec §5.6 of
``notes/company-met-record-design.md``); and a value sealed with a version it names (``Sealer.seal``'s ``version``),
which an instance that holds only that version opens (the record's reopens, sealed with the first)."""

import pytest
from cryptography.exceptions import InvalidTag

from latet.server.sealing import Sealer


def test_keyed_at_hashes_with_the_version_named():
    one, two = bytes(range(32)), bytes(range(1, 33))
    old, both = Sealer([one], b"p"), Sealer([one, two], b"p")
    assert both.keyed_at("x", 1) == old.keyed("x") and both.keyed_at("x", 2) == both.keyed("x")
    assert both.keyed_at("x", 1) != both.keyed_at("x", 2)
    with pytest.raises(ValueError, match="not held"):
        both.keyed_at("x", 3)


def test_keyed_at_hashes_with_no_version_it_does_not_hold():
    sealer = Sealer(bytes(range(32)), b"p")
    for version in (0, -1, 2):
        with pytest.raises(ValueError, match="not held"):
            sealer.keyed_at("x", version)


def test_a_purpose_keeps_its_hashes_apart_at_every_version():
    one, two = bytes(range(32)), bytes(range(1, 33))
    mine, theirs = Sealer([one, two], b"p"), Sealer([one, two], b"q")
    assert all(mine.keyed_at("x", version) != theirs.keyed_at("x", version) for version in (1, 2))


def test_a_value_sealed_with_the_first_version_opens_where_only_it_is_held():
    one, two = bytes(range(32)), bytes(range(1, 33))
    old, both = Sealer([one], b"p"), Sealer([one, two], b"p")
    sealed = both.seal_json({"requester": "u_ann"}, "here", version=1)
    assert old.open_json(sealed, "here") == {"requester": "u_ann"} == both.open_json(sealed, "here")
    with pytest.raises(InvalidTag):
        old.open_json(sealed, "elsewhere")  # bound to its place, as the last version's seals are
    with pytest.raises(ValueError, match="not held"):
        old.open_json(both.seal_json({"requester": "u_ann"}, "here"), "here")  # the last version's: not old's
    assert both.open(both.seal(b"x", "here", version=2), "here") == b"x" == both.open(both.seal(b"x", "here"), "here")


def test_a_seal_with_no_version_it_does_not_hold_is_refused():
    sealer = Sealer([bytes(range(32)), bytes(range(1, 33))], b"p")
    for version in (0, -1, 3):
        with pytest.raises(ValueError, match="not held"):
            sealer.seal(b"x", "here", version=version)
