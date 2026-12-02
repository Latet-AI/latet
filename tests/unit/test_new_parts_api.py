"""The dashboard's API for cards and approved new parts on a computer (``notes/unknown-values-design.md`` §3, §6 and
§7; Task 11 of ``notes/unknown-values-plan.md``): ``GET /new-parts`` lists the cards that wait and the refused parts,
each value read again with every detector when it is shown; ``POST /new-parts/{card}`` approves or refuses one, whole
or part by part; ``POST /refused-parts/{id}/ask-again`` lifts a refusal once; ``GET /approved-parts`` lists the
approvals, ``DELETE`` revokes one and ``POST .../renew`` gives it 90 days again. Only the dashboard's signed-in
session decides: never the bridge's token, a launch key, a page of another site, or a call without the UI's header."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any

import pytest
from starlette.testclient import TestClient

from latet.api.rest import approved_view
from latet.config import Config, IdentityConfig
from latet.engine.types import EntityClass
from latet.gateway import approved_parts
from latet.gateway.app import create_app
from latet.gateway.approved_parts import Destination, PartsScope, approve_parts
from latet.gateway.forward import waiting_words
from latet.gateway.launch_keys import Binding
from latet.gateway.new_parts import NewPart
from latet.gateway.profile_ids import PROFILE_IDS, WS_SUFFIX, YOUR_AGENT, profile_label

from ..conftest import ROOT_KEY
from .test_exceptions_api import _closed, _daemon, _provider
from .test_mediate_new_parts import CODEX_PATH, _effort
from .test_request_codex_body import CODEX_HEADERS

API = "/_latet/api/v1"
UI = {"x-latet-ui": "1"}
OURS = {"x-latet-ui": "1", "sec-fetch-site": "same-origin"}
CHATGPT_AT = Destination("chatgpt", "https://chatgpt.com:443")
CODEX_PROFILE = "chatgpt.codex.responses.1"
ASK = Config(identity=IdentityConfig(enabled=False), ner="off", unknown_members="ask")


@pytest.fixture
def files(tmp_path, monkeypatch):
    """A computer's daemon in folders of its own, as ``test_exceptions_api``'s."""
    monkeypatch.setenv("LATET_ROOT_KEY", base64.b64encode(ROOT_KEY).decode())
    monkeypatch.setenv("LATET_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("LATET_CONFIG", str(tmp_path / "config.yaml"))
    return tmp_path


def _value(shown: str, place: str = "/reasoning/effort") -> NewPart:
    return NewPart("value", place, "", "string", shown, len(shown), "responses.reasoning.effort")


def _opened(rt: Any, client: TestClient, *parts: NewPart, examples: dict | None = None) -> str:
    """A card of ``parts`` opened as a blocked request of yours opens it (``NewParts.blocked``), on the app's loop."""
    blocked, card = client.portal.call(  # type: ignore[union-attr]
        partial(
            rt.new_parts.blocked,
            list(parts),
            requester="",
            destination=CHATGPT_AT,
            profile=CODEX_PROFILE,
            label=YOUR_AGENT,
            examples=examples,
        )
    )
    assert blocked == "waiting" and card is not None
    return card


def _listed(client: TestClient) -> dict[str, Any]:
    answer = client.get(f"{API}/new-parts")
    assert answer.status_code == 200, answer.text
    return answer.json()


def _admitted(rt: Any, client: TestClient, part: NewPart) -> bool:
    now = rt.exception_clock()
    admission = rt.new_parts.admission([part], requester="", destination=CHATGPT_AT, profile=CODEX_PROFILE, now=now)
    return admission.missing == ()


def _waiting(response: Any) -> bool:
    """Whether ``response`` is the agent's error of a request that waits for a card of one part."""
    if response.status_code != 400:
        return False
    return response.json()["error"]["message"] == waiting_words(YOUR_AGENT, 1, security=False)


# --- listing and deciding ------------------------------------------------------------------------------------------


