"""``unmask`` with ``shown``, the masked text the model was given for each text, and what it answers beside the text:
``unrestored``, the places where a fake of the API key's vault may still be, and ``shown_mismatch``. ``shown`` is one
text for every text of the call or one entry for each, and an entry always goes in the call of its text; with none, the
body has no ``shown`` at all (the server refuses a null one). An older server, which answers no ``unrestored``, gives
``None``, not an empty list."""

from __future__ import annotations

import json

import httpx
import pytest

from latet_client import LatetError, UnmaskResult, Unrestored
from latet_stand_in import Fake, holds

MAIL, ANNA = "mario.rossi@acme.it", "anna.verdi@acme.it"
FAKE, OTHER = "person1@masked.test", "person2@masked.test"  # their fakes in the stand-in's vault
LONE = "e\udc80 a prompt read with surrogateescape"  # a lone surrogate: UTF-8 cannot write it
WRONG = "shown is a str, or (for a sequence of texts) a sequence of str or None as long as texts"


def _vault(fake: Fake) -> None:
    fake.fakes.update({MAIL: FAKE, ANNA: OTHER})


def _compact(body: dict) -> bytes:
    return json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode()


def test_every_unmask_sends_check(fake: Fake) -> None:
    """latet-client 0.2.0 asks for the checks in every unmask (``"check": true``), with shown or without, in every call
    of a long list, counted in each call's bytes; scan, mask and forget never send it."""
    _vault(fake)
    with fake.client(max_texts=2) as client:
        client.unmask("Done.")
        client.unmask(["one", "two", "three"], shown=["prompt", None, ""])
        client.scan("hello")
        client.mask("hello", kind="data")
        client.forget(MAIL)
    unmasks = [call for call in fake.calls if call.operation == "unmask"]
    assert [call.body for call in unmasks] == [
        {"texts": ["Done."], "check": True},
        {"texts": ["one", "two"], "shown": ["prompt", None], "check": True},
        {"texts": ["three"], "shown": [""], "check": True},
    ]
    assert all(call.content.endswith(b',"check":true}') for call in unmasks)  # compact, as its bytes were counted
    assert all("check" not in call.body for call in fake.calls if call.operation != "unmask")


async def test_every_async_unmask_sends_check(fake: Fake) -> None:
    async with fake.aclient() as client:
        await client.unmask(["one", "two"])
        await client.unmask("Done.", shown="prompt")
    assert [call.body for call in fake.calls] == [
        {"texts": ["one", "two"], "check": True},
        {"texts": ["Done."], "shown": ["prompt"], "check": True},
    ]


def test_unmask_sends_shown(fake: Fake) -> None:
    _vault(fake)
    prompt = f"Ticket of {FAKE}: was the refund paid?"
    with fake.client() as client:
        client.unmask("Done.")
        client.unmask("Done.", shown=prompt)
        client.unmask(["one", "two"], shown=prompt)  # one shown for every text
        client.unmask(["one", "two", "three"], shown=[prompt, None, ""])
        client.unmask(("one", "two"), shown=iter([None, prompt]))  # type: ignore[arg-type]  # any iterable, as texts
    bodies = [call.body for call in fake.calls]
    assert bodies == [
        {"texts": ["Done."], "check": True},  # no shown: the key left out, never null
        {"texts": ["Done."], "shown": [prompt], "check": True},
        {"texts": ["one", "two"], "shown": [prompt, prompt], "check": True},
        {"texts": ["one", "two", "three"], "shown": [prompt, None, ""], "check": True},
        {"texts": ["one", "two"], "shown": [None, prompt], "check": True},
    ]
    assert [call.content for call in fake.calls] == [_compact(body) for body in bodies]


