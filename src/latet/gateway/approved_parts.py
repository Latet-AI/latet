"""The approved new part (``notes/unknown-values-design.md`` §4): what a card's approval makes, and the in-memory index
that admits a request's new parts by it and vets them at every send.

An approval is exact (review I-9a): a value, an id's or a cache key's shape and a model by what its card showed
(Ruling R13); a new member's leaf by its value whenever the card showed one, by its kind alone only where it could show
none, or, where the decider chose it for a leaf whose value is a string, as any text there (§4a): any string at that
place, holder and leaf, as an exception typed ``string`` admits one, its value never kept. It applies to one scope (a
person's identity, an API key, or every person and key of a company), one destination (its name and its origin
together) and one request profile. It lasts 90 days at most, and carries over a later body revision only where the
revision left its place alone (R-100), suspended otherwise. Approvals are bounded when they are made, never when routes
are built, and they stay outside the settings and the routes: they are looked up when a request is judged.

An approval holds a request's value, a member's name and the place it was met at, the client's text: sealed where it is
kept, and never in what formats one (R-79)."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Literal, cast, get_args
from urllib.parse import urlsplit

from latet.gateway import body_selectors, request_profiles
from latet.gateway.new_parts import Leaf, NewPart, PartKind, word_like
from latet.gateway.request_policy import body_protocol

APPROVAL_DAYS = 90  # how long an approval lasts at most: an exception's longest (§4)
IDENTITY_APPROVALS_MOST = 128  # the approvals in force at once for a person, or for an API key
COMPANY_APPROVALS_MOST = 512  # for a company's every person and key
REQUESTERS_KEPT = 64  # the requesters an approval keeps, as a card's tally does

ScopeKind = Literal["identity", "key", "company"]
Issuer = Literal["owner", "person", "administration", "security", "controllers"]
PartState = Literal["active", "suspended", "declared", "revoked"]

_SCOPES: frozenset[str] = frozenset(get_args(ScopeKind))
_ISSUERS: frozenset[str] = frozenset(get_args(Issuer))
_STATES: frozenset[str] = frozenset(get_args(PartState))
_KINDS: frozenset[str] = frozenset(get_args(PartKind))
_LEAVES: frozenset[str] = frozenset(get_args(Leaf))
# What holds its room in the bound, until revoked, declared or ended; what a release that declares it moves.
IN_FORCE: frozenset[str] = frozenset({"active", "suspended"})
# Who may issue an approval of each scope (Ruling R24): a company's is its security team's; a key's the
# administration's, its controllers' or (under central approvals) the security team's; a person's their own (``owner``
# on a computer) or, for a card of their own destination under central approvals, the security team's (§4).
_ISSUED_FOR: dict[str, frozenset[str]] = {
    "company": frozenset({"security"}),
    "key": frozenset({"administration", "controllers", "security"}),
    "identity": frozenset({"person", "owner", "security"}),
}
# When a person's or a key's approval counts, by who issued it (Ruling R24, as ``request_policy.counted`` reads an
# exception's issuer): what the person issued only while each person decides on theirs (``own_counts``); what Latet
# Enterprise's security team or a key's controllers issued only while the company's approvals apply
# (``company_counts``, so that a trial's end stops them too); the administration's always.
_OWN_ISSUERS = frozenset({"person", "owner"})
_ENTERPRISE_ISSUERS = frozenset({"security", "controllers"})
_WHOSE = {"company": "the company", "key": "an API key", "identity": "a person"}
_LASTS = timedelta(days=APPROVAL_DAYS)
APPROVAL_ID = re.compile(r"a[0-9a-f]{10}")  # an approval's id, as ``approval_id`` makes them
# The place of a model in a URL's path (``request_profiles._model``): no pointer, read by the request profiles'
# revision rather than a body's.
_PATH = "path"
_DEFAULT_PORTS = {"https": 443, "http": 80, "wss": 443, "ws": 80}
RECORD = 1  # the version of an approval's record (``to_record``): one of another version is not read


def may_issue(scope: ScopeKind, issuer: str) -> bool:
    """Whether an approval for a scope of that kind is ever issued by ``issuer`` (Ruling R24): a company's by its
    security team alone; a key's by the administration, its controllers or the security team; a person's by that
    person or the security team."""
    return issuer in _ISSUED_FOR.get(scope, frozenset())


class NotRenewable(ValueError):
    """An approval revoked or now known to Latet (declared), or, where only one in use is renewed (the security team's
    renewal), one that ended or is suspended: never renewed, and nothing was written."""

    def __init__(self) -> None:
        super().__init__("an approval revoked, declared, ended or suspended is not renewed")


class NotWeighed(NotRenewable):
    """A company approval that keeps nothing of what its decision weighed (made by 0.17.0 or earlier, or rewritten by
    such an instance; or past the bounds of what is kept, ``Weighed.overflowed``), or whose kept inputs cannot be read
    whole as its record names them (``WeighedApart``): the security team renews it no more, nothing was written; it
    ends, and a new card opens."""

    def __init__(self) -> None:
        ValueError.__init__(self, "an approval that keeps nothing of its decision is not renewed")


class ApprovalGone(LookupError):
    """No approval of that id kept any more, where one was read just before (pruned meanwhile, on any instance):
    nothing was written; answered as any approval no longer kept."""

    def __init__(self) -> None:
        super().__init__("no approval of that id is kept any more")


class ApprovalsFull(Exception):
    """No room for the approvals asked for in their scope: ``most`` in force at once (128 for a person or an API key,
    512 for a company). Its words name the bound, never a part."""

    def __init__(self, scope: ScopeKind, most: int) -> None:
        self.scope = scope
        self.most = most
        super().__init__(f"no room for another approved part: {most} at most for {_WHOSE[scope]}")


@dataclass(frozen=True, slots=True)
class PartsScope:
    """Whom an approval applies to: a person's identity (``owner``: its id, ``""`` on a computer, where it is you), an
    API key (its id), or every person and key of the company (``owner`` ``""``)."""

    kind: ScopeKind
    owner: str

    def __post_init__(self) -> None:
        if self.kind not in _SCOPES or not isinstance(self.owner, str):
            raise ValueError("not a scope of approvals")
        if (self.kind == "company" and self.owner) or (self.kind == "key" and not self.owner):
            raise ValueError("not a scope of approvals")


def destination_origin(base_url: str) -> str:
    """A destination's origin, from its base URL: ``scheme://host:port``, its scheme and host in lowercase and its port
    always written (443 or 80 where the URL gives none), with no path, query or credentials. Raises ``ValueError`` for
    a URL with no scheme or host, a port that is not one, or no port for a scheme with no default; its words never
    quote the URL, which may hold a credential."""
    try:
        parts = urlsplit(base_url)
        port = parts.port
        host = parts.hostname
    except ValueError:
        raise ValueError("a destination's address that cannot be read") from None
    scheme = parts.scheme.lower()
    if not scheme or not host:
        raise ValueError("a destination's address needs a scheme and a host")
    if port is None:
        port = _DEFAULT_PORTS.get(scheme)
        if port is None:
            raise ValueError("a destination's address with no port, of a scheme with no default port")
    return f"{scheme}://[{host}]:{port}" if ":" in host else f"{scheme}://{host}:{port}"


@dataclass(frozen=True, slots=True)
class Destination:
    """Where an approval applies: a destination's name and its origin together (builder check 2), the origin as
    ``destination_origin`` writes it, so that the same name at another address is another destination."""

    name: str
    origin: str

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("a destination's name")
        if not isinstance(self.origin, str) or destination_origin(self.origin) != self.origin:
            raise ValueError("a destination's origin, as destination_origin writes it")


def _aware(value: object) -> bool:
    return isinstance(value, datetime) and value.utcoffset() is not None


# The inputs a company approval keeps of the requesters' rule (``Weighed``): ``WEIGHED_MOST`` identities at most in
# all its lists, and ``WEIGHED_PEOPLE_MOST`` people at most in all its sets. Past either, it keeps that it overflowed,
# and nobody renews it (a renewal weighs it as the decision did, or not at all).
WEIGHED_MOST = 2_048
WEIGHED_PEOPLE_MOST = 8_192
Weighs = tuple[tuple[str, frozenset[str]], ...]  # identities, each with a set of people's ids, in a kept order


def _weighs(value: object) -> bool:
    """Whether ``value`` is a tuple of pairs, each an identity's id (once) and a frozenset of people's ids."""
    if type(value) is not tuple:
        return False
    seen: set[str] = set()
    for pair in value:
        if type(pair) is not tuple or len(pair) != 2:
            return False
        one, whom = pair
        if not isinstance(one, str) or one in seen or type(whom) is not frozenset:
            return False
        if not all(isinstance(person, str) for person in whom):
            return False
        seen.add(one)
    return True


@dataclass(frozen=True, slots=True, repr=False)
class Weighed:
    """What the requesters' rule weighed of a part when the security team approved it for the company
    (``ApprovedPart.weighed``), so that a renewal weighs it again as it was then, besides as things stand now: whom
    each requester stood for then (``people``: a person themselves, an API key its controllers then, an identity gone
    nobody), and what the record of who met each company field said of the part (``met``: its requesters, each with the
    people behind it; ``fields``: those it kept by the part's field alone; ``closed``: every closed record that
    lasted), each with its people. The tally's requesters are the approval's own. ``overflowed``: the inputs passed
    ``WEIGHED_MOST`` or ``WEIGHED_PEOPLE_MOST``, none is kept, and nobody renews the approval. Its repr counts them and
    names none."""

    people: Weighs = ()
    met: Weighs = ()
    fields: Weighs = ()
    closed: Weighs = ()
    overflowed: bool = False

    def __post_init__(self) -> None:
        lists = (self.people, self.met, self.fields, self.closed)
        if type(self.overflowed) is not bool or not all(_weighs(one) for one in lists):
            raise ValueError("an approval's weighed requesters")
        if self.overflowed and any(lists):
            raise ValueError("an approval's weighed requesters")
        if sum(map(len, lists)) > WEIGHED_MOST or _people_in(lists) > WEIGHED_PEOPLE_MOST:
            raise ValueError("an approval's weighed requesters")

    def __repr__(self) -> str:
        return (
            f"Weighed(people={len(self.people)}, met={len(self.met)}, fields={len(self.fields)}, "
            f"closed={len(self.closed)}, overflowed={self.overflowed})"
        )


def _people_in(lists: Iterable[Weighs]) -> int:
    return sum(len(whom) for pairs in lists for _one, whom in pairs)


_DIGEST = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True, repr=False)
class WeighedApart:
    """What an approval's record says of the inputs its decision weighed (``Weighed``) where its store keeps them apart
    from it (the company's, in a column of their own that no read of the approvals fetches, so that a refresh never
    reads them): the SHA-256 of their text (``weighed_text``), and whether they overflowed. Never the inputs: only the
    security team's renewal reads them, from the store (``PartsBackend.weighed``), which gives them only where they
    open under the approval's id and their text has this digest (``weighed_opened``), and refuses the renewal
    otherwise (``NotWeighed``). Its repr names no digest."""

    digest: str
    overflowed: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.digest, str) or not _DIGEST.fullmatch(self.digest) or type(self.overflowed) is not bool:
            raise ValueError("an approval's weighed requesters")

    def __repr__(self) -> str:
        return f"WeighedApart(overflowed={self.overflowed})"


def renewable(row: ApprovedPart) -> bool:
    """Whether the security team can renew ``row`` at all: it keeps what its decision weighed, whole (``weighed``,
    not overflowed, held or kept apart); otherwise nobody renews it (``NotWeighed``)."""
    return row.weighed is not None and not row.weighed.overflowed


def weighed_held(row: ApprovedPart) -> Weighed:
    """The inputs ``row`` holds itself, whole (a store that keeps none apart: a computer's, a space's), for a renewal;
    ``NotWeighed`` where it holds none, they overflowed, or its record names them kept apart."""
    kept = row.weighed
    if type(kept) is not Weighed or kept.overflowed:
        raise NotWeighed()
    return kept


def weighed_text(kept: Weighed) -> str:
    """The text of ``kept`` as a store keeps it apart from its approval's record (``weighed_opened`` reads it), and
    its record names it by digest; sealed padded (``weighed_padded``)."""
    return json.dumps(_weighed_record(kept), ensure_ascii=False)


# The size the text of an approval's kept inputs is padded to before its store seals it apart (``weighed_padded``): one
# for every approval (past it a multiple of it, never reached under the bounds). Their sealed length would otherwise
# tell anyone who reads the database about how many people met each part an approval let through (some 72 bytes each);
# the bounds (``WEIGHED_MOST`` identities of 12 characters, ``WEIGHED_PEOPLE_MOST`` people) come to about 180 KB, so
# that the length tells nothing of them. 128 MiB for the 512 approvals a company keeps in force.
WEIGHED_SIZE = 262_144

# The sizes a build before the one size padded the text to (16 KiB, the first of two): such a column still reads, with
# exactly that padding, until a renewal seals it again at ``WEIGHED_SIZE``.
_WEIGHED_SEALED_BEFORE = (16_384,)


def weighed_padded(text: str) -> bytes:
    """``text`` (``weighed_text``) as a store seals it apart: UTF-8, spaces after it up to ``WEIGHED_SIZE`` (past it,
    up to a multiple of it). The text of inputs ends in its closing brace, so that ``weighed_opened`` takes the spaces
    off whole; a text sealed bare (by 0.18.0) reads as it is."""
    return _padded(text.encode(), WEIGHED_SIZE)


def _padded(data: bytes, size: int) -> bytes:
    return data + b" " * (-(-len(data) // size) * size - len(data))


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def kept_apart(row: ApprovedPart) -> tuple[ApprovedPart, str | None]:
    """``row`` as a store that keeps the inputs apart writes its record (``WeighedApart``: their digest alone), with
    the text it keeps apart (``weighed_text``); ``row`` and None where it holds no inputs whole (none, or named kept
    apart already: a later write leaves what is kept apart as it is)."""
    kept = row.weighed
    if type(kept) is not Weighed:
        return row, None
    text = weighed_text(kept)
    return replace(row, weighed=WeighedApart(_digest(text), kept.overflowed)), text


def weighed_named(text: str, apart: WeighedApart) -> str:
    """``text`` as a store opened it, less the spaces it was padded with (``weighed_opened``'s words), where it has the
    digest ``apart`` names; ``ValueError`` otherwise, or for spaces that are not exactly such a padding (a stray space
    is another text). Not read as inputs: ``weighed_opened`` reads them."""
    bare = text.rstrip(" ")
    data, opened = bare.encode(), text.encode()
    if bare != text and (
        opened != weighed_padded(bare)
        and not any(len(data) <= size and opened == _padded(data, size) for size in _WEIGHED_SEALED_BEFORE)
    ):
        raise ValueError("an approval's weighed requesters that cannot be read")
    if not hmac.compare_digest(_digest(bare), apart.digest):
        raise ValueError("an approval's weighed requesters that cannot be read")
    return bare


def weighed_opened(text: str, apart: WeighedApart) -> Weighed:
    """The inputs kept apart, from their ``text`` as a store opened it, less the spaces it was padded with: exactly
    those ``weighed_padded`` adds, or those a build before the one size added (up to 16 KiB, for a text that fits),
    or none where it was sealed bare (by 0.18.0); only where it has the digest ``apart`` names (the approval's own
    record, sealed) and reads as inputs that overflowed as ``apart`` says. Raises ``ValueError`` otherwise; its words
    never quote the text."""
    try:
        kept = _weighed_from(json.loads(weighed_named(text, apart)))
        if type(kept) is not Weighed or kept.overflowed != apart.overflowed:
            raise ValueError
        return kept
    except (TypeError, ValueError, RecursionError):
        raise ValueError("an approval's weighed requesters that cannot be read") from None


def weighed_kept(
    people: Mapping[str, Collection[str]],
    met: Mapping[str, Collection[str]],
    fields: Mapping[str, Collection[str]],
    closed: Mapping[str, Collection[str]],
) -> Weighed:
    """What an approval keeps of the requesters' rule's inputs at its decision (``Weighed``), each list in its order:
    whole, or, past its bounds, only that it overflowed (never a list cut short)."""

    def pairs(given: Mapping[str, Collection[str]]) -> Weighs:
        return tuple((one, frozenset(whom)) for one, whom in given.items())

    lists = (pairs(people), pairs(met), pairs(fields), pairs(closed))
    if sum(map(len, lists)) > WEIGHED_MOST or _people_in(lists) > WEIGHED_PEOPLE_MOST:
        return Weighed(overflowed=True)
    return Weighed(*lists)


@dataclass(frozen=True, slots=True, repr=False)
class ApprovedPart:
    """One approved new part: ``part`` as its card showed it, approved by its value (``by_value``) or, a member's leaf
    the card could show no value of, by its kind; or, a member's leaf whose value is a string, as any text there
    (``any_text``, design §4a: its part keeps no value, its ``shown`` None and its length 0); for ``scope``,
    ``destination`` and ``profile`` (the request profile's id); issued by ``issuer`` and approved by ``approver`` (an
    identity's or a token's id, ``""`` on a computer); ``granted`` and ending at ``ends``, 90 days later at most;
    stamped with the request profiles' ``revision`` and its body protocol's ``body_revision`` (None for a model in the
    path, or a profile with no body), which R-100 reads; the first ``REQUESTERS_KEPT`` identities whose requests met it;
    for a company's, those who refused it for themselves (``refused_by``); and its ``state``. ``weighed``: what the
    requesters' rule weighed of the part when the security team approved it (``Weighed``), which a renewal weighs again
    as it was then, and which every write carries forward unchanged; or, read from a store that keeps them apart, only
    their digest and whether they overflowed (``WeighedApart``), the inputs read for a renewal alone
    (``PartsBackend.weighed``). None where no decision that weighs the rule made it (one made before approvals kept it,
    or by no requesters' rule): the security team renews it no more (``NotWeighed``).

    Its part holds the client's text (a value, a member's name, its place and holder): its repr, and so its str, names
    only its id, kind, state, scope, issuer, end and whether it is any text, Latet's own words (R-79)."""

    id: str
    part: NewPart
    by_value: bool
    destination: Destination
    profile: str
    scope: PartsScope
    issuer: Issuer
    approver: str
    granted: datetime
    ends: datetime
    revision: str
    body_revision: str | None
    requesters: tuple[str, ...] = ()
    refused_by: frozenset[str] = frozenset()
    state: PartState = "active"
    any_text: bool = False
    weighed: Weighed | WeighedApart | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not APPROVAL_ID.fullmatch(self.id):
            raise ValueError("an approved part's id")
        if type(self.part) is not NewPart or type(self.by_value) is not bool:
            raise ValueError("an approved part's part")
        if self.part.shown is None and self.part.kind != "member":
            raise ValueError("a new value, ID, cache key or model is approved by its value alone")
        if self.by_value != (self.part.shown is not None):
            raise ValueError(
                "a part is approved by its value where its card showed one, by its kind where it showed none"
            )
        if type(self.any_text) is not bool:
            raise ValueError("an approved part's any text")
        if self.any_text and (
            self.by_value or self.part.kind != "member" or self.part.leaf != "string" or self.part.shown is not None
        ):
            raise ValueError("any text is approved at a new field whose value is a string alone, and keeps no value")
        if type(self.destination) is not Destination or type(self.scope) is not PartsScope:
            raise ValueError("an approved part's destination or scope")
        if not isinstance(self.profile, str) or not self.profile:
            raise ValueError("an approved part's request profile")
        if self.issuer not in _ISSUERS or self.state not in _STATES or not isinstance(self.approver, str):
            raise ValueError("an approved part's issuer, approver or state")
        if self.issuer not in _ISSUED_FOR[self.scope.kind]:
            raise ValueError(f"an approval for {_WHOSE[self.scope.kind]} is never issued so")
        if not isinstance(self.revision, str) or not isinstance(self.body_revision, str | None):
            raise ValueError("an approved part's revisions")
        if not _aware(self.granted) or not _aware(self.ends) or not self.granted <= self.ends <= self.granted + _LASTS:
            raise ValueError("an approved part lasts 90 days at most from when it was granted")
        if (
            type(self.requesters) is not tuple
            or len(self.requesters) > REQUESTERS_KEPT
            or not all(isinstance(one, str) for one in self.requesters)
        ):
            raise ValueError("an approved part's requesters")
        if type(self.refused_by) is not frozenset or not all(isinstance(one, str) for one in self.refused_by):
            raise ValueError("an approved part's refusals")
        if self.weighed is not None and type(self.weighed) not in (Weighed, WeighedApart):
            raise ValueError("an approved part's weighed requesters")

    def __repr__(self) -> str:
        return (
            f"ApprovedPart(id={self.id!r}, kind={self.part.kind!r}, state={self.state!r}, scope={self.scope.kind!r}, "
            f"issuer={self.issuer!r}, ends={self.ends.isoformat()!r}, any_text={self.any_text})"
        )


@dataclass(frozen=True, slots=True)
class PartsAdmission:
    """What the approvals made of a request's new parts: the approvals of the requester's own scope it used, the
    company's it used, and the parts none admits, which keep the request waiting; and each part an approval admitted,
    with that approval's id (``admitted``, in the order the parts were looked up), from which the record of who met each
    company field learns which of them an approval of the requester's own let through (Latet Enterprise: the addendum's
    A.3 of ``notes/company-met-record-design.md``). Its parts' repr is safe (``NewPart``)."""

    approvals: tuple[str, ...]
    company: tuple[str, ...]
    missing: tuple[NewPart, ...]
    admitted: tuple[tuple[NewPart, str], ...] = ()


NO_PARTS = PartsAdmission((), (), ())


def approval_id() -> str:
    """A new approval's id: ``a`` and 10 lowercase hexadecimal characters, as an exception's is ``x`` and 10."""
    return "a" + secrets.token_hex(5)


def approved_rule(id: str, *, company: bool) -> str:
    """The rule a decision names when an approval admitted one of its parts: the rules in force must list it, or the
    decision is not minted, so that a revoked approval stops at once (as ``body_selectors.exception_rule``)."""
    return f"company approved part {id}" if company else f"approved part {id}"


def _in_path(part: NewPart) -> bool:
    return part.kind == "model" and part.place == _PATH


def matches(approved: ApprovedPart, part: NewPart) -> bool:
    """Whether ``approved`` is an approval of ``part``: the same kind, place, holder and leaf, and, approved by its
    value, the same value, shape or name shown. Approved by its kind (a member's leaf alone, Ruling R13), it admits a
    value no card could show and never a word-like one, which is a part of its own and gets its own card (§4); approved
    as any text (§4a), a word-like string there too, so that every string at that place, holder and leaf is admitted, as
    an exception typed ``string`` admits one. Every detector reads each value all the same, before this is asked."""
    held = approved.part
    if (held.kind, held.place, held.holder, held.leaf) != (part.kind, part.place, part.holder, part.leaf):
        return False
    if approved.by_value:
        return held.shown is not None and part.shown == held.shown
    if held.kind != "member" or held.shown is not None:
        return False
    if part.shown is None:
        return True
    return approved.any_text and part.leaf == "string" and word_like(part.shown)


def carried(approved: ApprovedPart) -> bool:
    """R-100, as ``request_policy.carried`` reads an exception: whether ``approved`` still applies as this version
    reads requests. Every approval needs the request profiles' revision it was approved under to be this version's
    (``request_profiles.REVISION``) or one whose exceptions carry over to it, since the profile it names is read by
    them: that alone for a model in the path. Any other part needs its body protocol's revision too, carried over only
    where no later revision changed its place, a member holding it or one below it
    (``body_selectors.carries_over_place``). One with no body revision (a profile with no body) carries nothing, as an
    exception's body component does. One not carried is suspended, and asks again."""
    if approved.revision != request_profiles.REVISION and approved.revision not in request_profiles.CARRIES_FROM:
        return False
    if _in_path(approved.part):
        return True
    protocol = body_protocol(approved.profile)
    if protocol is None or approved.body_revision is None:
        return False
    try:
        return body_selectors.carries_over_place(
            approved.part.place, protocol, approved.body_revision, history=body_selectors.HISTORY
        )
    except body_selectors.SelectorRefused:
        return False


# What an approval issued by each says it was issued by (the dashboard's ``ApprovedView.issued_by``, and the
# administration's and the security team's lists): you, Latet Enterprise's security team, a server's administration (for
# an API key), or an API key's controllers.
ISSUED_BY: dict[str, str] = {
    "owner": "you",
    "person": "you",
    "security": "security",
    "administration": "administration",
    "controllers": "controllers",
}


def approval_state(row: ApprovedPart, viewer: str, now: datetime, grants: bool = True) -> str:
    """An approval's state as it applies now: ``revoked`` and ``declared`` (now known to Latet) as kept; a company's
    that ``viewer`` refused for themselves ``refused-for-you``; ``suspended`` as kept, where this version no longer
    carries it (R-100: it needs approval again), or where it grants them nothing now (``grants`` False: one they issued
    while their cards go to someone else, a company's once its approvals stop applying, ``NewParts.grants``); ``ended``
    past its end;
    ``active`` otherwise."""
    if row.state in ("revoked", "declared"):
        return row.state
    if row.scope.kind == "company" and viewer in row.refused_by:
        return "refused-for-you"
    if row.state == "suspended" or not carried(row) or not grants:
        return "suspended"
    return "active" if now < row.ends else "ended"


def end_at(row: ApprovedPart, now: datetime) -> datetime:
    """The end of ``row`` once it ends at ``now`` (a revoke, a release declaring it, at its store's own time): its end
    moved back to then, never before it was granted, so that it is listed 30 days more and then let go."""
    return max(row.granted, min(row.ends, now))


def room(adding: int, *, scope: PartsScope, existing: Iterable[ApprovedPart], now: datetime) -> None:
    """Raises ``ApprovalsFull`` when ``adding`` more approvals for ``scope`` would pass its bound, counted among
    ``existing``: those of that very scope in force at ``now`` (active or suspended, and not ended), a revoked or
    declared one leaving its room."""
    most = COMPANY_APPROVALS_MOST if scope.kind == "company" else IDENTITY_APPROVALS_MOST
    held = sum(1 for row in existing if row.scope == scope and row.state in IN_FORCE and now < row.ends)
    if held + adding > most:
        raise ApprovalsFull(scope.kind, most)


def any_text_part(part: NewPart) -> NewPart:
    """What an approval of any text keeps of ``part`` (§4a): its kind, place, holder, leaf and rule, never its value
    nor its length. Raises ``ValueError`` for a part that is not a new member's leaf whose value is a string: a new
    value of a known member, an ID, a cache key and a model are approved by their value alone."""
    if type(part) is not NewPart or part.kind != "member" or part.leaf != "string":
        raise ValueError("any text is approved at a new field whose value is a string alone")
    return replace(part, shown=None, length=0)


def approve_parts(
    parts: Iterable[NewPart],
    *,
    any_text: bool = False,
    scope: PartsScope,
    destination: Destination,
    profile: str,
    issuer: Issuer,
    approver: str,
    requesters: Iterable[str],
    now: datetime,
    existing: Iterable[ApprovedPart],
    weighed: Weighed | None = None,
) -> list[ApprovedPart]:
    """The approvals a card's decision makes of ``parts`` (those one request carried, or the ones the decider chose),
    each for ``scope``, ``destination`` and ``profile``, granted ``now`` for ``APPROVAL_DAYS``, stamped with the request
    profiles' revision and its body protocol's (R-100), who issued and who approved it, and the first
    ``REQUESTERS_KEPT`` of ``requesters``, with what the requesters' rule weighed of them (``weighed``,
    ``ApprovedPart.weighed``; None given, none kept). A part its card showed is approved by its value; one it
    showed nothing of only when it is a member's leaf, by its kind (Ruling R13): any other raises ``ValueError``.
    ``any_text``: each of ``parts`` approved as any text there (§4a, ``any_text_part``: a new member's leaf whose value
    is a string alone, any other raising ``ValueError``), its value not kept.

    Raises ``ApprovalsFull`` when they would pass the scope's bound, counted among ``existing`` (the approvals kept) at
    ``now``: all of them, or none. The bound is checked here, when approvals are made, never when routes are built."""
    if not _aware(now):
        raise ValueError("an approval's time, with its zone")
    given = [any_text_part(part) for part in parts] if any_text else list(parts)
    chosen = list({part.key(): part for part in given}.values())
    for part in chosen:
        if type(part) is not NewPart:
            raise ValueError("not a new part")
        if part.shown is None and part.kind != "member":
            raise ValueError(f"a new {part.kind} is approved by its value alone, and its card showed none")
    held = tuple(existing)
    room(len(chosen), scope=scope, existing=held, now=now)
    taken = {row.id for row in held}
    kept = tuple(dict.fromkeys(requesters))[:REQUESTERS_KEPT]
    protocol = body_protocol(profile)
    body_revision = body_selectors.revision(protocol) if protocol is not None else None
    made = []
    for part in chosen:
        approval = approval_id()
        while approval in taken:
            approval = approval_id()
        taken.add(approval)
        made.append(
            ApprovedPart(
                approval,
                part,
                part.shown is not None,
                destination,
                profile,
                scope,
                issuer,
                approver,
                now,
                now + _LASTS,
                request_profiles.REVISION,
                None if _in_path(part) else body_revision,
                kept,
                any_text=any_text,
                weighed=weighed,
            )
        )
    return made


def issued_counts(
    row: ApprovedPart, requester: str, *, own_counts: bool, company_counts: bool, own: bool = False
) -> bool:
    """Whether ``row`` counts for ``requester`` by whose it is and who issued it (Ruling R24), its state and its time
    apart: a company's only with ``company_counts``, never at a destination of the requester's own (``own``: even one
    of a shared name and origin, §4) and never for one who refused it for themselves; a person's or a key's for its
    owner alone, what the person issued only with ``own_counts``, what the security team or a key's controllers issued
    only with ``company_counts`` (at a destination of the person's own too: the security team decides those for that
    person alone), the administration's always."""
    if row.scope.kind == "company":
        return company_counts and not own and requester not in row.refused_by
    if row.scope.owner != requester:
        return False
    if row.issuer in _OWN_ISSUERS:
        return own_counts
    if row.issuer in _ENTERPRISE_ISSUERS:
        return company_counts
    return True  # the administration's, for a key: in every state


_Found = tuple[Destination, str, str, str, str, str]  # destination, profile, kind, place, holder, leaf


def _found(destination: Destination, profile: str, part: NewPart) -> _Found:
    return (destination, profile, part.kind, part.place, part.holder, part.leaf)


class ApprovedParts:
    """The approvals kept, as one immutable index for the requests judged until they are read again (``version``: the
    backend's counter they were read at). ``admits`` looks a request's new parts up, and ``vetted`` checks, at the
    send, that the approvals a decision used still count. Built whole from what is kept, its bounds unchecked (they are
    checked when an approval is made); each approval's R-100 reading is made once, as this version reads requests."""

    __slots__ = ("_by_id", "_carried", "_found", "_rows", "version")

    def __init__(self, rows: Iterable[ApprovedPart] = (), *, version: int) -> None:
        kept = tuple(rows)
        by_id: dict[str, ApprovedPart] = {}
        found: dict[_Found, list[ApprovedPart]] = {}
        for row in kept:
            if type(row) is not ApprovedPart:
                raise ValueError("not an approved part")
            if row.id in by_id:
                raise ValueError("two approved parts of one id")
            by_id[row.id] = row
            found.setdefault(_found(row.destination, row.profile, row.part), []).append(row)
        self.version = version
        self._rows = kept
        self._by_id = by_id
        self._carried = {row.id: carried(row) for row in kept}
        # The requester's own first, then the company's; of those, the one that ends last.
        self._found = {
            key: tuple(sorted(rows, key=lambda row: (row.scope.kind == "company", -row.ends.timestamp(), row.id)))
            for key, rows in found.items()
        }

    @property
    def rows(self) -> tuple[ApprovedPart, ...]:
        return self._rows

    def get(self, approval: str) -> ApprovedPart | None:
        return self._by_id.get(approval)

    def __len__(self) -> int:
        return len(self._rows)

    def __repr__(self) -> str:
        return f"ApprovedParts(rows={len(self._rows)}, version={self.version})"

    def _counts(
        self, row: ApprovedPart, requester: str, now: datetime, own_counts: bool, company_counts: bool, own: bool
    ) -> bool:
        if row.state != "active" or not self._carried.get(row.id, False) or not row.granted <= now < row.ends:
            return False
        return issued_counts(row, requester, own_counts=own_counts, company_counts=company_counts, own=own)

    def admits(
        self,
        parts: Iterable[NewPart],
        *,
        requester: str,
        destination: Destination,
        profile: str,
        now: datetime,
        own_counts: bool = True,
        company_counts: bool = False,
        own: bool = False,
    ) -> PartsAdmission:
        """The approvals that admit each of ``parts`` of ``requester``'s request to ``destination`` under ``profile``,
        at ``now`` (a server's database clock): one active, carried over (R-100), granted by then and not ended, of
        that destination and profile, and an approval of the part exactly (``matches``). A person's or a key's counts
        for its owner alone, by who issued it (Ruling R24): what the person issued only with ``own_counts`` (False
        while that person's cards go to the security team: it grants nothing then), what the security team or a key's
        controllers issued only with ``company_counts`` (the company's approvals in force), the administration's
        always. A company's counts only with ``company_counts``, never at a destination of the requester's own
        (``own``), and never for a requester who refused it for themselves. The requester's own is named before the
        company's. Each part admitted is given with the approval that admitted it (``PartsAdmission.admitted``)."""
        if not _aware(now):
            raise ValueError("a request's time, with its zone")
        mine: list[str] = []
        company: list[str] = []
        missing: list[NewPart] = []
        admitted: list[tuple[NewPart, str]] = []
        for part in parts:
            used = next(
                (
                    row
                    for row in self._found.get(_found(destination, profile, part), ())
                    if matches(row, part) and self._counts(row, requester, now, own_counts, company_counts, own)
                ),
                None,
            )
            if used is None:
                missing.append(part)
            else:
                (company if used.scope.kind == "company" else mine).append(used.id)
                admitted.append((part, used.id))
        return PartsAdmission(
            tuple(dict.fromkeys(mine)), tuple(dict.fromkeys(company)), tuple(missing), tuple(admitted)
        )

    def vetted(
        self,
        ids: Iterable[str],
        *,
        requester: str,
        now: datetime,
        own_counts: bool = True,
        company_counts: bool = False,
        own: bool = False,
    ) -> bool:
        """Whether every approval of ``ids`` (those a decision used, named in its evidence) still counts for
        ``requester`` at ``now``: kept, active, carried over, granted by then and not ended, and counted for its scope
        and issuer as ``admits`` reads them. Read at every send and after every wait, so that a revoke, a refusal for
        oneself, a suspension or an end stops what the approval let through."""
        if not _aware(now):
            raise ValueError("a request's time, with its zone")
        for approval in ids:
            row = self._by_id.get(approval)
            if row is None or not self._counts(row, requester, now, own_counts, company_counts, own):
                return False
        return True


def part_record(part: NewPart) -> dict[str, Any]:
    """A new part as the JSON a backend seals inside an approval's, a card's or a refused part's record
    (``part_from_record`` reads it back)."""
    return {
        "kind": part.kind,
        "place": part.place,
        "holder": part.holder,
        "leaf": part.leaf,
        "shown": part.shown,
        "length": part.length,
        "rule": part.rule,
    }


def to_record(row: ApprovedPart) -> dict[str, Any]:
    """An approval as the JSON a backend seals and keeps (``from_record`` reads it back): it holds the client's text,
    and is never kept unsealed. What the requesters' rule weighed (``weighed``) only where it keeps it: whole, or, kept
    apart (``WeighedApart``), by its digest alone; a record without it is one that kept none."""
    record: dict[str, Any] = {
        "v": RECORD,
        "id": row.id,
        "part": part_record(row.part),
        "by_value": row.by_value,
        "destination": [row.destination.name, row.destination.origin],
        "profile": row.profile,
        "scope": [row.scope.kind, row.scope.owner],
        "issuer": row.issuer,
        "approver": row.approver,
        "granted": row.granted.isoformat(),
        "ends": row.ends.isoformat(),
        "revision": row.revision,
        "body_revision": row.body_revision,
        "requesters": list(row.requesters),
        "refused_by": sorted(row.refused_by),
        "state": row.state,
        "any_text": row.any_text,
    }
    if type(row.weighed) is WeighedApart:
        record["weighed"] = {"sha256": row.weighed.digest, "overflowed": row.weighed.overflowed}
    elif type(row.weighed) is Weighed:
        record["weighed"] = _weighed_record(row.weighed)
    return record


def _weighed_record(kept: Weighed) -> dict[str, Any]:
    return {
        "people": _weighs_record(kept.people),
        "met": _weighs_record(kept.met),
        "fields": _weighs_record(kept.fields),
        "closed": _weighs_record(kept.closed),
        "overflowed": kept.overflowed,
    }


def _weighs_record(pairs: Weighs) -> list[list[Any]]:
    return [[one, sorted(whom)] for one, whom in pairs]


def _text(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError
    return value


def _time(value: object) -> datetime:
    parsed = datetime.fromisoformat(_text(value))
    if not _aware(parsed):
        raise ValueError
    return parsed


def _texts(value: object) -> list[str]:
    if not isinstance(value, list):
        raise ValueError
    return [_text(one) for one in value]


def part_from_record(data: Any) -> NewPart:
    """A new part from its record (``part_record``). Raises ``ValueError`` for anything else; its words never quote
    the record."""
    try:
        if not isinstance(data, dict) or data["kind"] not in _KINDS or data["leaf"] not in _LEAVES:
            raise ValueError
        length = data["length"]
        if type(length) is not int or length < 0:
            raise ValueError
        return NewPart(
            cast(PartKind, data["kind"]),
            _text(data["place"]),
            _text(data["holder"]),
            cast(Leaf, data["leaf"]),
            None if data["shown"] is None else _text(data["shown"]),
            length,
            _text(data["rule"]),
        )
    except (KeyError, TypeError, ValueError):
        raise ValueError("not a new part's record") from None


def _weighs_from(value: object) -> Weighs:
    if not isinstance(value, list):
        raise ValueError
    pairs = []
    for pair in value:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError
        pairs.append((_text(pair[0]), frozenset(_texts(pair[1]))))
    return tuple(pairs)


def _weighed_from(value: object) -> Weighed | WeighedApart | None:
    if value is None:
        return None
    if isinstance(value, dict) and set(value) == {"sha256", "overflowed"}:  # kept apart: never read here
        return WeighedApart(_text(value["sha256"]), value["overflowed"])
    if not isinstance(value, dict) or set(value) != {"people", "met", "fields", "closed", "overflowed"}:
        raise ValueError
    overflowed = value["overflowed"]
    if type(overflowed) is not bool:
        raise ValueError
    lists = (_weighs_from(value[name]) for name in ("people", "met", "fields", "closed"))
    return Weighed(*lists, overflowed=overflowed)


def from_record(data: Any) -> ApprovedPart:
    """An approval from its record (``to_record``). Raises ``ValueError`` for anything else: another version's record,
    a field missing or of another kind, or an approval that could never have been made (one lasting past its 90 days,
    a value approved by its kind, any text kept with a value). A record written before approvals of any text (§4a),
    which does not say it, is read as one of what it holds alone; one written before approvals kept who stood behind
    their requesters, as one that kept none (``weighed`` None); one whose store keeps them apart, as their digest
    alone (``WeighedApart``), never reading them; its words never quote the record."""
    try:
        if not isinstance(data, dict) or type(data.get("v")) is not int or data["v"] != RECORD:
            raise ValueError
        new = part_from_record(data["part"])
        name, origin = data["destination"]
        kind, owner = data["scope"]
        if kind not in _SCOPES or data["issuer"] not in _ISSUERS or data["state"] not in _STATES:
            raise ValueError
        by_value, any_text = data["by_value"], data.get("any_text", False)
        if type(by_value) is not bool or type(any_text) is not bool:
            raise ValueError
        weighed = _weighed_from(data.get("weighed"))
        return ApprovedPart(
            _text(data["id"]),
            new,
            by_value,
            Destination(_text(name), _text(origin)),
            _text(data["profile"]),
            PartsScope(cast(ScopeKind, kind), _text(owner)),
            cast(Issuer, data["issuer"]),
            _text(data["approver"]),
            _time(data["granted"]),
            _time(data["ends"]),
            _text(data["revision"]),
            None if data["body_revision"] is None else _text(data["body_revision"]),
            tuple(_texts(data["requesters"])),
            frozenset(_texts(data["refused_by"])),
            cast(PartState, data["state"]),
            any_text,
            weighed,
        )
    except (KeyError, TypeError, ValueError):
        raise ValueError("not an approved part's record") from None