def test_the_person_lists_and_approves_a_card(files):
    """A Codex request with a new reasoning effort waits and opens a card; the dashboard lists it with what it shows,
    and approving it makes the approval that lets the same request through, to the provider."""
    provider = _provider()
    rt, client = _daemon(files, ASK, provider)
    try:
        assert _waiting(client.post(CODEX_PATH, content=_effort("ultra"), headers=CODEX_HEADERS))
        assert provider.sent == []
        listed = _listed(client)
        [card] = listed["cards"]
        assert listed["refused"] == []
        assert (card["label"], card["destination"], card["scope_kind"], card["waiting_for"]) == (
            YOUR_AGENT,
            "chatgpt",
            "identity",
            "you",
        )
        assert card["profile_label"] == profile_label(CODEX_PROFILE) and card["others"] == 0 and card["opened"]
        [part] = card["parts"]
        assert part == {
            "index": 0, "kind": "value", "place": "/reasoning/effort", "holder": "", "leaf": "string",
            "shown": "ultra", "example": None, "length": 5, "people": 1, "requests": 1, "alone": True,
        }  # fmt: skip
        decided = client.post(f"{API}/new-parts/{card['id']}", json={"action": "approve"}, headers=OURS)
        assert decided.status_code == 200, decided.text
        assert decided.json() == {"ok": True, "state": "approved"}
        assert _listed(client)["cards"] == []
        [approved] = client.get(f"{API}/approved-parts").json()["approved"]
        assert approved["kind"] == "value" and approved["place"] == "/reasoning/effort" and approved["shown"] == "ultra"
        assert (approved["destination"], approved["scope_kind"], approved["issued_by"], approved["state"]) == (
            "chatgpt",
            "identity",
            "you",
            "active",
        )
        assert approved["profile_label"] == profile_label(CODEX_PROFILE)
        granted, ends = datetime.fromisoformat(approved["granted"]), datetime.fromisoformat(approved["ends"])
        assert ends - granted == timedelta(days=90)
        assert set(approved) == {
            "id", "kind", "place", "holder", "shown", "destination", "profile_label", "scope_kind", "issued_by",
            "granted", "ends", "state", "any_text",
        }  # fmt: skip
        assert approved["any_text"] is False  # approved by its value
        assert _admitted(rt, client, _value("ultra"))
        # The same request no longer waits: it goes on to the provider, here one on this computer, which answers it.
        answered = client.post(CODEX_PATH, content=_effort("ultra"), headers=CODEX_HEADERS)
        assert answered.status_code == 200 and len(provider.sent) == 1, answered.text
        # Deciding it again: it waits no more.
        again = client.post(f"{API}/new-parts/{card['id']}", json={"action": "approve"}, headers=OURS)
        assert again.status_code == 409 and again.json()["code"] == "stale"
    finally:
        _closed(rt, client)


def test_a_card_is_approved_part_by_part(files):
    rt, client = _daemon(files, ASK)
    try:
        card = _opened(rt, client, _value("ultra"), _value("dense", "/reasoning/summary"))
        [view] = _listed(client)["cards"]
        assert [part["shown"] for part in view["parts"]] == ["ultra", "dense"]
        for wrong in ({"action": "keep"}, {"action": "approve", "parts": []}, {"action": "approve", "parts": [5]},
                      {"action": "approve", "parts": [True]}, {"action": "approve", "parts": "0"}):  # fmt: skip
            refused = client.post(f"{API}/new-parts/{card}", json=wrong, headers=OURS)
            assert refused.status_code == 400, (wrong, refused.text)
        decided = client.post(f"{API}/new-parts/{card}", json={"action": "approve", "parts": [1]}, headers=OURS)
        assert decided.json() == {"ok": True, "state": "partly"}
        assert _admitted(rt, client, _value("dense", "/reasoning/summary"))
        assert not _admitted(rt, client, _value("ultra"))
    finally:
        _closed(rt, client)


# --- who may decide ------------------------------------------------------------------------------------------------


