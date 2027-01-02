"""The applications API's unmask, checked (notes/leftover-fakes-design.md, section 3): each text restored from the key's
whole vault, a fake a model wrote in another layout put back where it is safe (in the model's layout), and the places
where a fake may still be answered (``unrestored``: type, class, where, and one reason; never a text). ``shown``, the
masked text the model was given for each text, puts its fakes in scope, and a text that holds a fake its entry does not
says so (``shown_mismatch``). On a server the key's vault answers the loose keys from PostgreSQL, within the call's
lookup budget: a text past it is answered not checked. The administration log counts them, and names no text.

The checks run on request (notes/leftover-fakes-design.md, "Revision of 2026-12-09", items 4 and 19): for an unmask
with ``shown``, or ``"check": true``, or of a key whose administrator turned ``check_every_unmask`` on. Any other unmask
is today's exact restore (``Engine.unmask``), answered as 0.17 answered it: each result its text and how many values."""

import asyncio
import json
import time

import pytest
from starlette.responses import JSONResponse

from latet.engine.anchors import words_and_windows
from latet.engine.loose import loose_key
from latet.engine.types import EntityClass
from latet.engine.vault import Entity
from latet.server.operations import server_app
from latet.server.vault import PgVaultStore

from ..unit.test_bench_apps import bench
from .support import captured_logs
from .test_apps_api import IBAN, PHONE, _calling, _post, _token, _values_of

pytestmark = pytest.mark.server

LAURA, ADA = "Laura Bianchi", "Ada Rossi"  # a customer, and her fake
MARCO, UGO = "Marco Verdi", "Ugo Ferri"  # another, and his
TABLE = "1 " * 20_000  # a table of numbers: each run of digits holds many windows, more than one call may ask for
ADMIN = "/_latet/server/v1/admin"
# The refusal of an unmask whose check is neither true nor false (400), in fixed words that quote nothing of it.
CHECK = "check is true or false: true checks each text and answers unrestored, as shown does"


def _grouped(iban: str) -> str:
    """An IBAN written in groups of four, as a model may write its fake."""
    return " ".join(iban[at : at + 4] for at in range(0, len(iban), 4))


def _national(phone: str) -> str:
    """A phone written with its country code (`+39`) as a model may write it without: its national number in groups."""
    digits = loose_key(phone)[2:]
    return f"{digits[:3]}-{digits[3:6]}-{digits[6:]}"


async def _persons(server, key, *pairs: tuple[str, str]) -> None:
    """The persons of ``pairs`` (a value and its fake) kept in the key's vault in PostgreSQL, as another instance keeps
    them: the space here holds none of them in memory, and finds them in its store."""
    vault = (await server.spaces.runtime(key)).built.vault
    for value, fake in pairs:
        entity = Entity(vault.entity_id("PERSON", value), "PERSON", EntityClass.NER, value, fake, 0, time.time(), "ner")
        assert await asyncio.to_thread(vault._store.save_entity, entity) is None


def _place(text: str, found: str, etype: str, eclass: str, reason: str) -> dict:
    """The place of ``found`` in ``text`` (the text answered), as an unmask answers it in ``unrestored``."""
    start = text.index(found)
    return {"type": etype, "class": eclass, "start": start, "end": start + len(found), "reason": reason}


