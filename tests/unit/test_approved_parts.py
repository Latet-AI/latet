"""The approved new part (``notes/unknown-values-design.md`` §4): what a card's approval makes, exact, for one scope,
destination and request profile, for 90 days at most, suspended when a release changes its place (R-100), bounded when
it is made; the in-memory index that admits a request's parts by it, and vets them at the send; and a computer's store
of them, sealed in the vault's database, every write moving its counter."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from latet.gateway import approved_parts, body_selectors, request_profiles
from latet.gateway.approved_parts import (
    APPROVAL_DAYS,
    COMPANY_APPROVALS_MOST,
    IDENTITY_APPROVALS_MOST,
    NO_PARTS,
    REQUESTERS_KEPT,
    ApprovalsFull,
    ApprovedPart,
    ApprovedParts,
    Destination,
    Issuer,
    PartsAdmission,
    PartsScope,
    approval_id,
    approve_parts,
    approved_rule,
    carried,
    destination_origin,
    from_record,
    matches,
    to_record,
)
from latet.gateway.new_parts import NewPart, id_shape
from latet.state.local import LocalParts
from latet.storage.db import Store

from ..conftest import ROOT_KEY

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
OPENAI = Destination("openai", "https://api.openai.com:443")
PROFILE = "openai.responses.1"
ME = PartsScope("identity", "")  # a computer's: you
COMPANY = PartsScope("company", "")
EFFORT = NewPart("value", "/reasoning/effort", "", "string", "ultra", 5, "responses.reasoning.effort")
# A new member's string that no card can show (not word-like): approved by its kind, place, holder and leaf alone.
UNSHOWN = NewPart("member", "/x_tenant_marker", "", "string", None, 40, "member")
_UUID = "0193b5f2-7c1d-7e2a-9f3b-4c5d6e7f8a9b"
OTHER_KEY = b"\x08" * 32


def _approve(
    parts,
    *,
    scope=ME,
    destination=OPENAI,
    profile=PROFILE,
    issuer: Issuer = "owner",
    requesters=("",),
    now=NOW,
    existing=(),
    weighed=None,
):
    return approve_parts(
        parts,
        scope=scope,
        destination=destination,
        profile=profile,
        issuer=issuer,
        approver="",
        requesters=requesters,
        now=now,
        existing=existing,
        weighed=weighed,
    )


def _admits(
    rows,
    parts,
    *,
    requester="",
    destination=OPENAI,
    profile=PROFILE,
    now=NOW,
    own_counts: bool = True,
    company_counts: bool = False,
) -> PartsAdmission:
    where = {"requester": requester, "destination": destination, "profile": profile, "now": now}
    return ApprovedParts(rows, version=1).admits(parts, own_counts=own_counts, company_counts=company_counts, **where)


def _value(shown: str, place: str = "/reasoning/effort") -> NewPart:
    return NewPart("value", place, "", "string", shown, len(shown), "responses.reasoning.effort")


# --- what an approval admits -------------------------------------------------------------------------------------


def test_a_value_is_approved_by_its_value():
    [approval] = _approve([EFFORT])
    assert approval.by_value and approval.state == "active"
    assert _admits([approval], [EFFORT]) == PartsAdmission((approval.id,), (), (), ((EFFORT, approval.id),))
    assert _admits([approval], [_value("max2")]) == PartsAdmission((), (), (_value("max2"),))
    assert matches(approval, EFFORT) and not matches(approval, _value("max2"))


def test_an_approval_by_kind_admits_only_values_that_are_not_shown():
    """A new member's leaf the card could show no value of is approved by its kind alone, and admits any value at
    that place that no card could show either (each read by every detector on each request); a word-like value there
    is a part of its own, which gets its own card (§4)."""
    [approval] = _approve([UNSHOWN])
    assert not approval.by_value
    another_unshown = dataclasses.replace(UNSHOWN, length=12)
    shown = dataclasses.replace(UNSHOWN, shown="acme-north", length=10)
    assert _admits([approval], [another_unshown]).missing == ()
    assert _admits([approval], [shown]).missing == (shown,)
    # A member whose value the card showed is approved by that value, and admits nothing else at its place.
    [by_value] = _approve([shown])
    assert by_value.by_value
    assert _admits([by_value], [shown]).missing == ()
    assert _admits([by_value], [another_unshown]).missing == (another_unshown,)
    assert _admits([by_value], [dataclasses.replace(shown, shown="acme-south")]).missing != ()


@pytest.mark.parametrize(
    "part",
    [
        NewPart("value", "/reasoning/effort", "", "string", None, 12, "responses.reasoning.effort"),
        NewPart("id", "/input/*/id", "function_call:", "string", None, 39, "responses.id"),
        NewPart("cache-key", "/prompt_cache_key", "", "string", None, 36, "responses.prompt_cache_key"),
        NewPart("model", "/model", "", "string", None, 14, "model.openai"),
    ],
)
def test_only_a_member_is_approved_by_its_kind(part):
    """Ruling R13: a value, an id, a cache key or a model is approved by what its card showed, never by its kind; such
    a part with nothing shown is never approved, nor is a row of one ever built."""
    with pytest.raises(ValueError, match="by its value"):
        _approve([part])
    [member] = _approve([UNSHOWN])
    with pytest.raises(ValueError, match="by its value alone"):
        dataclasses.replace(member, part=part)
    with pytest.raises(ValueError, match="where its card showed"):
        dataclasses.replace(member, part=EFFORT)  # shown, yet by its kind
    [approval] = _approve([EFFORT])
    with pytest.raises(ValueError, match="where its card showed"):
        dataclasses.replace(approval, by_value=False)
    with pytest.raises(ValueError, match="where its card showed"):
        dataclasses.replace(member, by_value=True)  # by its value, yet nothing shown
    # And matching reads an approval by kind for a member alone, whatever a row was made to hold.
    forged = dataclasses.replace(member)
    object.__setattr__(forged, "part", part)
    assert not matches(forged, part)


def test_an_id_shape_admits_every_id_of_that_shape():
    """An id is approved by its shape (§1, review m-2): every id of that shape is the same part, one of another shape
    is not."""
    first, second = "at_" + _UUID, "at_" + _UUID.replace("0193", "7a2c")
    shape = id_shape(first)
    assert shape == "at_<uuid>" and id_shape(second) == shape

    def part(value: str) -> NewPart:
        found = id_shape(value)
        return NewPart("id", "/input/*/call_id", "function_call:", "string", found, len(value), "responses.id")

    [approval] = _approve([part(first)])
    assert _admits([approval], [part(second)]).missing == ()
    other = part("at_" + "0123456789abcdef" * 2)
    assert other.shown == "at_<hex:32>"
    assert _admits([approval], [other]).missing == (other,)
    assert _admits([approval], [part("bt_" + _UUID)]).missing != ()


def test_another_place_holder_profile_or_destination_is_missing():
    [approval] = _approve([EFFORT])
    assert _admits([approval], [EFFORT]).missing == ()
    for other in (
        dataclasses.replace(EFFORT, place="/text/verbosity"),
        dataclasses.replace(EFFORT, holder="message:assistant"),
        dataclasses.replace(EFFORT, kind="member", rule="member"),
        dataclasses.replace(EFFORT, leaf="number"),
    ):
        assert _admits([approval], [other]).missing == (other,)
    assert _admits([approval], [EFFORT], profile="chatgpt.codex.responses.1").missing == (EFFORT,)
    chatgpt = Destination("chatgpt", "https://chatgpt.com:443")  # two destinations (review m-13)
    assert _admits([approval], [EFFORT], destination=chatgpt).missing == (EFFORT,)
    # The rule a part is outside of and its length are not what makes it the same part (``NewPart.key``).
    assert _admits([approval], [dataclasses.replace(EFFORT, rule="anthropic.effort")]).missing == ()


def test_the_same_name_at_another_origin_is_missing():
    """A destination is its name and its origin together (builder check 2): the same name at another address is not
    the one approved."""
    [approval] = _approve([EFFORT])
    proxy = Destination("openai", "https://proxy.example:443")
    assert _admits([approval], [EFFORT], destination=proxy).missing == (EFFORT,)
    assert _admits([approval], [EFFORT], destination=Destination("openai", "http://api.openai.com:80")).missing


def test_a_destination_s_origin_is_its_scheme_host_and_port():
    assert destination_origin("https://API.OpenAI.com/v1") == "https://api.openai.com:443"
    assert destination_origin("http://localhost:8080/x?y=1#z") == "http://localhost:8080"
    assert destination_origin("https://user:secret@h.example/") == "https://h.example:443"
    assert destination_origin("HTTP://h.example") == "http://h.example:80"
    assert destination_origin("http://[::1]/") == "http://[::1]:80"
    assert destination_origin("https://h.example:8443") == "https://h.example:8443"
    for refused in ("api.openai.com", "https://", "/v1", "", "https://h.example:99999", "https://h.example:x"):
        with pytest.raises(ValueError, match="a destination's address") as caught:
            destination_origin(refused)
        assert "h.example" not in str(caught.value) and "openai" not in str(caught.value)
    with pytest.raises(ValueError, match="as destination_origin writes it"):
        Destination("openai", "https://api.openai.com")  # written as destination_origin writes it, the port included
    with pytest.raises(ValueError, match="name"):
        Destination("", "https://api.openai.com:443")


# --- how long, and R-100 -----------------------------------------------------------------------------------------


def test_an_approval_ends_after_90_days():
    [approval] = _approve([EFFORT])
    assert approval.granted == NOW and approval.ends == NOW + timedelta(days=APPROVAL_DAYS) and APPROVAL_DAYS == 90
    assert _admits([approval], [EFFORT], now=NOW + timedelta(days=89)).missing == ()
    assert _admits([approval], [EFFORT], now=NOW + timedelta(days=90)).missing == (EFFORT,)
    with pytest.raises(ValueError, match="90 days at most"):
        dataclasses.replace(approval, ends=NOW + timedelta(days=90, seconds=1))
    with pytest.raises(ValueError, match="90 days at most"):
        dataclasses.replace(approval, ends=NOW - timedelta(seconds=1))
    with pytest.raises(ValueError, match="record"):
        from_record({**to_record(approval), "ends": (NOW + timedelta(days=91)).isoformat()})
    with pytest.raises(ValueError, match="90 days at most"):  # a time with no zone is never compared with one
        dataclasses.replace(approval, granted=NOW.replace(tzinfo=None))


def test_a_revised_place_is_suspended(monkeypatch):
    """R-100: an approval carries over a later body revision only when the revision left its place alone, as an
    exception's selectors do; a revision this version does not have keeps nothing."""
    [effort] = _approve([EFFORT])
    [verbosity] = _approve([_value("loud", "/text/verbosity")])
    assert effort.body_revision == body_selectors.revision("responses")
    assert effort.revision == request_profiles.REVISION
    assert carried(effort) and carried(verbosity)
    revised = (
        *body_selectors.HISTORY["responses"],
        body_selectors.BodyRevision("responses.body.3", ("/reasoning/effort",)),
    )
    monkeypatch.setattr(body_selectors, "HISTORY", {**body_selectors.HISTORY, "responses": revised})
    assert not carried(effort)
    assert carried(verbosity)
    assert _admits([effort], [EFFORT]).missing == (EFFORT,)
    assert not carried(dataclasses.replace(verbosity, body_revision="responses.body.9"))
    assert not carried(dataclasses.replace(verbosity, body_revision=None))