def test_a_text_and_its_shown_entry_are_in_one_call(fake: Fake) -> None:
    texts = [f"answer {n}" for n in range(7)]
    shown = [f"prompt {n} " + "é" * (60 * n) for n in range(7)]  # two bytes a letter in UTF-8
    with fake.client(max_texts=3) as client:
        client.unmask(texts, shown=shown)
    assert [call.body for call in fake.calls] == [
        {"texts": texts[0:3], "shown": shown[0:3], "check": True},
        {"texts": texts[3:6], "shown": shown[3:6], "check": True},
        {"texts": texts[6:], "shown": shown[6:], "check": True},
    ]

    fake.calls.clear()
    with fake.client(max_bytes=1000) as client:
        results = client.unmask(texts, shown=shown)
    assert len(results) == 7 and len(fake.calls) > 1
    assert all(len(call.content) <= 1000 for call in fake.calls)  # an entry's bytes count with its text's
    assert all(len(call.body["texts"]) == len(call.body["shown"]) for call in fake.calls)
    sent = [pair for call in fake.calls for pair in zip(call.body["texts"], call.body["shown"], strict=True)]
    assert sent == list(zip(texts, shown, strict=True))

    fake.calls.clear()
    with fake.client(max_bytes=1000) as client:
        client.unmask(["a", "b", "c"], shown=["small", "x" * 3000, "small"])
    assert [call.body for call in fake.calls] == [
        {"texts": ["a"], "shown": ["small"], "check": True},
        {"texts": ["b"], "shown": ["x" * 3000], "check": True},  # past max_bytes with its entry: alone
        {"texts": ["c"], "shown": ["small"], "check": True},
    ]


def test_a_call_with_shown_is_as_large_as_max_bytes_allows(fake: Fake) -> None:
    texts, shown = ["answer one", "answer two", "answer three"], ["prompt é", None, "prompt three"]
    whole = _compact({"texts": texts, "shown": shown, "check": True})
    with fake.client(max_bytes=len(whole)) as client:
        client.unmask(texts, shown=shown)
    assert [call.content for call in fake.calls] == [whole]  # exactly max_bytes: one call
    fake.calls.clear()
    with fake.client(max_bytes=len(whole) - 1) as client:
        client.unmask(texts, shown=shown)
    assert [call.body for call in fake.calls] == [
        {"texts": texts[:2], "shown": shown[:2], "check": True},
        {"texts": texts[2:], "shown": shown[2:], "check": True},
    ]
    assert all(len(call.content) < len(whole) for call in fake.calls)


def test_one_shown_for_a_long_list_is_sent_with_each_call(fake: Fake) -> None:
    texts = [f"line {n}" for n in range(2500)]
    with fake.client() as client:
        results = client.unmask(texts, shown="the masked prompt")
    assert [r.text for r in results] == texts
    assert [len(call.body["texts"]) for call in fake.calls] == [1000, 1000, 500]
    assert all(call.body["shown"] == ["the masked prompt"] * len(call.body["texts"]) for call in fake.calls)


def test_unmask_reads_unrestored(fake: Fake) -> None:
    _vault(fake)
    answer = f"Write to {FAKE.upper()} and {OTHER}."  # the first fake in another layout
    start = len("Write to ")
    with fake.client() as client:
        alone = client.unmask(answer)
        scoped = client.unmask(answer, shown=f"Tickets of {FAKE} and {OTHER}")
        mismatched, matched = client.unmask([answer, "Nothing here."], shown=[f"Ticket of {FAKE}", ""])
    left = Unrestored(type="EMAIL", entity_class="pii", start=start, end=start + len(FAKE), reason="ambiguous")
    assert alone == UnmaskResult(
        text=f"Write to {FAKE.upper()} and {ANNA}.",
        restored=1,
        unrestored=[left],
        shown_mismatch=False,
        restored_parts=0,
    )
    assert alone.text[left.start : left.end] == FAKE.upper()  # its place, in the text answered
    assert scoped == UnmaskResult(
        text=f"Write to {MAIL.upper()} and {ANNA}.", restored=2, unrestored=[], shown_mismatch=False, restored_parts=0
    )
    # The answer holds a fake its entry does not: the server says so, and checks the text as without shown.
    assert mismatched == UnmaskResult(
        text=alone.text, restored=1, unrestored=[left], shown_mismatch=True, restored_parts=0
    )
    assert matched == UnmaskResult(
        text="Nothing here.", restored=0, unrestored=[], shown_mismatch=False, restored_parts=0
    )