async def test_unmask_answers_unrestored_and_restores_regrouped_ibans(server, monkeypatch):
    """Without shown, with "check": true: an IBAN's fake a model wrote in groups of four comes back as the value, in the
    model's layout, its loose key answered by the key's vault in PostgreSQL; a phone's fake written without its country
    code is left as written (out of scope a phone is never restored loosely: a run of digits that belongs to nobody can
    equal a fake's) and answered as a place where a fake may be, by its type, class and reason alone. The call asks its
    store once for the fakes the text's words name, once for its loose keys, and once for the values the runs a fake's
    key claims hold: the run restored is checked for the values it holds (``Masker.known_in``) with no statement of its
    own."""
    _, secret = server.identities.add_key("Billing CI")
    asked: list[list[str]] = []
    words: list[object] = []
    rows, bounded = PgVaultStore.loose_rows, PgVaultStore.bounded_words

    def loose_rows(store, keys, **fresh):
        asked.append(list(keys))
        return rows(store, keys, **fresh)

    def bounded_words(store, roles, found, budget):
        words.append(roles)
        return bounded(store, roles, found, budget)

    monkeypatch.setattr(PgVaultStore, "loose_rows", loose_rows)
    monkeypatch.setattr(PgVaultStore, "bounded_words", bounded_words)
    async with _calling(server) as client:
        masked = (await _post(client, secret, "mask", {"texts": [f"IBAN {IBAN}, call {PHONE}"]})).json()["results"][0]
        iban_fake, phone_fake = _values_of(masked["text"], masked["replacements"])
        answer = f"Pay to {_grouped(iban_fake)} and call {_national(phone_fake)} today."
        asked.clear()
        words.clear()
        unmasked = await _post(client, secret, "unmask", {"texts": [answer], "check": True})
    assert unmasked.status_code == 200
    restored = answer.replace(_grouped(iban_fake), _grouped(IBAN))
    assert unmasked.json() == {
        "results": [
            {
                "text": restored,
                "restored": 1,
                "restored_parts": 0,
                "unrestored": [_place(restored, _national(phone_fake), "PHONE", "pii", "ambiguous")],
            }
        ]
    }
    # The call's keys, asked of the store at once; and all of it once more where the store was seen to change meanwhile
    # (what the masking kept, heard of late), which is done once at most.
    assert len(asked) in (1, 2) and all(loose_key(iban_fake) in keys for keys in asked)
    assert words == ["surrogate", "original"] * len(asked)


async def test_shown_restores_a_phone_and_a_first_name(server):
    """With shown, its fakes are in scope: a phone's fake the model wrote without its country code, in another layout,
    comes back as the value's national number in that layout, and a person's first name alone as the value's (the
    person kept in PostgreSQL alone); the same answer without shown restores neither, and answers where each may be."""
    key, secret = server.identities.add_key("Billing CI")
    async with _calling(server) as client:
        await _persons(server, key, (LAURA, ADA))
        masked = (await _post(client, secret, "mask", {"texts": [f"call {PHONE}"]})).json()["results"][0]
        [phone_fake] = _values_of(masked["text"], masked["replacements"])
        shown = f"Ticket of {ADA}: {masked['text']}"
        answer = f"Hi Ada, we will call you at {_national(phone_fake)}."
        unmasked = await _post(client, secret, "unmask", {"texts": [answer, answer], "shown": [shown, None]})
    assert unmasked.status_code == 200
    scoped, unscoped = unmasked.json()["results"]
    assert scoped == {
        "text": f"Hi Laura, we will call you at {_national(PHONE)}.",
        "restored": 2,
        "restored_parts": 1,  # the first name, put back alone
        "unrestored": [],
    }
    assert unscoped == {
        "text": answer,
        "restored": 0,
        "restored_parts": 0,
        "unrestored": [
            _place(answer, "Ada", "PERSON", "ner", "name-part"),
            _place(answer, _national(phone_fake), "PHONE", "pii", "ambiguous"),
        ],
    }