def test_the_bridge_token_alone_cannot_decide(files):
    """The CLI's token (an agent at the computer can read it) opens no session: 401; and no route under
    ``/_latet/admin/`` decides a card."""
    rt, client = _daemon(files, ASK)
    try:
        card = _opened(rt, client, _value("ultra"))
        token = {"x-latet-token": str(rt.gateway.bridge_token)}
        bare = TestClient(create_app(rt.gateway), base_url="http://127.0.0.1:5283")
        decided = bare.post(f"{API}/new-parts/{card}", json={"action": "approve"}, headers={**OURS, **token})
        assert decided.status_code == 401
        for method, path in (
            ("GET", "/_latet/admin/new-parts"),
            ("POST", f"/_latet/admin/new-parts/{card}"),
            ("POST", f"/_latet/admin/approved-parts/{card}/renew"),
        ):
            answer = bare.request(method, path, json={"action": "approve"}, headers={**UI, **token})
            assert answer.status_code == 404, (path, answer.text)
        assert [view["id"] for view in _listed(client)["cards"]] == [card]
    finally:
        _closed(rt, client)


def test_a_launch_key_is_not_a_session(files):
    """The key a `latet <agent>` launch hands its agent's environment opens nothing of the dashboard: as its header,
    as a cookie, or before the path; the card still waits."""
    rt, client = _daemon(files, ASK)
    try:
        card = _opened(rt, client, _value("ultra"))
        owner = rt.launch_keys
        key = owner.commit_open(owner.begin_open("computer"), Binding(b"C:/work/shop", b"C:/work/shop", "0a" * 6))[
            "key"
        ]
        bare = TestClient(create_app(rt.gateway), base_url="http://127.0.0.1:5283")
        path = f"{API}/new-parts/{card}"
        tries = [
            bare.post(path, json={"action": "approve"}, headers={**OURS, "x-latet-launch-key": key}),
            bare.post(path, json={"action": "approve"}, headers=OURS, cookies={"latet_session": key}),
            bare.post(f"/_k/{key}{path}", json={"action": "approve"}, headers=OURS),
            bare.get(f"{API}/new-parts", headers={"x-latet-launch-key": key}),
        ]
        assert all(400 <= answer.status_code < 500 for answer in tries), [answer.status_code for answer in tries]
        assert all("ultra" not in answer.text for answer in tries)
        assert [view["id"] for view in _listed(client)["cards"]] == [card]
    finally:
        _closed(rt, client)


def test_without_the_ui_header_403(files):
    rt, client = _daemon(files, ASK)
    try:
        card = _opened(rt, client, _value("ultra"))
        site = {"sec-fetch-site": "same-origin"}
        for answer in (
            client.post(f"{API}/new-parts/{card}", json={"action": "approve"}, headers=site),
            client.delete(f"{API}/approved-parts/a0123456789", headers=site),
            client.post(f"{API}/approved-parts/a0123456789/renew", headers=site),
            client.post(f"{API}/refused-parts/r0123456789/ask-again", headers=site),
        ):
            assert answer.status_code == 403 and answer.json()["error"] == "missing X-Latet-UI header"
        assert [view["id"] for view in _listed(client)["cards"]] == [card]
    finally:
        _closed(rt, client)


@pytest.mark.parametrize("site", ["cross-site", "same-site", "none"])
def test_cross_site_403(files, site):
    """A deciding call comes from the dashboard's own pages (``Sec-Fetch-Site: same-origin``) or from a client that
    says nothing of where it comes from: another site's page, a page of the same site on another port and a link
    opened from outside the page (``none``) decide nothing, as Latet Enterprise's deciders' routes."""
    rt, client = _daemon(files, ASK)
    try:
        card = _opened(rt, client, _value("ultra"))
        headers = {**UI, "sec-fetch-site": site}
        for answer in (
            client.post(f"{API}/new-parts/{card}", json={"action": "approve"}, headers=headers),
            client.delete(f"{API}/approved-parts/a0123456789", headers=headers),
            client.post(f"{API}/approved-parts/a0123456789/renew", headers=headers),
            client.post(f"{API}/refused-parts/r0123456789/ask-again", headers=headers),
        ):
            assert answer.status_code == 403, answer.text
        assert [view["id"] for view in _listed(client)["cards"]] == [card]
        # A client that says nothing of where it comes from (no fetch metadata) decides, signed in.
        decided = client.post(f"{API}/new-parts/{card}", json={"action": "refuse"}, headers=UI)
        assert decided.status_code == 200 and decided.json()["state"] == "refused"
    finally:
        _closed(rt, client)