def test_unmask_reads_restored_parts(fake: Fake) -> None:
    """``restored_parts``: how many times a part of a person's fake came back alone, each place counted (a first name
    twice is two, for one value in ``restored``), read from every checked result; ``None`` from a server that does not
    answer it, as from one before Latet 0.18.0, and the field comes last, so that ``UnmaskResult(text, restored,
    unrestored, shown_mismatch)`` still builds."""
    items = [
        {"text": "Hi Laura, thanks Laura.", "restored": 1, "restored_parts": 2, "unrestored": []},
        {"text": "Dear Laura Bianchi.", "restored": 1, "restored_parts": 0, "unrestored": []},
        {"text": "Done.", "restored": 0},
    ]
    fake.scripted = [httpx.Response(200, json={"results": items})]
    with fake.client() as client:
        parts, whole, older = client.unmask(["a", "b", "c"])
    assert (parts.restored, parts.restored_parts) == (1, 2)
    assert whole.restored_parts == 0 and older.restored_parts is None
    assert [f for f in UnmaskResult.__dataclass_fields__] == [
        "text", "restored", "unrestored", "shown_mismatch", "restored_parts",
    ]  # fmt: skip
    assert UnmaskResult("Done.", 0, None, False) == older


def test_unrestored_reads_the_class_as_finding_does(fake: Fake) -> None:
    """One JSON key, one name in the package: ``class`` is ``entity_class`` in ``Unrestored`` as in ``Finding``."""
    from latet_client import Finding

    assert [f for f in Unrestored.__dataclass_fields__] == ["type", "entity_class", "start", "end", "reason"]
    assert "entity_class" in Finding.__dataclass_fields__


def test_a_not_checked_place_has_no_type_or_class(fake: Fake) -> None:
    """A text that could not be read whole is answered with one place over all of it, whose type and class are empty
    (the server knows of no value there): read as they are, not refused."""
    item = {
        "text": "a long table",
        "restored": 0,
        "unrestored": [{"type": "", "class": "", "start": 0, "end": 12, "reason": "not-checked"}],
    }
    fake.scripted = [httpx.Response(200, json={"results": [item]})]
    with fake.client() as client:
        found = client.unmask("a long table")
    assert found.unrestored == [Unrestored(type="", entity_class="", start=0, end=12, reason="not-checked")]


def test_shown_is_keyword_only(fake: Fake) -> None:
    """``unmask(answer, prompt)`` and ``unmask(prompt, answer)`` would both be read, and the second would give the
    prompt back restored as if it were the answer: ``shown`` is named or not given."""
    with fake.client() as client, pytest.raises(TypeError):
        client.unmask("a", "b")  # type: ignore[misc]
    with fake.client() as client, pytest.raises(TypeError):
        client.unmask(["a"], ["b"])  # type: ignore[misc]
    assert fake.calls == []


async def test_shown_is_keyword_only_for_the_async_client_too(fake: Fake) -> None:
    async with fake.aclient() as client:
        with pytest.raises(TypeError):
            await client.unmask("a", "b")  # type: ignore[misc]
    assert fake.calls == []


def test_an_older_server_gives_none(fake: Fake) -> None:
    """A server before 0.18.0 answers an unmask with its text and count alone: no check was made, which ``None`` says
    (an empty list would say that the whole text was checked and nothing found)."""
    answer = {"results": [{"text": "a", "restored": 0}, {"text": "b", "restored": 1}]}
    fake.scripted = [httpx.Response(200, json=answer)]
    with fake.client() as client:
        results = client.unmask(["a", "b"], shown=["x", None])
    assert results == [
        UnmaskResult(text="a", restored=0, unrestored=None, shown_mismatch=False, restored_parts=None),
        UnmaskResult(text="b", restored=1, unrestored=None, shown_mismatch=False, restored_parts=None),
    ]
    assert UnmaskResult("a", 0) == results[0]  # the fields it gained have defaults