async def test_shown_mismatch_is_answered(server):
    """A text that holds a whole fake of the key that its entry of shown does not (another item's masked text, the text
    in clear given as shown, an empty entry) says shown_mismatch, and is checked as without shown: the parts of the
    entry's fakes are not restored in it (another customer's first name never lands in this answer). A text with no
    fake matches an entry with none, an empty one too: a ticket with no personal data says nothing."""
    key, secret = server.identities.add_key("Billing CI")
    answer, clean = f"Dear {ADA}, Ugo will call you.", "Thanks, all done."
    texts = [answer, answer, answer, clean, clean]
    shown = [f"Ticket of {UGO}", f"Ticket of {LAURA}", "", "", "Your order has shipped."]
    async with _calling(server) as client:
        await _persons(server, key, (LAURA, ADA), (MARCO, UGO))
        unmasked = await _post(client, secret, "unmask", {"texts": texts, "shown": shown})
    assert unmasked.status_code == 200
    restored = f"Dear {LAURA}, Ugo will call you."
    mismatched = {
        "text": restored,
        "restored": 1,
        "restored_parts": 0,
        "unrestored": [_place(restored, "Ugo", "PERSON", "ner", "name-part")],
        "shown_mismatch": True,
    }
    matched = {"text": clean, "restored": 0, "restored_parts": 0, "unrestored": []}
    assert unmasked.json() == {"results": [mismatched] * 3 + [matched] * 2}


async def test_not_checked_past_the_budget(server):
    """A text whose loose keys are more than one call may ask its store for is answered not checked (one place over the
    whole text), and nothing in it is restored loosely: a regrouped IBAN there is left as written and answered; the next
    call, with a budget of its own, reads its text whole again."""
    _, secret = server.identities.add_key("Billing CI")
    async with _calling(server) as client:
        masked = (await _post(client, secret, "mask", {"texts": [f"IBAN {IBAN}"]})).json()["results"][0]
        [fake] = _values_of(masked["text"], masked["replacements"])
        table = f"Pay to {_grouped(fake)}.\n{TABLE}"
        past = await _post(client, secret, "unmask", {"texts": [table], "check": True})
        within = await _post(client, secret, "unmask", {"texts": [f"Pay to {_grouped(fake)}."], "check": True})
    assert past.status_code == within.status_code == 200
    not_checked = {"type": "", "class": "", "start": 0, "end": len(table), "reason": "not-checked"}
    assert past.json() == {
        "results": [
            {
                "text": table,
                "restored": 0,
                "restored_parts": 0,
                "unrestored": [not_checked, _place(table, _grouped(fake), "IBAN", "pii", "ambiguous")],
            }
        ]
    }
    assert within.json() == {
        "results": [{"text": f"Pay to {_grouped(IBAN)}.", "restored": 1, "restored_parts": 0, "unrestored": []}]
    }


async def test_the_admin_log_counts(server):
    """An unmask's entry in the administration log (apps.unmasked) counts, beside the token, the texts and the values
    restored: the texts that came with shown, the values restored loosely, the places answered, the texts not checked
    and those whose shown did not match, where the unmask was checked; one that was not counts what 0.17 counted, the
    token, the texts and the values restored. Never a text, a value or a fake."""
    key, secret = server.identities.add_key("Billing CI")
    token, reader = _token(server, key.id, "support", ["unmask"])
    async with _calling(server) as client:
        await _persons(server, key, (LAURA, ADA))
        masked = (await _post(client, secret, "mask", {"texts": [f"IBAN {IBAN}", f"call {PHONE}"]})).json()["results"]
        iban_fake, phone_fake = (_values_of(result["text"], result["replacements"])[0] for result in masked)
        texts = [
            f"Pay to {_grouped(iban_fake)}.",  # one value, restored loosely
            f"Hi Ada, we will call you at {_national(phone_fake)}.",  # two values in scope, the phone loosely
            f"Dear {ADA}, all done.",  # another item's masked text given: one value, a mismatch
            f"Hi Ada, call {_national(phone_fake)}.",  # no shown: two places
        ]
        shown = [None, f"Ticket of {ADA}: {masked[1]['text']}", masked[0]["text"], None]
        first = await _post(client, reader, "unmask", {"texts": texts, "shown": shown})
        second = await _post(client, reader, "unmask", {"texts": [TABLE], "check": True})
        unchecked = await _post(client, reader, "unmask", {"texts": [masked[0]["text"], masked[1]["text"]]})
    assert first.status_code == second.status_code == unchecked.status_code == 200
    entries = {entry.details["texts"]: entry.details for entry in server.audit.query(action="apps.unmasked")}
    assert entries == {
        2: {"token": token, "texts": 2, "restored": 2},  # not checked: the counts of 0.17
        4: {
            "token": token, "texts": 4, "restored": 4, "shown": 2, "loose": 2, "restored_parts": 1, "unrestored": 2,
            "not_checked": 0, "shown_mismatch": 1,
        },
        1: {
            "token": token, "texts": 1, "restored": 0, "shown": 0, "loose": 0, "restored_parts": 0, "unrestored": 1,
            "not_checked": 1, "shown_mismatch": 0,
        },
    }  # fmt: skip
    written = json.dumps([[entry.action, entry.details] for entry in server.audit.query()])
    for clear in (IBAN, PHONE, LAURA, ADA, iban_fake, phone_fake, _grouped(iban_fake), _national(phone_fake), *texts):
        assert clear not in written