# --- what is shown -------------------------------------------------------------------------------------------------


def test_history_off_shows_no_value(files):
    """With the history off, a card, a refused part and an approval show kinds and places only: no value, shape or
    example, and no length either (Ruling R31: a short word's length nearly gives it away)."""
    rt, client = _daemon(files, ASK.model_copy(update={"history": "off"}))
    try:
        key = "pcx_" + "0f" * 16
        cache = NewPart("cache-key", "/prompt_cache_key", "", "string", "pcx_<hex:32>", len(key), "cache key")
        card = _opened(rt, client, cache, examples={cache.key(): key})
        [view] = _listed(client)["cards"]
        [part] = view["parts"]
        assert (part["kind"], part["place"], part["shown"], part["example"], part["length"]) == (
            "cache-key",
            "/prompt_cache_key",
            None,
            None,
            None,
        )
        assert part["leaf"] == "string"  # a kind, Latet's word: the card says what sort of value, never which
        word = _opened(rt, client, _value("ultra"))
        [short] = next(card for card in _listed(client)["cards"] if card["id"] == word)["parts"]
        assert (short["shown"], short["length"]) == (None, None)
        assert "pcx_" not in str(view)
        client.post(f"{API}/new-parts/{card}", json={"action": "refuse"}, headers=OURS)
        [refused] = _listed(client)["refused"]
        assert (refused["kind"], refused["place"], refused["shown"]) == ("cache-key", "/prompt_cache_key", None)
        approving = _opened(rt, client, _value("ultra"))
        client.post(f"{API}/new-parts/{approving}", json={"action": "approve"}, headers=OURS)
        [approved] = client.get(f"{API}/approved-parts").json()["approved"]
        assert approved["shown"] is None and approved["place"] == "/reasoning/effort"
        assert "ultra" not in client.get(f"{API}/approved-parts").text and "pcx_" not in str(_listed(client))
    finally:
        _closed(rt, client)


def test_a_part_says_its_leaf(files):
    """Each part names its leaf's JSON kind, so that the dashboard says "a number, checked" of a number it does not
    show, and shows a field that is an empty object or array (Ruling R15) as a new field with no value."""
    rt, client = _daemon(files, ASK)
    try:
        number = NewPart("member", "/metadata/retries", "", "number", None, 2, "member")
        empty = NewPart("member", "/metadata/tags", "", "object", None, 2, "member")
        for part in (number, empty):
            _opened(rt, client, part)
        leaves = {part["place"]: part["leaf"] for card in _listed(client)["cards"] for part in card["parts"]}
        assert leaves == {"/metadata/retries": "number", "/metadata/tags": "object"}
    finally:
        _closed(rt, client)


def test_with_history_on_an_id_shows_your_example(files):
    rt, client = _daemon(files, ASK)
    try:
        key = "pcx_" + "0f" * 16
        cache = NewPart("cache-key", "/prompt_cache_key", "", "string", "pcx_<hex:32>", len(key), "cache key")
        _opened(rt, client, cache, examples={cache.key(): key})
        [part] = _listed(client)["cards"][0]["parts"]
        assert (part["shown"], part["example"]) == ("pcx_<hex:32>", "pcx_0f0f\N{HORIZONTAL ELLIPSIS}")
        assert key not in str(_listed(client))
    finally:
        _closed(rt, client)