def test_a_frame_s_place_is_its_body_s_for_r_100(monkeypatch):
    """A frame's place has its leading ``response`` folded (``canonical_place``), so the revision that changed a
    body's member suspends the same member's approval met in a frame."""
    phase = NewPart("value", "/input/*/phase", "message:assistant", "string", "draft", 5, "responses.phase")
    [approval] = _approve([phase])
    assert carried(approval)
    revised = (*body_selectors.HISTORY["responses"], body_selectors.BodyRevision("responses.body.3", ("/input",)))
    monkeypatch.setattr(body_selectors, "HISTORY", {**body_selectors.HISTORY, "responses": revised})
    assert not carried(approval)


def test_a_cache_key_s_place_carries_over_though_its_name_says_key():
    """An exception's selector never names a credential's word; an approved cache key's place does
    (``prompt_cache_key``), and is read by R-100 all the same: it admits its shape alone, never the member."""
    part = NewPart("cache-key", "/prompt_cache_key", "", "string", "<uuid>", 36, "responses.prompt_cache_key")
    [approval] = _approve([part])
    assert carried(approval)
    assert _admits([approval], [part]).missing == ()


def test_a_path_model_carries_over_by_the_request_profiles_revision():
    gemini = NewPart("model", "path", "", "string", "gemini-4-ultra", 14, "path.google")
    destination = Destination("gemini", "https://generativelanguage.googleapis.com:443")
    profile = "gemini.v1beta.generateContent.1"
    [approval] = _approve([gemini], destination=destination, profile=profile)
    assert approval.body_revision is None and approval.revision == request_profiles.REVISION
    assert carried(approval)
    assert _admits([approval], [gemini], destination=destination, profile=profile).missing == ()
    assert not carried(dataclasses.replace(approval, revision="http-envelope-0"))