async def test_no_text_value_fake_or_shown_in_the_servers_log(server):
    """What the server logs, at the debug level, of an unmask with shown whose texts are restored loosely and in scope,
    one whose entry does not match and one not checked: the call, and no text, value, fake or entry of shown in any
    line (design, "Security"; phase 1's Task 12, applied by plan 2's Task 13)."""
    key, secret = server.identities.add_key("Billing CI")
    with captured_logs(level="debug") as logs:
        async with _calling(server, app=server_app(server)) as client:
            await _persons(server, key, (LAURA, ADA), (MARCO, UGO))
            masked = (await _post(client, secret, "mask", {"texts": [f"IBAN {IBAN}, call {PHONE}"]})).json()
            masked = masked["results"][0]
            iban_fake, phone_fake = _values_of(masked["text"], masked["replacements"])
            texts = [
                f"Hi Ada, pay to {_grouped(iban_fake)} or call {_national(phone_fake)}.",  # in scope, restored
                f"Dear {ADA}, Ugo will call you.",  # another item's entry: a mismatch
                f"Pay to {_grouped(iban_fake)}.\n{TABLE}",  # past the budget: not checked
            ]
            shown = [f"Ticket of {ADA}: {masked['text']}", f"Ticket of {UGO}", masked["text"]]
            unmasked = await _post(client, secret, "unmask", {"texts": texts, "shown": shown})
    assert unmasked.status_code == 200
    results = unmasked.json()["results"]
    assert [result["restored"] for result in results] == [3, 1, 0]
    assert results[1]["shown_mismatch"] and results[2]["unrestored"][0]["reason"] == "not-checked"
    told = logs.getvalue()
    assert "POST /applications 200" in told  # the calls are logged...
    for clear in (
        IBAN, PHONE, LAURA, ADA, MARCO, UGO, iban_fake, phone_fake, _grouped(iban_fake), _grouped(IBAN),
        _national(phone_fake), _national(PHONE), *texts, *shown, *(result["text"] for result in results),
    ):  # fmt: skip
        assert clear not in told, clear  # ...and nothing of what they carried or answered


async def test_restored_parts_counts_each_part_restored_alone(server):
    """Each checked result says how many times a part of a person's fake came back alone (``restored_parts``), each
    place counted: a first name twice and a surname once are three, for one value (``restored`` counts values); the
    whole fake is no part. The administration log's entry sums them over the call's texts, and an unchecked unmask
    answers and logs none."""
    key, _ = server.identities.add_key("Billing CI")
    token, reader = _token(server, key.id, "support", ["unmask"])
    fake = "Ada Zanetti"  # a surname that is no ordinary word, so that it comes back alone (Task 4a)
    shown = f"Ticket of {fake}: the order is late."
    parts, whole = "Hi Ada, Zanetti wrote that the order left today. Thanks, Ada.", f"Dear {fake}, all done."
    async with _calling(server) as client:
        await _persons(server, key, (LAURA, fake))
        checked = await _post(client, reader, "unmask", {"texts": [parts, whole], "shown": [shown, shown]})
        unchecked = await _post(client, reader, "unmask", {"texts": [whole]})
    assert checked.status_code == unchecked.status_code == 200
    assert checked.json() == {
        "results": [
            {
                "text": "Hi Laura, Bianchi wrote that the order left today. Thanks, Laura.",
                "restored": 1,
                "restored_parts": 3,
                "unrestored": [],
            },
            {"text": f"Dear {LAURA}, all done.", "restored": 1, "restored_parts": 0, "unrestored": []},
        ]
    }
    assert unchecked.json() == {"results": [{"text": f"Dear {LAURA}, all done.", "restored": 1}]}
    entries = {entry.details["texts"]: entry.details for entry in server.audit.query(action="apps.unmasked")}
    assert entries[2]["restored_parts"] == 3 and entries[2]["restored"] == 2
    assert entries[1] == {"token": token, "texts": 1, "restored": 1}