def test_a_part_a_detector_now_stops_is_not_shown(files):
    """Review Focus 5: a value the vault learnt after its card opened is read again when the card is shown, and taken
    off it; a card left with nothing to show is not listed, and approving it approves nothing. A refused part's
    value a detector now stops is not listed either, nor asked about again (Ruling R31)."""
    rt, client = _daemon(files, ASK)
    try:
        both = _opened(rt, client, _value("acmefusion"), _value("dense", "/reasoning/summary"))
        alone = _opened(rt, client, _value("acmefusion", "/text/verbosity"))
        refused = _opened(rt, client, _value("acmefusion", "/service_tier"))
        client.post(f"{API}/new-parts/{refused}", json={"action": "refuse"}, headers=OURS)
        [record] = _listed(client)["refused"]
        assert len(_listed(client)["cards"]) == 2
        rt.mediator.engine.vault.intern("PROJECT", EntityClass.CUSTOM, "acmefusion")
        listed = _listed(client)
        assert "acmefusion" not in str(listed) and listed["refused"] == []
        [view] = listed["cards"]
        assert view["id"] == both and [(part["index"], part["shown"]) for part in view["parts"]] == [(1, "dense")]
        decided = client.post(f"{API}/new-parts/{alone}", json={"action": "approve"}, headers=OURS)
        assert decided.json() == {"ok": True, "state": "refused"}
        assert not _admitted(rt, client, _value("acmefusion", "/text/verbosity"))
        asked = client.post(f"{API}/refused-parts/{record['id']}/ask-again", headers=OURS)
        assert asked.status_code == 404, asked.text
        [kept] = client.portal.call(partial(rt.new_parts.cards.refused_parts, viewer=""))  # type: ignore[union-attr]
        assert kept.id == record["id"] and kept.asked_again is False  # still refused: nothing was lifted
    finally:
        _closed(rt, client)


# --- refused parts, approvals ---------------------------------------------------------------------------------------


def test_refuse_then_ask_again_once(files):
    rt, client = _daemon(files, ASK)
    try:
        assert _waiting(client.post(CODEX_PATH, content=_effort("ultra"), headers=CODEX_HEADERS))
        [card] = _listed(client)["cards"]
        decided = client.post(f"{API}/new-parts/{card['id']}", json={"action": "refuse"}, headers=OURS)
        assert decided.json() == {"ok": True, "state": "refused"}
        listed = _listed(client)
        assert listed["cards"] == []
        [record] = listed["refused"]
        assert set(record) == {
            "id", "kind", "place", "holder", "shown", "destination", "profile_label", "refused", "until",
            "asked_again", "refused_by",
        }  # fmt: skip
        assert (record["kind"], record["place"], record["shown"], record["destination"]) == (
            "value",
            "/reasoning/effort",
            "ultra",
            "chatgpt",
        )
        assert record["asked_again"] is False and record["profile_label"] == profile_label(CODEX_PROFILE)
        assert record["refused_by"] == "you"  # on a computer, always
        refused_at, until = datetime.fromisoformat(record["refused"]), datetime.fromisoformat(record["until"])
        assert until - refused_at == timedelta(days=30)
        # While it lasts, the same request is refused and opens no card.
        again = client.post(CODEX_PATH, content=_effort("ultra"), headers=CODEX_HEADERS)
        assert again.status_code == 400 and _listed(client)["cards"] == []
        asked = client.post(f"{API}/refused-parts/{record['id']}/ask-again", headers=OURS)
        assert asked.status_code == 200 and asked.json() == {"ok": True}
        twice = client.post(f"{API}/refused-parts/{record['id']}/ask-again", headers=OURS)
        assert twice.status_code == 409 and twice.json()["code"] == "already-asked"
        assert _listed(client)["refused"][0]["asked_again"] is True
        unknown = client.post(f"{API}/refused-parts/r9999999999/ask-again", headers=OURS)
        assert unknown.status_code == 404
        # Its next request opens a card again.
        assert _waiting(client.post(CODEX_PATH, content=_effort("ultra"), headers=CODEX_HEADERS))
        assert len(_listed(client)["cards"]) == 1
    finally:
        _closed(rt, client)