def test_a_body_part_of_a_profile_with_no_body_carries_nothing():
    """As an exception's body component does: no body revision to stamp, nothing carried."""
    [approval] = _approve([EFFORT], profile="openai.models.1")
    assert approval.body_revision is None and not carried(approval)
    assert _admits([approval], [EFFORT], profile="openai.models.1").missing == (EFFORT,)


def test_a_body_part_needs_the_request_profiles_revision_too(monkeypatch):
    """As an exception does (``request_policy.carried``, R-100), an approval of a body's part carries over only under
    the request profiles this version has, or a revision whose exceptions carry over to it: the profile it names is
    read by them."""
    [approval] = _approve([EFFORT])
    assert carried(approval)
    older = dataclasses.replace(approval, revision="http-envelope-0")
    assert not carried(older)
    assert _admits([older], [EFFORT]).missing == (EFFORT,)
    monkeypatch.setattr(request_profiles, "CARRIES_FROM", frozenset({"http-envelope-0"}))
    assert carried(older)


# --- whose approvals count ---------------------------------------------------------------------------------------


def test_own_approvals_grant_nothing_when_own_counts_is_false():
    """While a person's cards go to the security team, an approval that person issued grants nothing (§4, licence
    states), as ``request_policy.counted`` does for exceptions."""
    alice = PartsScope("identity", "u_alice")
    [approval] = _approve([EFFORT], scope=alice, issuer="person", requesters=("u_alice",))
    index = ApprovedParts([approval], version=3)
    assert index.admits([EFFORT], requester="u_alice", destination=OPENAI, profile=PROFILE, now=NOW).missing == ()
    assert index.admits(
        [EFFORT], requester="u_alice", destination=OPENAI, profile=PROFILE, now=NOW, own_counts=False
    ).missing == (EFFORT,)
    assert index.vetted([approval.id], requester="u_alice", now=NOW)
    assert not index.vetted([approval.id], requester="u_alice", now=NOW, own_counts=False)
    # Another person's approval is never anyone else's.
    assert index.admits([EFFORT], requester="u_bob", destination=OPENAI, profile=PROFILE, now=NOW).missing == (EFFORT,)
    assert not index.vetted([approval.id], requester="u_bob", now=NOW)
    # A key's approval is that key's alone.
    [keyed] = _approve([EFFORT], scope=PartsScope("key", "k_build"), issuer="administration", requesters=("k_build",))
    assert _admits([keyed], [EFFORT], requester="k_build").missing == ()
    assert _admits([keyed], [EFFORT], requester="u_alice").missing == (EFFORT,)


def test_who_issued_an_approval_decides_when_it_counts():
    """Ruling R24: what grants nothing while a person's cards go to the security team is what that person issued, as
    ``request_policy.counted`` reads an exception's issuer. A card on a person's own destination, under central
    approvals, is decided by the security team for that person alone (§4, "Which destination"): it counts then,
    while the company's approvals apply, and stops with them (a trial's end). The administration's approval of a
    key counts in every state."""
    alice = PartsScope("identity", "u_alice")
    [own] = _approve([EFFORT], scope=alice, issuer="person", requesters=("u_alice",))
    [by_security] = _approve([EFFORT], scope=alice, issuer="security", requesters=("u_alice",))
    for own_counts, company_counts, expected in (
        (False, True, ()),
        (False, False, (EFFORT,)),
        (True, False, (EFFORT,)),
    ):
        counts = {"own_counts": own_counts, "company_counts": company_counts}
        found = _admits(
            [by_security], [EFFORT], requester="u_alice", own_counts=own_counts, company_counts=company_counts
        )
        vetted = ApprovedParts([by_security], version=1).vetted(
            [by_security.id], requester="u_alice", now=NOW, **counts
        )
        assert found.missing == expected and vetted == (not expected)
    assert _admits([by_security], [EFFORT], requester="u_bob", company_counts=True).missing == (EFFORT,)
    # Named as the person's own, never as the company's: it is no approval for anyone else.
    assert _admits([by_security], [EFFORT], requester="u_alice", own_counts=False, company_counts=True) == (
        PartsAdmission((by_security.id,), (), (), ((EFFORT, by_security.id),))
    )
    # What the person issued counts with own_counts alone, whatever the company's approvals do.
    assert _admits([own], [EFFORT], requester="u_alice", own_counts=False, company_counts=True).missing == (EFFORT,)
    # A key's: the administration's in every state, its controllers' and the security team's while the company's
    # approvals apply.
    build = PartsScope("key", "k_build")
    [administration] = _approve([EFFORT], scope=build, issuer="administration", requesters=("k_build",))
    [controllers] = _approve([EFFORT], scope=build, issuer="controllers", requesters=("k_build",))
    assert _admits([administration], [EFFORT], requester="k_build", own_counts=False).missing == ()
    assert _admits([controllers], [EFFORT], requester="k_build", own_counts=False).missing == (EFFORT,)
    assert _admits([controllers], [EFFORT], requester="k_build", own_counts=False, company_counts=True).missing == ()