@pytest.mark.parametrize(
    "item",
    [
        {"text": "a", "restored": 0, "unrestored": "none"},
        {"text": "a", "restored": 0, "unrestored": None},
        {"text": "a", "restored": 0, "unrestored": [{"type": "EMAIL", "class": "pii", "start": 0, "end": 1}]},
        {"text": "a", "restored": 0, "unrestored": [{"type": "EMAIL", "start": 0, "end": 1, "reason": "ambiguous"}]},
        {
            "text": "a",
            "restored": 0,
            "unrestored": [{"type": "EMAIL", "class": "pii", "start": "0", "end": 1, "reason": "digits"}],
        },
        {
            "text": "a",
            "restored": 0,
            "unrestored": [{"type": "EMAIL", "class": "pii", "start": True, "end": 1, "reason": "digits"}],
        },
        {"text": "a", "restored": 0, "unrestored": ["EMAIL"]},
        {"text": "a", "restored": 0, "unrestored": [], "shown_mismatch": "yes"},
        {"text": "a", "restored": 0, "unrestored": [], "shown_mismatch": 1},
        {"text": "a", "restored": 0, "restored_parts": "1", "unrestored": []},
        {"text": "a", "restored": 0, "restored_parts": True, "unrestored": []},
        {"text": "a", "restored": 0, "restored_parts": None, "unrestored": []},
        {"text": "a", "restored": 0, "restored_parts": 1.0, "unrestored": []},
    ],
)
def test_an_unmask_answer_that_is_not_the_servers_is_an_error(fake: Fake, item: dict) -> None:
    fake.scripted = [httpx.Response(200, json={"results": [item]})]
    with fake.client() as client, pytest.raises(LatetError) as raised:
        client.unmask("a")
    assert raised.value.status == 200


@pytest.mark.parametrize(
    "shown",
    [
        ["one"],
        ["one", "two", "three"],
        [],
        ["one", 3],
        [b"bytes", None],
        3,
        b"ab",
        object(),
        {"one": "x", "two": "y"},
        {"one", "two"},
        frozenset({"one", "two"}),
    ],
    ids=[
        "short",
        "long",
        "empty",
        "a-number",
        "bytes-inside",
        "number",
        "bytes",
        "object",
        "mapping",
        "set",
        "frozenset",
    ],
)
def test_shown_must_match_texts(fake: Fake, shown: object) -> None:
    with fake.client() as client, pytest.raises(TypeError) as raised:
        client.unmask(["a", "b"], shown=shown)  # type: ignore[call-overload]
    assert str(raised.value) == WRONG
    for one_text in (["one"], ["one", "two"], ("one",)):  # one text, one result: shown is one text too
        with fake.client() as client, pytest.raises(TypeError) as raised:
            client.unmask("a", shown=one_text)  # type: ignore[call-overload]
        assert str(raised.value) == WRONG
    assert fake.calls == []  # nothing sent


def test_a_shown_that_cannot_be_written_stops_the_call_before_anything_is_sent(fake: Fake) -> None:
    with fake.client(max_texts=1) as client:
        with pytest.raises(ValueError, match=r"^shown entry 2 cannot be written") as entry:
            client.unmask(["a", "b", "c"], shown=["fine", None, LONE])
        with pytest.raises(ValueError, match=r"^shown cannot be written") as whole:
            client.unmask(["a", "b"], shown=LONE)
    assert fake.calls == []  # not the batches before it either
    for raised in (entry, whole):
        assert raised.value.__cause__ is None and raised.value.__context__ is None
        assert not holds(raised.value, "prompt read") and "\udc80" not in str(raised.value)


async def test_the_async_client_sends_shown_and_reads_unrestored(fake: Fake) -> None:
    _vault(fake)
    answer = f"Write to {FAKE.upper()}."
    async with fake.aclient(max_texts=1) as client:
        alone = await client.unmask(answer)
        scoped = await client.unmask([answer, answer], shown=[f"Ticket of {FAKE}", None])
        with pytest.raises(TypeError, match=r"^shown is a str"):
            await client.unmask([answer], shown=[None, None])
    assert [call.body for call in fake.calls] == [
        {"texts": [answer], "check": True},
        {"texts": [answer], "shown": [f"Ticket of {FAKE}"], "check": True},
        {"texts": [answer], "shown": [None], "check": True},
    ]
    assert alone.unrestored == [Unrestored("EMAIL", "pii", 9, 9 + len(FAKE), "ambiguous")]
    assert [r.text for r in scoped] == [f"Write to {MAIL.upper()}.", answer]
    assert scoped[0].unrestored == [] and scoped[1].unrestored == alone.unrestored