def test_revoke_and_renew(files):
    rt, client = _daemon(files, ASK)
    clock = {"now": datetime.now(UTC)}
    rt.exception_clock = lambda: clock["now"]
    try:
        card = _opened(rt, client, _value("ultra"))
        client.post(f"{API}/new-parts/{card}", json={"action": "approve"}, headers=OURS)
        [approved] = client.get(f"{API}/approved-parts").json()["approved"]
        first_end = datetime.fromisoformat(approved["ends"])
        clock["now"] += timedelta(days=10)
        renewed = client.post(f"{API}/approved-parts/{approved['id']}/renew", headers=OURS)
        assert renewed.status_code == 200, renewed.text
        assert datetime.fromisoformat(renewed.json()["ends"]) == clock["now"] + timedelta(days=90)
        [after] = client.get(f"{API}/approved-parts").json()["approved"]
        assert datetime.fromisoformat(after["ends"]) - first_end == timedelta(days=10)
        assert datetime.fromisoformat(after["granted"]) == clock["now"] and after["state"] == "active"
        assert client.post(f"{API}/approved-parts/a9999999999/renew", headers=OURS).status_code == 404
        assert client.delete(f"{API}/approved-parts/a9999999999", headers=OURS).status_code == 404
        revoked = client.delete(f"{API}/approved-parts/{approved['id']}", headers=OURS)
        assert revoked.status_code == 200 and revoked.json() == {"ok": True}
        assert not _admitted(rt, client, _value("ultra"))
        [gone] = client.get(f"{API}/approved-parts").json()["approved"]
        assert gone["state"] == "revoked"
        assert (
            client.delete(f"{API}/approved-parts/{approved['id']}", headers=OURS).status_code == 200
        )  # once is enough
        again = client.post(f"{API}/approved-parts/{approved['id']}/renew", headers=OURS)
        assert again.status_code == 409 and again.json()["code"] == "stale"
        assert not _admitted(rt, client, _value("ultra"))
    finally:
        _closed(rt, client)


def test_an_approval_past_its_end_is_listed_as_ended(files):
    rt, client = _daemon(files, ASK)
    clock = {"now": datetime.now(UTC)}
    rt.exception_clock = lambda: clock["now"]
    try:
        card = _opened(rt, client, _value("ultra"))
        client.post(f"{API}/new-parts/{card}", json={"action": "approve"}, headers=OURS)
        clock["now"] += timedelta(days=91)
        [approved] = client.get(f"{API}/approved-parts").json()["approved"]
        assert approved["state"] == "ended"
        renewed = client.post(f"{API}/approved-parts/{approved['id']}/renew", headers=OURS)
        assert renewed.status_code == 200 and client.get(f"{API}/approved-parts").json()["approved"][0]["state"] == (
            "active"
        )
    finally:
        _closed(rt, client)


def test_a_failure_after_the_write_is_never_called_a_wrong_request(files):
    """Ruling R31: a ``ValueError`` once a decision or a renewal was written (the approvals read again, here) is the
    daemon's failure, a 500, never the 400 of parts that are not the card's nor the 409 of an approval not renewed."""
    rt, client = _daemon(files, ASK)
    try:
        approved = _opened(rt, client, _value("ultra"))
        assert client.post(f"{API}/new-parts/{approved}", json={"action": "approve"}, headers=OURS).status_code == 200
        [row] = client.get(f"{API}/approved-parts").json()["approved"]
        card = _opened(rt, client, _value("dense", "/reasoning/summary"))

        async def unread() -> bool:
            raise ValueError("an approval's record that cannot be read")

        rt.new_parts.refresh = unread
        decided = client.post(f"{API}/new-parts/{card}", json={"action": "approve"}, headers=OURS)
        assert decided.status_code == 500 and decided.json() == {"error": "internal error"}
        renewed = client.post(f"{API}/approved-parts/{row['id']}/renew", headers=OURS)
        assert renewed.status_code == 500 and renewed.json() == {"error": "internal error"}
    finally:
        _closed(rt, client)


