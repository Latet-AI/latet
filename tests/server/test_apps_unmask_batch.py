"""The applications API's unmask of a batch of texts (Task 11b, Rulings R27 and R30): a call reads every text's loose
keys within one budget, so a text is checked by itself. The windows asked are those that hold a digit (a loose key
holds one), the texts read whole before the call's share runs out stay checked, and each text is read with its own
entry of ``shown``, so that a cut never leaves an earlier text's entry unread. An n8n workflow's batch of ordinary
replies is checked whole: 100 texts alone, the node's default for a version 2 Unmask (100 items with their masked
prompts), and a call of 1,000 replies, alone or with their prompts, the figure the documentation gives."""

import random
from collections.abc import Callable

import pytest

from latet.engine import stored

from .test_apps_api import IBAN, _calling, _post, _values_of
from .test_apps_unmask_guard import TABLE, _grouped

pytestmark = pytest.mark.server

# An ordinary reply of 115 words (Task 11b's measurement): an amount, a date, a reference and an IBAN in its prose.
REPLY = (
    "Dear customer, thank you for your message about the invoice for October. We have checked your account and the "
    "payment of 120 euros was received on 14 November. The remaining balance will be charged to the card you gave us, "
    "and you will receive a confirmation by email within two working days. If you would like to change the payment "
    "method, please reply to this message or call our office between nine and five. Your reference number is {ref} "
    "and the transfer was sent to {iban}. Kind regards, the billing team of the company, who wish you a pleasant week "
    "and remain available for any further question."
)


# The masked prompt a model was given for such a reply, as an n8n workflow builds it: the same instructions for every
# item, then the customer's message (about as long as the reply), with the fake of the customer's IBAN as it was given.
INSTRUCTIONS = (
    "You are the billing assistant of the company. Answer the customer message below in English, politely, in at most "
    "150 words. Quote reference numbers, amounts, dates and bank details exactly as the customer wrote them, and never "
    "invent a payment that is not in the message. If the customer asks for a refund over 500 euros, say that the "
    "billing team will call back within 2 working days. Sign as the billing team."
)
MESSAGE = (
    "Hello, I am writing about the invoice for October that I received last week. I paid 120 euros on 14 November by "
    "bank transfer from my account {iban} and the payment still appears as open in your portal. My reference number "
    "is {ref}. Could you please check whether the transfer arrived and update the balance? I would also like to know "
    "if the remaining amount will be charged to my card, or if I should send another transfer before the end of the "
    "month. I am available by phone in the mornings, or you can answer by email. Thank you in advance for your help, "
    "and kind regards from a long-time customer."
)


def _iban(rng: random.Random) -> str:
    """A valid Italian IBAN (its check digits computed), drawn from ``rng``."""
    bban = "X" + "".join(rng.choice("0123456789") for _ in range(22))
    check = 98 - int("".join(str(int(c, 36)) for c in bban + "IT00")) % 97
    return f"IT{check:02d}{bban}"


def _vocabulary(rng: random.Random) -> list[str]:
    """600 words that the replies of a batch share, made of letters drawn from ``rng``."""
    return ["".join(rng.choice("abcdefghilmnoprstuv") for _ in range(rng.randrange(3, 10))) for _ in range(600)]


def _differing(rng: random.Random, template: str, vocabulary: list[str]) -> str:
    """``template`` with half its words drawn from ``vocabulary``, but its numbers and its `{fields}`: prose of its own."""
    return " ".join(
        word if "{" in word or any(c.isdigit() for c in word) or rng.random() < 0.5 else rng.choice(vocabulary)
        for word in template.split(" ")
    )


def _group(rng: random.Random, fake: str) -> str:
    """Four digits of a reference, drawn from ``rng``, but never the last four of ``fake``: with ``fake`` in scope (its
    prompt as ``shown``), a number of the restored text equal to them is a place the guard answers (``digits``: `card
    ending in 4821`), as designed, which a test of a clean batch must not meet by chance (about one run in 50). Moved
    off them without drawing again, so that the texts after it are drawn the same whatever the fakes are."""
    group = f"{rng.randrange(1000, 10000)}"
    return group if group != fake[-4:] else f"{(int(group) + 1) % 10000:04d}"


def _replies(rng: random.Random, fakes: list[str], vocabulary: list[str]) -> tuple[list[str], list[str], list[str]]:
    """One reply for each fake, the prose of each its own (``_differing``), with a reference of its own (``_group``)
    and the fake; every tenth fake regrouped (in groups of four, or of three with dashes). Each reply, the fake as it
    is written in it, and its reference."""
    texts: list[str] = []
    written: list[str] = []
    references: list[str] = []
    for n, given in enumerate(fakes):
        words = _differing(rng, REPLY, vocabulary)
        fake = given
        if n % 20 == 0:
            fake = _grouped(given)
        elif n % 20 == 10:
            fake = "-".join(given[at : at + 3] for at in range(0, len(given), 3))
        reference = f"AB {_group(rng, given)} {_group(rng, given)}"
        texts.append(words.format(ref=reference, iban=fake))
        written.append(fake)
        references.append(reference)
    return texts, written, references


