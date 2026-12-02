"""What a release of Latet learns that people had to approve before (``notes/unknown-values-design.md`` §4, "When a
release declares it"): a new value, an ID's or a cache key's shape, a model or a member's value that this release's
request profiles read as known, each named in ``DECLARED`` exactly as the approvals of it were made.

At the first start of that release, each approval by value of exactly that part (its request profile, its destination's
name, its kind, its place and what its card showed) moves to ``declared`` (``parts_service.NewParts.refresh``, through
its backend's ``declare``): it grants nothing from then on, since Latet knows the part itself, and it ends then, so that
it stays listed as *Now known to Latet* for 30 days before it is let go (``parts_service.KEPT_AFTER``). The move only
narrows: an approval by its kind (it names no value), one of another place, destination, profile or value, and one
revoked are left as they are; one moved already is not moved again, so that two instances of a server that start the
release at once move it once.

Each entry has its witness in ``tests/unit/test_declared_parts.py`` (``WITNESSES``): a body that carries the part at its
place, which this release's walk reads under ``refuse`` with no part reported. Releasing Latet (``docs/src/content/docs/
releasing.md``) says to add both. 0.16.0 declares nothing.

An entry holds Latet's own words for what it declares, as a request profile does: never a request's text."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Final, get_args

from latet.gateway.approved_parts import IN_FORCE, ApprovedPart, end_at
from latet.gateway.new_parts import PartKind

# Who a server's administration log says moved an approval to ``declared``: Latet itself, as it starts (as the server's
# own entries name it, ``setting.defaulted``).
ACTOR: Final = "server"
_KINDS: frozenset[str] = frozenset(get_args(PartKind))


@dataclass(frozen=True, slots=True)
class Declared:
    """A part a release declares: ``profile`` (a request profile's id), ``destination`` (a destination's name),
    ``kind``, ``place`` (its canonical pointer, as a part names it), ``shown`` (its value, an ID's or a cache key's
    shape, a model's name: what the cards and the approvals of it showed) and ``since`` (the release that declares it,
    which the administration log names)."""

    profile: str
    destination: str
    kind: PartKind
    place: str
    shown: str
    since: str

    def __post_init__(self) -> None:
        texts = (self.profile, self.destination, self.place, self.shown, self.since)
        if self.kind not in _KINDS or not all(isinstance(text, str) and text for text in texts):
            raise ValueError("a declaration names its request profile, destination, kind, place, value and release")

    def key(self) -> tuple[str, str, str, str, str]:
        """What an approval of it names: its request profile, destination's name, kind, place and value."""
        return (self.profile, self.destination, self.kind, self.place, self.shown)


DECLARED: tuple[Declared, ...] = ()


def declaring(row: ApprovedPart, declared: Iterable[Declared]) -> Declared | None:
    """The entry of ``declared`` that names the approval ``row`` exactly, where it is one a release moves: an approval
    in force (active, or suspended by R-100) by its value, of that request profile, destination's name, kind, place and
    value. None for any other: an approval by its kind, one revoked or declared already, one of anything else."""
    part = row.part
    if not row.by_value or part.shown is None or row.state not in IN_FORCE:
        return None
    named = (row.profile, row.destination.name, part.kind, part.place, part.shown)
    return next((entry for entry in declared if entry.key() == named), None)


def declared_at(row: ApprovedPart, now: datetime) -> ApprovedPart:
    """``row`` declared at ``now`` (its store's own time): its state ``declared``, its end moved back to then (never
    before it was granted), so that it is listed 30 days and then let go, as a revoked one is."""
    return replace(row, state="declared", ends=end_at(row, now))