def test_a_company_approval_is_refused_for_you_alone_and_another_s_is_not_yours(files):
    """What Latet Enterprise's security team approves for everyone (kept by the same backend, Task 14) is listed with
    its value only where your own requests met it; Revoke refuses it for you alone, and it is not yours to renew. An
    approval of another person's is neither listed nor yours to revoke."""
    rt, client = _daemon(files, ASK)
    try:
        now = rt.exception_clock()
        made = {
            "company": PartsScope("company", ""),
            "another": PartsScope("identity", "u_mark"),
        }
        rows = [
            *approve_parts(
                [_value("ultra")], scope=made["company"], destination=CHATGPT_AT, profile=CODEX_PROFILE,
                issuer="security", approver="u_sec", requesters=["u_mark"], now=now, existing=(),
            ),
            *approve_parts(
                [_value("dense", "/reasoning/summary")], scope=made["another"], destination=CHATGPT_AT,
                profile=CODEX_PROFILE, issuer="person", approver="u_mark", requesters=["u_mark"], now=now, existing=(),
            ),
        ]  # fmt: skip
        client.portal.call(rt.new_parts._backend.write_approvals, rows)  # type: ignore[union-attr]
        client.portal.call(rt.new_parts.refresh)  # type: ignore[union-attr]
        company, another = rows
        [listed] = client.get(f"{API}/approved-parts").json()["approved"]
        # While the company's approvals do not apply (here, as after a trial's end or on a computer), it is not in use.
        assert listed["id"] == company.id and listed["state"] == "suspended"
        rt.new_parts.company_counts = lambda: True  # type: ignore[union-attr]  # as Latet Enterprise's license has it
        [listed] = client.get(f"{API}/approved-parts").json()["approved"]
        assert listed["id"] == company.id and listed["scope_kind"] == "company" and listed["issued_by"] == "security"
        assert listed["shown"] is None and listed["state"] == "active"  # u_mark's requests met it, never yours
        assert client.post(f"{API}/approved-parts/{company.id}/renew", headers=OURS).json()["code"] == "not-yours"
        # Another person's: answered as no approval of that id, which says nothing of it.
        assert client.delete(f"{API}/approved-parts/{another.id}", headers=OURS).status_code == 404
        assert client.post(f"{API}/approved-parts/{another.id}/renew", headers=OURS).status_code == 404
        assert client.delete(f"{API}/approved-parts/{company.id}", headers=OURS).json() == {"ok": True}
        [refused] = client.get(f"{API}/approved-parts").json()["approved"]
        assert refused["state"] == "refused-for-you"
        assert rt.new_parts.approved.get(company.id).refused_by == frozenset({""})
        assert rt.new_parts.approved.get(another.id).state == "active"
    finally:
        _closed(rt, client)


def test_a_company_approval_of_a_new_field_shows_its_place_only_to_its_requesters(files):
    """Ruling R49 (5): a new field's place is the name a client chose (``/x_codename``), which nobody outside a
    company sign-in sees: a company approval of one lists no place to a person whose requests did not meet it (the
    dashboard says "a new field", with its holder), its place to one whose did, and a value's place to everyone."""
    rt, client = _daemon(files, ASK)
    try:
        now = rt.exception_clock()
        field = NewPart("member", "/x_codename", "", "string", "orion", 5, "member")
        rows = [
            *approve_parts(
                [field, _value("ultra")], scope=PartsScope("company", ""), destination=CHATGPT_AT,
                profile=CODEX_PROFILE, issuer="security", approver="u_sec", requesters=["u_mark"], now=now,
                existing=(),
            ),
        ]  # fmt: skip
        client.portal.call(rt.new_parts._backend.write_approvals, rows)  # type: ignore[union-attr]
        client.portal.call(rt.new_parts.refresh)  # type: ignore[union-attr]
        listed = {row["kind"]: row for row in client.get(f"{API}/approved-parts").json()["approved"]}
        assert listed["member"]["place"] is None and "x_codename" not in client.get(f"{API}/approved-parts").text
        assert listed["value"]["place"] == "/reasoning/effort"
        theirs = [approved_view(row, viewer="u_mark", history_on=False, now=now) for row in rows]
        assert [view["place"] for view in theirs] == ["/x_codename", "/reasoning/effort"]
    finally:
        _closed(rt, client)


def test_full_answers_409(files, monkeypatch):
    """Past the approvals a person may hold at once, a card's approval is refused whole, and the card still waits."""
    monkeypatch.setattr(approved_parts, "IDENTITY_APPROVALS_MOST", 1)
    rt, client = _daemon(files, ASK)
    try:
        first = _opened(rt, client, _value("ultra"))
        assert client.post(f"{API}/new-parts/{first}", json={"action": "approve"}, headers=OURS).status_code == 200
        second = _opened(rt, client, _value("dense", "/reasoning/summary"))
        full = client.post(f"{API}/new-parts/{second}", json={"action": "approve"}, headers=OURS)
        assert full.status_code == 409 and full.json()["code"] == "full"
        assert [view["id"] for view in _listed(client)["cards"]] == [second]
        assert len(client.get(f"{API}/approved-parts").json()["approved"]) == 1
    finally:
        _closed(rt, client)