@pytest.mark.parametrize(
    ("scope", "issuer"),
    [
        (COMPANY, "owner"),
        (COMPANY, "person"),
        (COMPANY, "administration"),
        (COMPANY, "controllers"),
        (PartsScope("key", "k_build"), "owner"),
        (PartsScope("key", "k_build"), "person"),
        (PartsScope("identity", "u_alice"), "administration"),
        (PartsScope("identity", "u_alice"), "controllers"),
    ],
)
def test_an_approval_s_scope_and_issuer_go_together(scope, issuer):
    """Ruling R24: a company's approval is the security team's; a key's the administration's, its controllers' or the
    security team's; a person's their own (``person``, ``owner`` on a computer) or the security team's. Any other pair
    is never built, nor read back."""
    with pytest.raises(ValueError, match="issued"):
        _approve([EFFORT], scope=scope, issuer=issuer)
    [made] = _approve([EFFORT])
    with pytest.raises(ValueError, match="issued"):
        dataclasses.replace(made, scope=scope, issuer=issuer)
    record = to_record(made)
    with pytest.raises(ValueError, match="record"):
        from_record({**record, "scope": [scope.kind, scope.owner], "issuer": issuer})


def test_company_approvals_need_company_counts_and_skip_who_refused_them():
    [approval] = _approve([EFFORT], scope=COMPANY, issuer="security", requesters=("u_emily", "u_bob", "u_carol"))
    assert _admits([approval], [EFFORT], requester="u_emily").missing == (EFFORT,)
    admitted = _admits([approval], [EFFORT], requester="u_emily", company_counts=True)
    assert admitted == PartsAdmission((), (approval.id,), (), ((EFFORT, approval.id),))
    refused = dataclasses.replace(approval, refused_by=frozenset({"u_emily"}))
    assert _admits([refused], [EFFORT], requester="u_emily", company_counts=True).missing == (EFFORT,)
    assert _admits([refused], [EFFORT], requester="u_mark", company_counts=True).missing == ()
    index = ApprovedParts([refused], version=1)
    assert not index.vetted([approval.id], requester="u_emily", now=NOW, company_counts=True)
    assert index.vetted([approval.id], requester="u_mark", now=NOW, company_counts=True)
    assert not index.vetted([approval.id], requester="u_mark", now=NOW)
    # A company approval counts for a person whose own grant nothing, and is named as the company's.
    assert _admits([approval], [EFFORT], requester="u_emily", own_counts=False, company_counts=True).company == (
        approval.id,
    )


def test_a_person_s_own_approval_is_named_before_the_company_s():
    [own] = _approve([EFFORT], scope=PartsScope("identity", "u_emily"), issuer="person", requesters=("u_emily",))
    [company] = _approve([EFFORT], scope=COMPANY, issuer="security")
    both = _admits([own, company], [EFFORT], requester="u_emily", company_counts=True)
    assert both == PartsAdmission((own.id,), (), (), ((EFFORT, own.id),))
    assert _admits([own, company], [EFFORT], requester="u_bob", company_counts=True) == PartsAdmission(
        (), (company.id,), (), ((EFFORT, company.id),)
    )


def test_each_part_needs_its_own_approval():
    """Every part of a request is looked up, and the admission names each approval it used once, the parts with
    none as missing (the same value at two places is two parts: Review Focus 2), and each part admitted, as often as it
    was looked up, with the approval that admitted it."""
    other_place = _value("ultra", "/messages/*/output_config/effort")
    [approval] = _approve([EFFORT])
    admission = _admits([approval], [EFFORT, other_place, EFFORT])
    assert admission == PartsAdmission((approval.id,), (), (other_place,), ((EFFORT, approval.id),) * 2)
    assert _admits([approval], []) == NO_PARTS == PartsAdmission((), (), ())


# --- bounds ------------------------------------------------------------------------------------------------------


def _many(count: int, *, scope=ME, issuer: Issuer = "owner", now=NOW) -> list[ApprovedPart]:
    rows: list[ApprovedPart] = []
    for index in range(count):
        rows += _approve([_value(f"v{index}")], scope=scope, issuer=issuer, existing=rows, now=now)
    return rows


def test_limits_are_checked_when_approving():
    assert (IDENTITY_APPROVALS_MOST, COMPANY_APPROVALS_MOST) == (128, 512)
    held = _many(128)
    with pytest.raises(ApprovalsFull) as caught:
        _approve([EFFORT], existing=held)
    assert caught.value.most == 128 and "ultra" not in str(caught.value)
    with pytest.raises(ApprovalsFull):  # all of a card's parts, or none
        _approve([EFFORT, _value("x")], existing=held[:127])
    assert len(_approve([EFFORT], existing=held[:127])) == 1
    # Another person's approvals, and those revoked, declared or ended, leave room.
    other = PartsScope("identity", "u_other")
    assert _approve([EFFORT], scope=other, issuer="person", existing=held)
    revoked = [dataclasses.replace(held[0], state="revoked"), *held[1:]]
    assert _approve([EFFORT], existing=revoked)
    assert _approve([EFFORT], existing=held, now=NOW + timedelta(days=APPROVAL_DAYS))
    # Suspended ones still hold their room, until revoked or ended.
    suspended = [dataclasses.replace(held[0], state="suspended"), *held[1:]]
    with pytest.raises(ApprovalsFull):
        _approve([EFFORT], existing=suspended)
    company = _many(512, scope=COMPANY, issuer="security")
    with pytest.raises(ApprovalsFull) as caught:
        _approve([EFFORT], scope=COMPANY, issuer="security", existing=company)
    assert caught.value.most == 512
    # Building an index, as routes are built, never checks a bound: what is kept is read whole.
    assert len(ApprovedParts([*held, *_approve([EFFORT], existing=())], version=1)) == 129


def test_a_card_s_requesters_are_kept_to_their_bound():
    many = tuple(f"u_{index}" for index in range(70))
    [approval] = _approve([EFFORT], requesters=("u_0", *many))
    assert approval.requesters == many[:REQUESTERS_KEPT] and REQUESTERS_KEPT == 64
    with pytest.raises(ValueError, match="requesters"):
        dataclasses.replace(approval, requesters=many[:65])


def test_an_approval_s_id_and_rule():
    made = {approval_id() for _ in range(200)}
    assert len(made) == 200 and all(re.fullmatch(r"a[0-9a-f]{10}", one) for one in made)
    [first, second] = _approve([EFFORT, _value("max2")])
    assert first.id != second.id
    assert approved_rule("a0123456789", company=False) == "approved part a0123456789"
    assert approved_rule("a0123456789", company=True) == "company approved part a0123456789"
    with pytest.raises(ValueError, match="id"):
        dataclasses.replace(first, id="x0123456789")