def _prompts(
    rng: random.Random, fakes: list[str], references: list[str], vocabulary: list[str], *, shared: bool = True
) -> list[str]:
    """The masked prompt of each reply (its entry of ``shown``): the instructions, the same for every item (``shared``)
    or each item's own (``_differing``, a harder case: none of their keys asked once for all), then the customer's
    message, its prose its own, with the reply's reference and the fake as it was given."""
    prompts: list[str] = []
    for fake, reference in zip(fakes, references, strict=True):
        instructions = INSTRUCTIONS if shared else _differing(rng, INSTRUCTIONS, vocabulary)
        message = _differing(rng, MESSAGE, vocabulary).format(ref=reference, iban=fake)
        prompts.append(f"{instructions}\n\nCustomer message:\n{message}")
    return prompts


def _laid_out(value: str, like: str) -> str:
    """``value`` (an IBAN, compact) in the layout of ``like`` (its fake as a model wrote it): its separators kept."""
    out, at = [], 0
    for c in like:
        if c.isalnum():
            out.append(value[at])
            at += 1
        else:
            out.append(c)
    return "".join(out)


async def test_a_batch_of_ordinary_replies_is_checked(server):
    """One checked call of 100 ordinary replies, each its own prose, reference and IBAN (a fake the key's vault holds, in
    PostgreSQL), every tenth regrouped: every text is checked (no `not-checked` place), and every fake comes back, the
    regrouped ones in the model's layout. On the release before, the call's share of loose keys ran out at about the
    44th reply, and every text of the call was answered not checked."""
    rng = random.Random(27)
    ibans = [_iban(rng) for _ in range(100)]
    _, secret = server.identities.add_key("Billing CI")
    async with _calling(server) as client:
        masked = (await _post(client, secret, "mask", {"texts": [f"IBAN {iban}" for iban in ibans]})).json()["results"]
        fakes = [_values_of(result["text"], result["replacements"])[0] for result in masked]
        texts, written, _ = _replies(rng, fakes, _vocabulary(rng))
        unmasked = await _post(client, secret, "unmask", {"texts": texts, "check": True})
    assert unmasked.status_code == 200
    results = unmasked.json()["results"]
    expected = [
        {"text": text.replace(fake, _laid_out(iban, fake)), "restored": 1, "restored_parts": 0, "unrestored": []}
        for text, fake, iban in zip(texts, written, ibans, strict=True)
    ]
    assert [r for r in results if r["unrestored"]] == []
    assert results == expected
    assert sum(fake != f for fake, f in zip(written, fakes, strict=True)) == 10  # ten regrouped, all restored


async def _default_case(server, before_unmask: Callable[[], None] = lambda: None) -> None:
    """The n8n node's default for a version 2 Unmask (Batch Size not set: 100 items a call), each item with its Masked
    Text: 100 ordinary replies each with its prompt as ``shown`` (the same instructions for every item, then the
    customer's message, as long as the reply, holding the fake the reply regroups), sent in one unmask. Every text is
    checked, every fake comes back, none says shown_mismatch. Nothing in it is left to chance that could give a place:
    no reference group is the last digits of its item's fake (``_group``), the replies and prompts are drawn from a
    fixed seed, and the fakes, which each key draws its own, only stand where the IBANs stand."""
    rng = random.Random(27)
    ibans = [_iban(rng) for _ in range(100)]
    _, secret = server.identities.add_key("Billing CI")
    async with _calling(server) as client:
        masked = (await _post(client, secret, "mask", {"texts": [f"IBAN {iban}" for iban in ibans]})).json()["results"]
        fakes = [_values_of(result["text"], result["replacements"])[0] for result in masked]
        vocabulary = _vocabulary(rng)
        texts, written, references = _replies(rng, fakes, vocabulary)
        shown = _prompts(rng, fakes, references, vocabulary)
        before_unmask()
        unmasked = await _post(client, secret, "unmask", {"texts": texts, "shown": shown})
    assert unmasked.status_code == 200
    results = unmasked.json()["results"]
    assert [(n, r) for n, r in enumerate(results) if r["unrestored"] or r.get("shown_mismatch")] == []
    assert results == [
        {"text": text.replace(fake, _laid_out(iban, fake)), "restored": 1, "restored_parts": 0, "unrestored": []}
        for text, fake, iban in zip(texts, written, ibans, strict=True)
    ]
    assert len(set(shown)) == 100 and all(prompt.startswith(INSTRUCTIONS) for prompt in shown)


async def test_the_n8n_default_with_masked_texts_is_checked(server):
    """A text and its entry count together in the call's share: 100 items with their Masked Text are checked whole
    (``_default_case``); a call of 1,000 is too (below), so the default leaves room."""
    await _default_case(server)