# --- a profile's label -----------------------------------------------------------------------------------------------


def test_every_profile_has_a_label_of_latets_own():
    for profile in PROFILE_IDS:
        label = profile_label(profile)
        assert label and label != profile and label == profile_label(profile + WS_SUFFIX), profile
    assert profile_label(CODEX_PROFILE) == "ChatGPT Codex Responses API"
    assert profile_label("anthropic.messages.1") == "Anthropic Messages API"
    assert profile_label("gemini.v1beta.generateContent.1") == "Gemini API generateContent (v1beta)"
    # Anything else is never quoted: it says what it is in Latet's words alone.
    assert profile_label("x-custom.<script>.1") == "a request profile"


# --- the dashboard's badge -------------------------------------------------------------------------------------------


def test_the_badge_counts_the_cards_that_wait_for_you(files, monkeypatch):
    """``GET /new-parts/count``: how many cards wait for your own decision, the menu's badge, read as often as the menu
    is shown: from the cards as kept, no detector run (``recheck`` is never called), nothing of a card; behind the
    dashboard's sign-in as every route."""
    rt, client = _daemon(files, ASK)
    try:
        assert client.get(f"{API}/new-parts/count").json() == {"waiting": 0}
        first = _opened(rt, client, _value("ultra"))
        _opened(rt, client, _value("dense", "/reasoning/summary"))

        async def no_detector(*_args: object) -> frozenset:
            raise AssertionError("the count runs no detector")

        monkeypatch.setattr(rt.new_parts, "_passing", no_detector)
        counted = client.get(f"{API}/new-parts/count")
        assert counted.status_code == 200 and counted.json() == {"waiting": 2} and "ultra" not in counted.text
        monkeypatch.undo()
        client.post(f"{API}/new-parts/{first}", json={"action": "refuse"}, headers=OURS)
        assert client.get(f"{API}/new-parts/count").json() == {"waiting": 1}
        bare = TestClient(create_app(rt.gateway), base_url="http://127.0.0.1:5283")
        assert bare.get(f"{API}/new-parts/count").status_code == 401
        token = {"x-latet-token": str(rt.gateway.bridge_token)}
        assert bare.get(f"{API}/new-parts/count", headers=token).status_code == 401
    finally:
        _closed(rt, client)


def test_the_badge_counts_no_card_that_waits_for_someone_else(files, monkeypatch):
    """A card that waits for the security team (central approvals) is not yours to decide: the badge leaves it out."""
    rt, client = _daemon(files, ASK)
    try:
        _opened(rt, client, _value("ultra"))
        monkeypatch.setattr(rt.new_parts, "routing", lambda _requester: "security")
        assert client.get(f"{API}/new-parts/count").json() == {"waiting": 0}
    finally:
        _closed(rt, client)


# --- what `latet doctor` reads ---------------------------------------------------------------------------------------


def test_the_daemon_s_health_counts_the_cards_that_wait(files):
    """A count alone, as the Live Reviewer's batches are counted there: nothing of a card."""
    rt, client = _daemon(files, ASK)
    try:
        assert client.get("/_latet/health").json()["new_parts"] == {"waiting": 0}
        _opened(rt, client, _value("ultra"))
        _opened(rt, client, _value("dense", "/reasoning/summary"))
        health = client.get("/_latet/health")
        assert health.json()["new_parts"] == {"waiting": 2} and "ultra" not in health.text
    finally:
        _closed(rt, client)


@pytest.mark.parametrize(("answer", "cards"), [({"new_parts": {"waiting": 3}}, 3), ({}, None)])
def test_the_daemon_s_status_reads_the_count(files, answer, cards):
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from latet.service import daemon

    class Health(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"version": "test", "masking": True, **answer}).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        status = daemon.status(server.server_address[1])
    finally:
        server.shutdown()
        server.server_close()
    assert status.running and status.cards == cards