def test_vetted_after_revoke_suspension_or_end(monkeypatch):
    [approval] = _approve([EFFORT])

    def vetted(row, now=NOW) -> bool:
        return ApprovedParts([row], version=1).vetted([row.id], requester="", now=now)

    assert vetted(approval)
    assert ApprovedParts([approval], version=1).vetted([], requester="", now=NOW)
    assert not ApprovedParts([], version=1).vetted([approval.id], requester="", now=NOW)
    assert not vetted(dataclasses.replace(approval, state="revoked"))
    assert not vetted(dataclasses.replace(approval, state="suspended"))
    assert not vetted(dataclasses.replace(approval, state="declared"))
    assert not vetted(approval, now=approval.ends)
    assert vetted(approval, now=approval.ends - timedelta(seconds=1))
    revised = (
        *body_selectors.HISTORY["responses"],
        body_selectors.BodyRevision("responses.body.3", ("/reasoning",)),
    )
    monkeypatch.setattr(body_selectors, "HISTORY", {**body_selectors.HISTORY, "responses": revised})
    assert not vetted(approval)


def test_an_index_holds_each_approval_once():
    [approval] = _approve([EFFORT])
    with pytest.raises(ValueError, match="one id"):
        ApprovedParts([approval, approval], version=1)
    index = ApprovedParts([approval], version=7)
    assert index.version == 7 and index.get(approval.id) == approval and index.get("a0000000000") is None
    assert index.rows == (approval,)


def test_no_value_or_place_is_in_what_formats_an_approval():
    """R-79: an approval holds a request's value, a member's name and the place it was met at; its repr, and so its
    str, names only Latet's own words (its id, kind, state, scope, issuer and end), so a log line, an exception's
    message or a traceback that formats one carries none of them."""
    member = NewPart("member", "/x_tenant_marker/codename", "message:user", "string", "orion-blue", 10, "member")
    rows = _approve([EFFORT, member])
    admission = _admits(rows, [EFFORT, member, _value("max2")])
    for text in (*map(repr, rows), *map(str, rows), repr(ApprovedParts(rows, version=1)), repr(admission)):
        for client_text in ("ultra", "max2", "orion-blue", "x_tenant_marker", "codename", "/reasoning", "message:user"):
            assert client_text not in text
    assert rows[0].id in repr(rows[0]) and "value" in repr(rows[0]) and "active" in repr(rows[0])
    assert "identity" in repr(rows[0]) and "owner" in repr(rows[0]) and rows[0].ends.isoformat() in repr(rows[0])


def test_a_record_reads_back_as_the_approval_it_was():
    rows = [
        *_approve([EFFORT, UNSHOWN]),
        *_approve([EFFORT], scope=COMPANY, issuer="security", requesters=("u_a", "u_b")),
    ]
    rows[2] = dataclasses.replace(rows[2], refused_by=frozenset({"u_a"}), state="suspended")
    for row in rows:
        assert from_record(json.loads(json.dumps(to_record(row)))) == row
    for broken in (
        {**to_record(rows[0]), "v": 2},
        {**to_record(rows[0]), "state": "approved"},
        {**to_record(rows[0]), "by_value": "yes"},
        {**to_record(rows[0]), "part": {**to_record(rows[0])["part"], "kind": "header"}},
        {**to_record(rows[0]), "granted": "2026-11-29T12:00:00"},
        [],
    ):
        with pytest.raises(ValueError, match="record"):
            from_record(broken)


def test_an_approval_keeps_what_the_requesters_rule_weighed_sealed_with_it(monkeypatch):
    """A company approval keeps what the requesters' rule weighed of its part (``Weighed``): whom each requester stood
    for then, and the record's requesters, field rows and closed records, each with its people. Its record holds them
    and reads them back; a record written before approvals kept them (none in it, or an earlier shape this version does
    not read) reads back as one that kept none (None), and one that holds them in any other shape is not read. Past its
    bounds an approval keeps only that it overflowed, never a list cut short."""
    weighed = approved_parts.weighed_kept(
        {"u_emily": {"u_emily"}, "k_billing": {"u_bob"}, "u_gone": set()},
        {"u_emily": set(), "k_billing": {"u_mark", "u_bob"}},
        {"k_nightly": {"u_mark"}},
        {"u_rita": set()},
    )
    assert not weighed.overflowed and ("k_billing", frozenset({"u_bob"})) in weighed.people
    [approval] = approve_parts(
        [EFFORT], scope=COMPANY, destination=OPENAI, profile=PROFILE, issuer="security", approver="u_daniel",
        requesters=("u_emily", "k_billing"), now=NOW, existing=(), weighed=weighed,
    )  # fmt: skip
    assert approval.weighed == weighed
    record = json.loads(json.dumps(to_record(approval)))
    assert record["weighed"]["met"] == [["u_emily", []], ["k_billing", ["u_bob", "u_mark"]]]
    assert from_record(record) == approval
    assert "u_mark" not in repr(weighed) and "k_billing" not in repr(approval)
    [kept_none] = _approve([EFFORT], scope=COMPANY, issuer="security", requesters=("u_a",))
    assert kept_none.weighed is None and "weighed" not in to_record(kept_none)
    bare = {key: value for key, value in record.items() if key != "weighed"}
    assert from_record(bare).weighed is None
    earlier = bare | {"stood_behind": [["k_billing", ["u_bob"], ["u_mark"]]], "behind": [["k_billing", ["u_bob"]]]}
    assert from_record(earlier).weighed is None
    for broken in (
        [], {**record["weighed"], "overflowed": "no"}, {**record["weighed"], "met": [["u_emily"]]},
        {**record["weighed"], "people": [["u_emily", ["u_emily"]], ["u_emily", []]]},
        {**record["weighed"], "fields": {"k_nightly": []}}, {**record["weighed"], "extra": []},
        {**record["weighed"], "overflowed": True},
    ):  # fmt: skip
        with pytest.raises(ValueError, match="record"):
            from_record({**record, "weighed": broken})
    with pytest.raises(ValueError, match="weighed"):
        dataclasses.replace(approval, weighed=record["weighed"])
    monkeypatch.setattr(approved_parts, "WEIGHED_MOST", 5)
    two, three = dict.fromkeys("ab", frozenset()), dict.fromkeys("abc", frozenset())
    assert approved_parts.weighed_kept(two, two, {}, {}).overflowed is False  # 4 identities
    assert approved_parts.weighed_kept(three, three, {}, {}) == approved_parts.Weighed(overflowed=True)  # 6
    monkeypatch.setattr(approved_parts, "WEIGHED_PEOPLE_MOST", 2)
    assert approved_parts.weighed_kept({"k": {"x", "y", "z"}}, {}, {}, {}).overflowed is True