def _exactly(engine, texts: list[str]) -> list[dict]:
    """In a thread: each text unmasked by ``Engine.unmask`` alone, in a call of its own, as an application read 0.17's
    unmask: its text and how many values."""
    found = []
    for text in texts:
        with engine.vault.holding():
            restored, count = engine.unmask(text)
        found.append({"text": restored, "restored": count})
    return found


async def _masked_iban(client, secret) -> str:
    """The fake the key's vault gives ``IBAN``."""
    masked = (await _post(client, secret, "mask", {"texts": [f"IBAN {IBAN}"]})).json()["results"][0]
    [fake] = _values_of(masked["text"], masked["replacements"])
    return fake


async def test_unchecked_unmask_is_main(server):
    """Review Focus 2: an unmask that sends neither shown nor check, by a key without check_every_unmask, is today's
    exact restore. For the benchmark's log lines and documents (``scripts/bench_apps.py``), masked by the key, and for an
    IBAN's fake given as it was and regrouped, the answer is ``Engine.unmask``'s byte for byte: each result its text and
    how many values, no ``unrestored``, nothing restored from another layout (the regrouped fake left as written)."""
    key, secret = server.identities.add_key("Billing CI")
    lines, documents = bench.lines(40, 11), bench.documents(2, 11)
    async with _calling(server) as client:
        masked = (await _post(client, secret, "mask", {"texts": lines, "kind": "data"})).json()["results"]
        for document in documents:
            masked += (await _post(client, secret, "mask", {"texts": [document]})).json()["results"]
        fake = await _masked_iban(client, secret)
        texts = [result["text"] for result in masked] + [f"Pay to {fake}.", f"Pay to {_grouped(fake)}."]
        unmasked = await _post(client, secret, "unmask", {"texts": texts})
        engine = (await server.spaces.runtime(key)).built.engine
        expected = await asyncio.to_thread(_exactly, engine, texts)
    assert unmasked.status_code == 200
    assert unmasked.content == JSONResponse({"results": expected}).body
    assert sum(each["restored"] for each in expected[:-2]) > 0  # the benchmark's values came back
    assert expected[-2:] == [
        {"text": f"Pay to {IBAN}.", "restored": 1},
        {"text": f"Pay to {_grouped(fake)}.", "restored": 0},
    ]


async def test_check_true_answers_unrestored(server):
    """``"check": true`` asks for the checks without shown: an IBAN's fake a model regrouped comes back as the value in
    the model's layout, a phone's left as written is answered in ``unrestored``, and a text with nothing left answers an
    empty list. ``"check": false`` is the same as no check: today's exact restore."""
    _, secret = server.identities.add_key("Billing CI")
    async with _calling(server) as client:
        masked = (await _post(client, secret, "mask", {"texts": [f"IBAN {IBAN}, call {PHONE}"]})).json()["results"][0]
        iban_fake, phone_fake = _values_of(masked["text"], masked["replacements"])
        answer = f"Pay to {_grouped(iban_fake)} and call {_national(phone_fake)} today."
        checked = await _post(client, secret, "unmask", {"texts": [answer, "Thanks, all done."], "check": True})
        unchecked = await _post(client, secret, "unmask", {"texts": [answer], "check": False})
    assert checked.status_code == unchecked.status_code == 200
    restored = answer.replace(_grouped(iban_fake), _grouped(IBAN))
    assert checked.json() == {
        "results": [
            {
                "text": restored,
                "restored": 1,
                "restored_parts": 0,
                "unrestored": [_place(restored, _national(phone_fake), "PHONE", "pii", "ambiguous")],
            },
            {"text": "Thanks, all done.", "restored": 0, "restored_parts": 0, "unrestored": []},
        ]
    }
    assert unchecked.json() == {"results": [{"text": answer, "restored": 0}]}