@pytest.mark.parametrize("prompts", ["none", "shared", "own"])
async def test_a_call_of_a_thousand_ordinary_replies_is_checked_whole(server, prompts):
    """The documentation's figure (applications, n8n, the SDK's README, the OpenAPI description): a call of 1,000
    ordinary replies, each its own prose, reference and IBAN (a fake of the key's vault, every tenth regrouped), is
    checked whole, sent alone with ``"check": true``, or each with its prompt as ``shown``, the prompts' instructions
    the same for every reply (``shared``) or each reply's own (``own``): no text is not-checked, no place is
    answered, and every fake comes back, the regrouped ones in the model's layout."""
    rng = random.Random(27)
    ibans = [_iban(rng) for _ in range(1000)]
    _, secret = server.identities.add_key("Billing CI")
    async with _calling(server) as client:
        fakes: list[str] = []
        for at in range(0, len(ibans), 100):
            texts = [f"IBAN {iban}" for iban in ibans[at : at + 100]]
            masked = (await _post(client, secret, "mask", {"texts": texts})).json()["results"]
            fakes += [_values_of(result["text"], result["replacements"])[0] for result in masked]
        vocabulary = _vocabulary(rng)
        texts, written, references = _replies(rng, fakes, vocabulary)
        body: dict[str, object] = {"texts": texts, "check": True}
        if prompts != "none":
            body["shown"] = _prompts(rng, fakes, references, vocabulary, shared=prompts == "shared")
        unmasked = await _post(client, secret, "unmask", body)
    assert unmasked.status_code == 200
    results = unmasked.json()["results"]
    assert [(n, r["unrestored"]) for n, r in enumerate(results) if r["unrestored"] or r.get("shown_mismatch")] == []
    assert results == [
        {"text": text.replace(fake, _laid_out(iban, fake)), "restored": 1, "restored_parts": 0, "unrestored": []}
        for text, fake, iban in zip(texts, written, ibans, strict=True)
    ]


async def test_a_retry_after_a_refresh_checks_the_default_case_whole(server, monkeypatch):
    """Ruling R31: the store changed during the call (another call of the key kept a value, the space's index caught
    up), so that ``_unmask``'s refresh after its first attempt revokes what it read and a second attempt runs. That
    attempt reads as a call of its own, with a budget of its own: the default case still comes back checked whole. With
    the first attempt's budget counted on, the second ran out after about a third of the items, the rest not checked."""
    refresh = stored.StoredVault.refresh
    armed: list[bool] = []
    forced: list[int] = []

    def changed_meanwhile(self, *args, **kwargs):
        call = self._call()
        # Within the unmask's call (the outermost refresh of ``holding`` runs before the call is), once its first
        # attempt asked fakes for its texts: the retry's refresh.
        if armed and not forced and call is not None and call.loose_wanted:
            forced.append(call.lookup.words)
            self._observed_store = object()  # a commit elsewhere since the call began
        return refresh(self, *args, **kwargs)

    monkeypatch.setattr(stored.StoredVault, "refresh", changed_meanwhile)
    await _default_case(server, before_unmask=lambda: armed.append(True))
    assert len(forced) == 1 and forced[0] > 0  # once, after the first attempt's reads


async def test_a_cut_among_the_texts_keeps_the_earlier_texts_and_their_entries_covered(server):
    """Each text is read with its own entry of ``shown`` right after it (``_unmask``): the call's share running out at a
    table of numbers leaves the text before it checked with its entry (its regrouped IBAN restored, in scope), and
    answers the table and the text after it not checked, that one's fake left as written. Read the texts first and the
    entries after them, the cut would have left the first text's entry unread, and every text with one not checked."""
    _, secret = server.identities.add_key("Billing CI")
    async with _calling(server) as client:
        masked = (await _post(client, secret, "mask", {"texts": [f"IBAN {IBAN}"]})).json()["results"][0]
        [fake] = _values_of(masked["text"], masked["replacements"])
        first, last = f"Pay to {_grouped(fake)}.", f"Again, pay to {_grouped(fake)}."
        shown = [masked["text"], f"Table for {masked['text']}", f"Again: {masked['text']}"]
        unmasked = await _post(client, secret, "unmask", {"texts": [first, TABLE, last], "shown": shown})
    assert unmasked.status_code == 200
    checked, table, after = unmasked.json()["results"]
    assert checked == {"text": f"Pay to {_grouped(IBAN)}.", "restored": 1, "restored_parts": 0, "unrestored": []}
    assert table["unrestored"][0] == {"type": "", "class": "", "start": 0, "end": len(TABLE), "reason": "not-checked"}
    start = last.index(_grouped(fake))
    assert after == {
        "text": last,
        "restored": 0,
        "restored_parts": 0,
        "unrestored": [
            {"type": "", "class": "", "start": 0, "end": len(last), "reason": "not-checked"},
            {"type": "IBAN", "class": "pii", "start": start, "end": start + len(_grouped(fake)), "reason": "ambiguous"},
        ],
    }