def test_what_an_approval_weighed_kept_apart_is_named_by_its_digest_alone():
    """A store that keeps the inputs apart (the company's on a server) writes the record naming them by the SHA-256 of
    their text and whether they overflowed (``WeighedApart``), which reads back as that alone, never as inputs; a later
    write of such a row keeps nothing apart again. The inputs are taken back only from their very text: another text,
    or one that overflowed otherwise than the record says, raises. A computer's store gives the inputs a row holds,
    whole, and nothing for a row that names them kept apart (``weighed_held``: ``NotWeighed``)."""
    weighed = approved_parts.weighed_kept({"u_emily": {"u_emily"}}, {"k_billing": {"u_bob"}}, {}, {})
    [approval] = _approve([EFFORT], scope=COMPANY, issuer="security", requesters=("u_emily",), weighed=weighed)
    apart, text = approved_parts.kept_apart(approval)
    assert text is not None and text == approved_parts.weighed_text(weighed)
    assert type(apart.weighed) is approved_parts.WeighedApart and not apart.weighed.overflowed
    assert apart.weighed.digest == _sha(text)
    record = json.loads(json.dumps(to_record(apart)))
    assert record["weighed"] == {"sha256": apart.weighed.digest, "overflowed": False}
    assert "u_bob" not in json.dumps(record) and apart.weighed.digest not in repr(apart.weighed)
    assert from_record(record) == apart and approved_parts.renewable(apart)
    assert approved_parts.kept_apart(apart) == (apart, None)  # a later write keeps nothing apart again
    assert approved_parts.weighed_opened(text, apart.weighed) == weighed
    padded = approved_parts.weighed_padded(text)  # as the company's store seals it: one size, 256 KiB
    assert len(padded) == approved_parts.WEIGHED_SIZE == 262_144 and padded.startswith(text.encode())
    assert approved_parts.weighed_opened(padded.decode(), apart.weighed) == weighed
    assert len(approved_parts.weighed_padded("x" * 20_000)) == approved_parts.WEIGHED_SIZE
    assert len(approved_parts.weighed_padded("x" * 300_000)) == 2 * approved_parts.WEIGHED_SIZE
    sealed_before = text + " " * (16_384 - len(text.encode()))  # as this release's first build sealed it: 16 KiB
    assert approved_parts.weighed_opened(sealed_before, apart.weighed) == weighed
    other = approved_parts.weighed_text(approved_parts.weighed_kept({"u_emily": {"u_mark"}}, {}, {}, {}))
    overflowed = approved_parts.weighed_text(approved_parts.Weighed(overflowed=True))
    for wrong, named in (
        (other, apart.weighed),
        (text + " ", apart.weighed),
        (sealed_before[:-1], apart.weighed),  # padded otherwise than exactly to a size it is sealed at
        (sealed_before + " ", apart.weighed),
        (padded.decode()[:-1], apart.weighed),
        (padded.decode() + " ", apart.weighed),
        (text + " " * (32_768 - len(text.encode())), apart.weighed),
        (text + " " * (2 * 262_144 - len(text.encode())), apart.weighed),  # two of the size: never for this text
        (padded.decode()[:-1] + "\t", apart.weighed),
        (overflowed, approved_parts.WeighedApart(_sha(overflowed))),
        ("[]", approved_parts.WeighedApart(_sha("[]"))),
        (json.dumps(record["weighed"]), approved_parts.WeighedApart(_sha(json.dumps(record["weighed"])))),
    ):
        with pytest.raises(ValueError, match="cannot be read"):
            approved_parts.weighed_opened(wrong, named)
    for broken in ({"sha256": "abc", "overflowed": False}, {"sha256": apart.weighed.digest, "overflowed": "no"}):
        with pytest.raises(ValueError, match="record"):
            from_record({**record, "weighed": broken})
    assert approved_parts.weighed_held(approval) == weighed
    for nothing in (apart, dataclasses.replace(approval, weighed=None),
                    dataclasses.replace(approval, weighed=approved_parts.Weighed(overflowed=True))):  # fmt: skip
        with pytest.raises(approved_parts.NotWeighed):
            approved_parts.weighed_held(nothing)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


# --- a computer's store -------------------------------------------------------------------------------------------


def _on_disk(path: Path) -> bytes:
    """A database's file and its journal beside it, as they are on the disk."""
    return b"".join(p.read_bytes() for p in sorted(path.parent.glob(path.name + "*")) if p.is_file())


@pytest.fixture
def store(tmp_path):
    opened = Store(tmp_path / "latet.db", ROOT_KEY)
    yield opened
    opened.close()


async def test_local_rows_are_sealed(tmp_path, store):
    """The rows hold a request's value, a member's name and its place: sealed with the vault's key, none of them is
    in the database's file nor its journal."""
    member = NewPart("member", "/x_tenant_marker/codename", "message:user", "string", "orion-blue", 10, "member")
    parts = LocalParts(store)
    assert await parts.load() == ([], 0)
    rows = _approve([EFFORT, member])
    assert await parts.write_approvals(rows) == 1
    on_disk = _on_disk(tmp_path / "latet.db")
    for client_text in (
        b"ultra",
        b"orion-blue",
        b"x_tenant_marker",
        b"codename",
        b"/reasoning/effort",
        b"message:user",
    ):
        assert client_text not in on_disk
    store._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    assert b"ultra" not in _on_disk(tmp_path / "latet.db") and b"x_tenant_marker" not in _on_disk(tmp_path / "latet.db")
    again = Store(tmp_path / "latet.db", ROOT_KEY)
    try:
        assert await LocalParts(again).load() == (sorted(rows, key=lambda row: row.id), 1)
    finally:
        again.close()
    stranger = Store(tmp_path / "latet.db", OTHER_KEY)
    try:
        assert await LocalParts(stranger).load() == ([], 1)  # another root key's: they grant nothing
    finally:
        stranger.close()