async def test_shown_alone_still_checks(server):
    """``shown`` asks for the checks by itself, as in 0.18.0's first form: with no check, or ``"check": false``, an
    unmask with shown is checked, its fakes in scope (a phone's fake without its country code restored), and answers
    ``unrestored``."""
    _, secret = server.identities.add_key("Billing CI")
    async with _calling(server) as client:
        masked = (await _post(client, secret, "mask", {"texts": [f"call {PHONE}"]})).json()["results"][0]
        [phone_fake] = _values_of(masked["text"], masked["replacements"])
        answer = f"We will call you at {_national(phone_fake)}."
        alone = await _post(client, secret, "unmask", {"texts": [answer], "shown": [masked["text"]]})
        false = await _post(client, secret, "unmask", {"texts": [answer], "shown": [masked["text"]], "check": False})
    restored = {
        "text": f"We will call you at {_national(PHONE)}.",
        "restored": 1,
        "restored_parts": 0,
        "unrestored": [],
    }
    assert alone.status_code == false.status_code == 200
    assert alone.json() == false.json() == {"results": [restored]}


@pytest.mark.parametrize("check", ["true", 1, 0, None, [], {}], ids=["text", "one", "zero", "null", "list", "object"])
async def test_check_must_be_a_boolean(server, check):
    """``check`` is true or false: anything else (a text, a number, null) is refused (400), in fixed words that quote
    nothing of the body, nothing restored."""
    _, secret = server.identities.add_key("Billing CI")
    async with _calling(server) as client:
        fake = await _masked_iban(client, secret)
        refused = await _post(client, secret, "unmask", {"texts": [f"Pay to {fake}."], "check": check})
    assert refused.status_code == 400
    assert refused.json() == {"error": CHECK}
    assert fake not in refused.text and IBAN not in refused.text
    assert server.audit.query(action="apps.unmasked") == []


async def test_check_every_unmask_checks_an_old_client(server):
    """A key whose administrator turned ``check_every_unmask`` on: an unmask of 0.17's shape (``{"texts": [...]}``, as
    an n8n node of version 1 or latet-client 0.1.0 sends it) is checked as if it sent ``"check": true``, its regrouped
    IBAN restored and ``unrestored`` answered, from the next call on; turned off again, it is today's exact restore."""
    key, secret = server.identities.add_key("Billing CI")
    administrator = {"x-latet-admin": server.admin.issue("first administrator")}
    async with _calling(server) as client:
        fake = await _masked_iban(client, secret)
        body = {"texts": [f"Pay to {_grouped(fake)}."]}
        before = await _post(client, secret, "unmask", body)
        on = await client.patch(
            f"{ADMIN}/identities/{key.id}", json={"check_every_unmask": True}, headers=administrator
        )
        during = await _post(client, secret, "unmask", body)
        off = await client.patch(
            f"{ADMIN}/identities/{key.id}", json={"check_every_unmask": False}, headers=administrator
        )
        after = await _post(client, secret, "unmask", body)
    assert on.status_code == off.status_code == 200
    assert on.json()["identity"]["check_every_unmask"] is True and off.json()["identity"]["check_every_unmask"] is False
    assert before.json() == after.json() == {"results": [{"text": f"Pay to {_grouped(fake)}.", "restored": 0}]}
    assert during.json() == {
        "results": [{"text": f"Pay to {_grouped(IBAN)}.", "restored": 1, "restored_parts": 0, "unrestored": []}]
    }