async def test_every_write_moves_the_counter(store):
    later = NOW + timedelta(days=10)
    parts = LocalParts(store, clock=lambda: later)
    [approval] = _approve([EFFORT])
    assert await parts.write_approvals([approval]) == 1
    assert await parts.set_state(approval.id, "suspended") == 2
    assert await parts.refuse_for(approval.id, "u_emily") == 3
    renewed = later + timedelta(days=APPROVAL_DAYS)
    assert await parts.renew(approval.id, renewed) == 4
    [row], counter = await parts.load()
    assert counter == 4 and row.state == "suspended" and row.refused_by == {"u_emily"}
    # A renewal grants it anew by the store's own clock: its 90 days run from then, as a renewed exception's do.
    assert row.ends == renewed and row.granted == later
    # What changes nothing writes nothing; an id not kept is None.
    assert await parts.refuse_for(approval.id, "u_emily") == 4
    assert await parts.set_state("a0000000000", "revoked") is None
    assert (await parts.load())[1] == 4
    assert await parts.set_state(approval.id, "revoked") == 5
    with pytest.raises(ValueError, match="stays revoked"):  # a revoke is final
        await parts.set_state(approval.id, "active")
    with pytest.raises(ValueError, match="kept already"):
        await parts.write_approvals([approval])
    assert (await parts.load())[1] == 5
    assert await parts.write_approvals([]) == 5


async def test_a_renewal_lasts_90_days_at_most_from_the_store_s_clock(store):
    """Ruling R25: a renewal is granted at the store's own time (a computer's clock; a server's database clock), never
    at a time the caller gives, and ends 90 days from it at most: an end further away is refused, nothing written."""
    tomorrow = NOW + timedelta(days=1)
    parts = LocalParts(store, clock=lambda: tomorrow)
    [approval] = _approve([EFFORT])
    await parts.write_approvals([approval])
    for refused in (tomorrow + timedelta(days=APPROVAL_DAYS, seconds=1), tomorrow + timedelta(days=5 * 365)):
        with pytest.raises(ValueError, match="90 days"):
            await parts.renew(approval.id, refused)
    with pytest.raises(ValueError, match="zone"):
        await parts.renew(approval.id, tomorrow.replace(tzinfo=None))
    assert await parts.load() == ([approval], 1)
    assert await parts.renew(approval.id, tomorrow + timedelta(days=APPROVAL_DAYS)) == 2
    [row], _ = await parts.load()
    assert row.granted == tomorrow and row.ends == tomorrow + timedelta(days=APPROVAL_DAYS)
    assert LocalParts(store)._clock().utcoffset() == timedelta(0)  # by default this computer's clock, in UTC


async def _rechecked(record, parts):  # what a renewal never asks: every part passes
    return parts


async def test_the_security_team_renews_an_approval_in_use_alone(store):
    """``NewParts.renew_for_everyone``, the security team's renewal of the company's approvals and of those it made for
    one person alone: one in use is granted anew at the store's clock, for 90 days of elapsed seconds; one that ended,
    was revoked, was declared or is suspended is refused (``NotRenewable``), nothing written, and so is one the index
    holds in use where its write finds it otherwise (revoked or ended since); an id not held is False. A person's own
    renewal and the security team's alike are refused for one revoked or declared, as the store's write finds it."""
    from latet.gateway.declared_parts import Declared
    from latet.gateway.parts_service import NewParts, NotRenewable, NotWeighed

    later = NOW + timedelta(days=10)
    clocks = {"index": later, "store": later}
    backend = LocalParts(store, clock=lambda: clocks["store"])
    parts = NewParts(backend, clock=lambda: clocks["index"], changed=lambda: None, recheck=_rechecked)
    emily = PartsScope("identity", "u_emily")
    security = {"issuer": "security", "requesters": ("u_emily",), "weighed": approved_parts.Weighed()}
    [company] = _approve([EFFORT], scope=COMPANY, **security)
    [hers] = _approve([_value("mega")], scope=emily, **security)
    [ended] = _approve([_value("old")], scope=COMPANY, now=NOW - timedelta(days=APPROVAL_DAYS), **security)
    [paused, revoked, declared, raced] = [_approve([_value(word)], scope=COMPANY, **security)[0]
                                          for word in ("paused", "gone", "known", "raced")]  # fmt: skip
    await backend.write_approvals([company, hers, ended, paused, revoked, declared, raced])
    await backend.set_state(paused.id, "suspended")
    await backend.set_state(revoked.id, "revoked")
    await backend.declare([Declared(PROFILE, "openai", "value", "/reasoning/effort", "known", "0.17.1")], actor="test")
    await parts.refresh()
    for row in (company, hers):
        assert await parts.renew_for_everyone(row.id, actor="u_mark") is True
        renewed = parts.approved.get(row.id)
        assert renewed is not None and renewed.granted == later and renewed.state == "active"
        assert renewed.ends == later + timedelta(seconds=APPROVAL_DAYS * 86_400)
    counter = (await backend.load())[1]
    for row in (ended, paused, revoked, declared):
        with pytest.raises(NotRenewable):
            await parts.renew_for_everyone(row.id, actor="u_mark")
    assert await parts.renew_for_everyone("a0000000000", actor="u_mark") is False
    # The index read it in use; its write finds it revoked (another instance's, not read yet), or ended by then.
    await backend.set_state(raced.id, "revoked")
    with pytest.raises(NotRenewable):
        await parts.renew_for_everyone(raced.id, actor="u_mark")
    clocks["store"] = hers.granted + timedelta(days=APPROVAL_DAYS + 11)  # past the renewed end, by the store's clock
    with pytest.raises(NotRenewable):
        await parts.renew_for_everyone(hers.id, actor="u_mark")
    for row in (revoked, declared):  # a person's own renewal: never one revoked or declared, as its write finds them
        with pytest.raises(NotRenewable):
            await backend.renew(row.id, clocks["store"] + timedelta(days=1))
    # One that keeps nothing of how it was decided (made by 0.17.0 or earlier): renewed by nobody, as the index holds
    # it and as its write finds it, nothing written.
    [unweighed] = _approve([_value("old-shape")], scope=COMPANY, issuer="security", requesters=("u_emily",))
    await backend.write_approvals([unweighed])
    await parts.refresh()
    clocks["store"] = clocks["index"] = later
    counter = (await backend.load())[1]
    with pytest.raises(NotWeighed):
        await parts.renew_for_everyone(unweighed.id, actor="u_mark")
    with pytest.raises(NotWeighed):
        await backend.renew(unweighed.id, later + timedelta(days=1), active=True, weighed=True)
    # Nor one whose kept inputs overflowed (it kept only that), as the index holds it and as its write finds it.
    overflowed = approved_parts.Weighed(overflowed=True)
    [past] = _approve(
        [_value("past-bound")], scope=COMPANY, issuer="security", requesters=("u_emily",), weighed=overflowed
    )
    await backend.write_approvals([past])
    await parts.refresh()
    counter = (await backend.load())[1]
    with pytest.raises(NotWeighed):
        await parts.renew_for_everyone(past.id, actor="u_mark")
    with pytest.raises(NotWeighed):
        await backend.renew(past.id, later + timedelta(days=1), active=True, weighed=True)
    assert (await backend.load())[1] == counter