async def test_check_every_unmask_is_an_administrators_setting_of_a_key(server):
    """``check_every_unmask``, an API key's own setting (false for a new key), is shown with the key and changed by an
    administrator (``PATCH identities/<id>``), true or false; each change is in the administration log
    (``key.updated``, with the setting); a person has none (409), and anything but true or false is refused (400)."""
    key, _ = server.identities.add_key("Billing CI")
    person, _ = server.identities.add_person("Daniel Okafor")
    administrator = {"x-latet-admin": server.admin.issue("first administrator")}
    async with _calling(server) as client:
        made = await client.get(f"{ADMIN}/identities/{key.id}", headers=administrator)
        wrong = await client.patch(
            f"{ADMIN}/identities/{key.id}", json={"check_every_unmask": "yes"}, headers=administrator
        )
        theirs = await client.patch(
            f"{ADMIN}/identities/{person.id}", json={"check_every_unmask": True}, headers=administrator
        )
        on = await client.patch(
            f"{ADMIN}/identities/{key.id}", json={"check_every_unmask": True}, headers=administrator
        )
        listed = await client.get(f"{ADMIN}/identities?kind=key", headers=administrator)
    assert made.json()["identity"]["check_every_unmask"] is False
    assert wrong.status_code == 400 and wrong.json() == {"error": "check_every_unmask is true or false"}
    assert theirs.status_code == 409 and "API key" in theirs.json()["error"]
    assert on.status_code == 200 and on.json()["identity"]["check_every_unmask"] is True
    assert [identity["check_every_unmask"] for identity in listed.json()["identities"]] == [True]
    assert server.identities.current(key.id).check_every_unmask is True
    assert server.identities.current(person.id).check_every_unmask is False
    [entry] = server.audit.query(action="key.updated")
    assert entry.target == key.id
    assert entry.details == {"fields": ["check_every_unmask"], "check_every_unmask": True, "status": 200}


async def test_a_checked_unmask_asks_values_only_for_the_runs_a_fake_claims(server, monkeypatch):
    """A checked unmask asks its store for the values a run holds (``Masker.known_in``: a run that holds a value the
    vault knows is left as written) only for the runs of its texts a fake's loose key claims, never for every word of
    its texts; a reply with no such run asks none, and an unchecked unmask asks no value at all."""
    _, secret = server.identities.add_key("Billing CI")
    asked: list[tuple[object, list[str]]] = []
    bounded = PgVaultStore.bounded_words

    def bounded_words(store, roles, found, budget):
        asked.append((roles, list(found)))
        return bounded(store, roles, found, budget)

    monkeypatch.setattr(PgVaultStore, "bounded_words", bounded_words)
    async with _calling(server) as client:
        fake = await _masked_iban(client, secret)
        answer, plain = f"Pay to {_grouped(fake)} today, said Rossana.", "Thanks, everything is settled now."
        asked.clear()
        checked = await _post(client, secret, "unmask", {"texts": [answer, plain], "check": True})
        values_checked = [word for roles, words in asked if roles == "original" for word in words]
        asked.clear()
        nothing = await _post(client, secret, "unmask", {"texts": [plain], "check": True})
        values_nothing = [word for roles, words in asked if roles == "original" for word in words]
        asked.clear()
        unchecked = await _post(client, secret, "unmask", {"texts": [answer, plain]})
        values_unchecked = [word for roles, words in asked if roles == "original" for word in words]
    assert checked.status_code == nothing.status_code == unchecked.status_code == 200
    assert checked.json()["results"][0]["text"] == answer.replace(_grouped(fake), _grouped(IBAN))
    plain_words, windows = words_and_windows(_grouped(fake), dotted=True, interior=lambda _count: True)
    assert values_checked and set(values_checked) <= plain_words | windows  # the regrouped run's words alone
    assert values_nothing == [] and values_unchecked == []