async def test_a_renewal_its_write_refuses_reads_the_approvals_again(store):
    """A renewal whose write finds the approval revoked (another instance's revoke, not read yet) is refused, and the
    approvals are read again all the same: the list shows it revoked at once, never in use until the next read."""
    from latet.gateway.parts_service import NewParts, NotRenewable

    backend = LocalParts(store, clock=lambda: NOW)
    parts = NewParts(backend, clock=lambda: NOW, changed=lambda: None, recheck=_rechecked)
    [own] = _approve([EFFORT])
    [company] = _approve(
        [_value("mega")], scope=COMPANY, issuer="security", requesters=("u_emily",), weighed=approved_parts.Weighed()
    )
    await backend.write_approvals([own, company])
    await parts.refresh()
    renewals = {
        own.id: lambda: parts.renew(own.id, ""),
        company.id: lambda: parts.renew_for_everyone(company.id, actor="u_mark"),
    }
    for approval, renewal in renewals.items():
        await backend.set_state(approval, "revoked")
        held = parts.approved.get(approval)
        assert held is not None and held.state == "active"  # the index has not read it yet
        with pytest.raises(NotRenewable):
            await renewal()
        held = parts.approved.get(approval)
        assert held is not None and held.state == "revoked"


def test_an_approval_granted_later_admits_nothing():
    """Ruling R25: an approval counts from when it was granted, as it does until it ends: one whose grant is still to
    come (a clock set back, a row granted ahead) admits and vets nothing yet."""
    [approval] = _approve([EFFORT])
    ahead = dataclasses.replace(approval, granted=NOW + timedelta(days=1), ends=NOW + timedelta(days=2))
    assert _admits([ahead], [EFFORT]).missing == (EFFORT,)
    assert not ApprovedParts([ahead], version=1).vetted([ahead.id], requester="", now=NOW)
    assert _admits([ahead], [EFFORT], now=NOW + timedelta(days=1)).missing == ()
    assert _admits([approval], [EFFORT], now=NOW).missing == ()  # from the moment it is granted


def test_a_load_reads_the_counter_and_the_rows_at_one_moment(tmp_path, monkeypatch):
    """The counter's row and the approvals are read in one transaction: another process that writes between the
    two reads (a revoke on a server's other instance; a command on this computer) tears nothing, and the next load
    reads its write."""
    first = Store(tmp_path / "latet.db", ROOT_KEY)
    other = Store(tmp_path / "latet.db", ROOT_KEY)
    try:
        [approval] = _approve([EFFORT])
        assert LocalParts(first)._write_approvals((approval,)) == 1
        read_index = first._parts_index

        def meanwhile():
            found = read_index()
            LocalParts(other)._change(approval.id, lambda row: dataclasses.replace(row, state="suspended"))
            return found

        monkeypatch.setattr(first, "_parts_index", meanwhile)
        opened, counter = first.load_parts()
        assert counter == 1 and from_record(json.loads(opened[approval.id])) == approval
        monkeypatch.undo()
        opened, counter = first.load_parts()
        assert counter == 2 and from_record(json.loads(opened[approval.id])).state == "suspended"
    finally:
        first.close()
        other.close()


async def test_the_store_checks_the_bound_again_when_it_writes(store):
    """Two decisions made from the same listing at once each found room: the store counts again in its transaction,
    and the one past the bound keeps nothing."""
    parts = LocalParts(store)
    assert await parts.write_approvals(_many(127)) == 1
    first, second = _approve([EFFORT]), _approve([_value("max2")])
    assert await parts.write_approvals(first) == 2
    with pytest.raises(ApprovalsFull):
        await parts.write_approvals(second)
    rows, counter = await parts.load()
    assert len(rows) == 128 and counter == 2


async def test_a_row_written_back_is_left_out(tmp_path, store):
    """A row's sealed bytes are bound to its id and to the write that made them, and the counter's own row says
    which write each row is at: an approval revoked and then written back as it was (its old row copied over the new
    one), or a row's bytes moved to another id, grants nothing."""
    parts = LocalParts(store)
    first, second = _approve([EFFORT, _value("max2")])
    await parts.write_approvals([first, second])
    raw = sqlite3.connect(tmp_path / "latet.db", isolation_level=None)
    try:
        [old] = raw.execute("SELECT written, data FROM approved_parts WHERE id = ?", (first.id,)).fetchall()
        await parts.set_state(first.id, "revoked")
        raw.execute("UPDATE approved_parts SET written = ?, data = ? WHERE id = ?", (*old, first.id))
        assert [row.id for row in (await parts.load())[0]] == [second.id]
        raw.execute("UPDATE approved_parts SET data = ? WHERE id = ?", (old[1], second.id))
        assert (await parts.load())[0] == []
    finally:
        raw.close()
    # The next write takes out what no longer reads, and keeps the rest as it was.
    third = _approve([_value("max3")])
    assert await parts.write_approvals(third) == 3
    assert (await parts.load())[0] == third
