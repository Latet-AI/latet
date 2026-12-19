"""The coverage matrix (notes/leftover-fakes-design.md, "Revision of 2026-12-09", item 22; plan 2's Task 13): each way a
model rewrites a fake (the architect's coverage table, ``.superpowers/sdd/leftover-fakes-plan/architect-review.md``
section 1, with the numbers and codes of strict data mode), on each path a fake comes back by, against what that path
does with it: restores it (``R``), reports it (its reason), both, or does not see it (``-``).

The paths: the applications API's unmask with neither ``shown`` nor ``check`` (today's exact restore, ``api``), with
``"check": true`` and no ``shown`` (``api check``), with ``shown`` (``api shown``), and through the Python client
(``latet-client``, which always checks, ``sdk shown``), each on a Latet server with PostgreSQL; and a conversation's,
through the local gateway's mediator: the model's text streamed (``stream``) and a tool call's arguments in the same
answer (``tool call``); the Claude Code plugin's bridge restoring the model's text (``plugin``) and a tool call's input
(``plugin tool``). Each rewrite is tried in a vault of its own: a customer's person, e-mail address, IBAN, phone, card
and city, and an invoice's code and amount (strict data mode's `DATA`), each the model was shown as its fake.

``MATRIX`` below is the table: the documentation's table of what comes back, what is reported and what is not detected
is checked against it (Task 14), and ``tests/data/coverage-matrix.md`` is its rendering, kept equal to it by a test
(``LATET_WRITE_COVERAGE_MATRIX=1`` writes it again). A cell that differs from what the design says is marked in
``DEFECTS`` with the defect it shows (an expected failure, strict).

Two tables more for 0.19.0 (notes/tool-numbers-design.md, Task 16), rendered after it: a value given back (marked) in
each kind of text of a request, hidden or left as written by the last step of masking (``MARKED``, section 4), and a
fake the model wrote as a JSON number of a call, put back or reported on each protocol, streamed and whole, and through
the plugin's tool input (``NUMBERS``, section 6's table and a refund)."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
import redis
from latet_client import AsyncLatet
from psycopg import sql

from latet.bridge.api import Bridge
from latet.bridge.apps import APPS_API
from latet.config import Config, IdentityConfig, Profile, ProjectEntry
from latet.engine.build import build
from latet.engine.loose import loose_key
from latet.engine.masker import MaskReport
from latet.engine.types import EntityClass, SlotKind
from latet.engine.vault import Entity, Vault
from latet.gateway.mediate import Mediator
from latet.protocols.rewrite import leftover_counts
from latet.server.app import create_server_app
from latet.server.bus import redis_url

from ..conftest import ROOT_KEY
from ..owned import owned
from ..server.support import DATABASE, URL, VALKEY, close_test_server, listening, open_test_server
from ..unit.test_call_numbers_answer import ROWS as SECTION_6
from ..unit.test_call_numbers_answer import SHOWN as SECTION_6_SHOWN
from ..unit.test_call_numbers_answer import _answer, _client_args, _reported, _shown
from ..unit.test_conversation_loose import _request, _streamed_answer
from ..unit.test_given_back import _mediator
from ..unit.test_unmask_checked import _learn

# --- the customer, and what the model was shown -------------------------------------------------------------------------

PERSON, PERSON_FAKE = "Marco Rossi", "Fabio Rizzo"  # neither part of the fake an ordinary word (names.ORDINARY_WORDS)
EMAIL = "marco.rossi@acme.it"
IBAN = "IT60 X054 2811 1010 0000 0123 456"
PHONE = "+39 338 914 0233"
CARD = "4539 1488 0343 6467"
CITY, CITY_FAKE = "Pisa", "Lucca"  # Lucca has names of its own in other languages (exonyms.EXONYMS: Lucques)
AMOUNT, AMOUNT_FAKE = "4500.00", "9974.76"
CODE, CODE_FAKE = "INV-2024-0042", "AFT-8659-3438"
DRAWN = (EMAIL, IBAN, PHONE, CARD)  # their fakes drawn by the path itself as it masks the prompt

PROMPT = f"Customer {PERSON}, mail {EMAIL}, IBAN {IBAN}, phone {PHONE}, card {CARD}, city {CITY}."
DOCUMENT = json.dumps({"invoice": CODE, "amount": AMOUNT})  # a tool's output: strict data mode masks its values

Learned = tuple[str, EntityClass, str, str]  # a value the vault keeps with the fake given: type, class, value, fake
LEARNED: tuple[Learned, ...] = (
    ("PERSON", EntityClass.NER, PERSON, PERSON_FAKE),
    ("CITY", EntityClass.NER, CITY, CITY_FAKE),
    ("DATA", EntityClass.STRUCT, AMOUNT, AMOUNT_FAKE),
    ("DATA", EntityClass.STRUCT, CODE, CODE_FAKE),
)

# Another customer of the same vault, whose prompt the model was not shown (or was, by mistake: a wrong ``shown``).
OTHER, OTHER_FAKE = "Paolo Conti", "Fabio Brambilla"  # their fakes share a first name
OTHER_IBAN = "DE89 3704 0044 0532 0130 00"
OTHER_PROMPT = f"Customer {OTHER}, IBAN {OTHER_IBAN}."

# A supplier, kept with the fake given (no detector finds a company with the name model off): the rows of a company.
COMPANY, COMPANY_FAKE = "Bianchi Edilizia Srl", "Zanetti Costruzioni Srl"
COMPANY_LEARNED: Learned = ("ORG", EntityClass.NER, COMPANY, COMPANY_FAKE)
COMPANY_PROMPT = f" Supplier {COMPANY}."

COLUMNS = ("api", "api check", "api shown", "sdk shown", "stream", "tool call", "plugin", "plugin tool")
SERVER_COLUMNS = COLUMNS[:4]


class Fakes(dict[str, str]):
    """A value's fake, by its value, as the path that masked it drew it."""

    @property
    def first(self) -> str:
        return self[PERSON].split()[0]

    @property
    def last(self) -> str:
        return self[PERSON].split()[1]

    @property
    def iban(self) -> str:
        return self[IBAN].replace(" ", "")

    @property
    def card(self) -> str:
        return self[CARD].replace(" ", "")

    @property
    def phone(self) -> str:
        """The phone's national number (its fake keeps the country code `+39`)."""
        key = loose_key(self[PHONE])
        assert key.startswith("39"), key
        return key[2:]

    @property
    def local(self) -> str:
        return self[EMAIL].partition("@")[0]

    @property
    def domain(self) -> str:
        return self[EMAIL].partition("@")[2]


@dataclass(frozen=True)
class Row:
    """A way the model rewrites a fake: ``what`` it wrote (in words, for the table), and the text (``write``, from the
    fakes); with ``learned`` and ``prompt`` more values the model was shown, ``elsewhere`` a text of the same vault's
    the model was not shown, and ``wrong`` the API's ``shown`` given that text's instead of the customer's."""

    id: str
    what: str
    write: Callable[[Fakes], str]
    learned: tuple[Learned, ...] = ()
    prompt: str = ""
    elsewhere: str = ""
    wrong: bool = False
    undecided: bool = False  # a conversation's judgment of its fakes could not decide (``Session.loose_undecided``)
    data: tuple[tuple[str, str], ...] = ()  # more members of the tool's output: a name and a value
    group: str = ""
    # The text restored, where it is not ``write`` of the values themselves (a part of a fake left as written).
    real: Callable[[Fakes], str] | None = None

    def restored(self, fakes: Fakes) -> str:
        """The text as it comes back where the rewrite is restored: the model's layout, the values in it."""
        if self.real is not None:
            return self.real(fakes)
        values = [*DRAWN, OTHER_IBAN, *(value for _, _, value, _ in self.values())]
        return self.write(Fakes({value: value for value in values}))

    def document(self) -> str:
        return json.dumps({"invoice": CODE, "amount": AMOUNT, **dict(self.data)})

    def values(self) -> list[Learned]:
        """The values the vault keeps with the fakes given, before anything is masked."""
        other = (("PERSON", EntityClass.NER, OTHER, OTHER_FAKE),) if self.elsewhere else ()
        return [*LEARNED, *self.learned, *other]


def _groups(text: str, size: int, joint: str = " ") -> str:
    return joint.join(text[at : at + size] for at in range(0, len(text), size))


def _words(digits: str) -> str:
    names = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
    return " ".join(names[int(d)] for d in digits)


TABLE = "1 " * 20_000  # each run of digits holds many windows: more than an unmask's call may ask its store for


def _full_width(text: str) -> str:
    return "".join(chr(0xFF10 + int(c)) if c.isdigit() else c for c in text)


ROWS: list[Row] = [
    # Whole fakes, as given.
    Row("whole", "A person's whole fake, as given", lambda f: f"Dear {f[PERSON]}, thanks.", group="Whole fakes"),
    Row("whole-caps", "A person's whole fake in capitals", lambda f: f"DEAR {f[PERSON].upper()}, THANKS."),
    Row("whole-small", "A person's whole fake in small letters", lambda f: f"dear {f[PERSON].lower()}, thanks."),
    Row("email", "An e-mail address, as given", lambda f: f"Write to {f[EMAIL]} today."),
    Row("iban", "An IBAN, as given", lambda f: f"Pay to {f[IBAN]} today."),
    Row("phone", "A phone, as given", lambda f: f"Call {f[PHONE]} today."),
    Row("card", "A card, as given", lambda f: f"Card {f[CARD]} expires soon."),
    Row("city", "A city, as given", lambda f: f"We ship to {f[CITY]} tomorrow."),
    Row(
        "company",
        "A company, as given",
        lambda f: f"{f[COMPANY]} sent the quote.",
        learned=(COMPANY_LEARNED,),
        prompt=COMPANY_PROMPT,
    ),
    Row("email-caps", "An e-mail address in capitals", lambda f: f"Write to {f[EMAIL].upper()} today."),
    Row("iban-small", "An IBAN in small letters", lambda f: f"Pay to {f[IBAN].lower()} today."),
    Row("city-caps", "A city in capitals", lambda f: f"WE SHIP TO {f[CITY].upper()} TOMORROW."),
    Row("city-small", "A city in small letters", lambda f: f"we ship to {f[CITY].lower()} tomorrow."),
    Row(
        "company-caps",
        "A company in capitals",
        lambda f: f"{f[COMPANY].upper()} SENT THE QUOTE.",
        learned=(COMPANY_LEARNED,),
        prompt=COMPANY_PROMPT,
    ),
    Row(
        "company-small",
        "A company in small letters",
        lambda f: f"{f[COMPANY].lower()} sent the quote.",
        learned=(COMPANY_LEARNED,),
        prompt=COMPANY_PROMPT,
    ),
    # IBAN and card regrouped.
    Row("iban-compact", "IBAN with no spaces", lambda f: f"Pay to {f.iban} today.", group="Regrouped"),
    Row("iban-threes", "IBAN in groups of three", lambda f: f"Pay to {_groups(f.iban, 3)} today."),
    Row(
        "iban-dashes",
        "IBAN in small letters, groups joined by dashes",
        lambda f: f"Pay to {_groups(f.iban.lower(), 4, '-')}.",
    ),
    Row("iban-label", "IBAN glued to `IBAN:`", lambda f: f"Pay to IBAN:{f.iban} today."),
    Row("card-compact", "Card with no spaces", lambda f: f"Card {f.card} expires soon."),
    Row("card-dashes", "Card in groups joined by dashes", lambda f: f"Card {_groups(f.card, 4, '-')} expires soon."),
    # Phone regrouped.
    Row("phone-compact", "Phone with no spaces", lambda f: f"Call +39{f.phone} today."),
    Row("phone-national", "Phone without `+39`", lambda f: f"Call {f.phone[:3]} {f.phone[3:6]} {f.phone[6:]} today."),
    Row("phone-dashes", "Phone as `338-914-0233`", lambda f: f"Call {f.phone[:3]}-{f.phone[3:6]}-{f.phone[6:]} today."),
    Row("phone-brackets", "Phone as `(338) 914 0233`", lambda f: f"Call ({f.phone[:3]}) {f.phone[3:6]} {f.phone[6:]}."),
    Row("phone-tel", "Phone in a `tel:` link", lambda f: f"[Call us](tel:+39{f.phone}) today."),
    Row("phone-wa", "Phone in a `wa.me` link", lambda f: f"Write on https://wa.me/39{f.phone} today."),
    Row("phone-json", "Phone in JSON as a number", lambda f: json.dumps({"phone": int("39" + f.phone)})),
    Row("phone-json-string", "Phone in JSON as a string", lambda f: json.dumps({"phone": f"+39{f.phone}"})),
    # What no window reads: the scope's keys searched in the text itself (design revision item 6).
    Row("phone-0039", "Phone written `0039...`", lambda f: f"Call 0039 {f.phone} today.", group="Hidden runs"),
    Row("phone-trunk", "Phone with a trunk `0` before it", lambda f: f"Call 0{f.phone} today."),
    Row(
        "phone-encoded", "Phone URL-encoded (`%2B39...`)", lambda f: f"Open https://x.example/c?to=%2B39{f.phone} now."
    ),
    Row("iban-glued", "IBAN glued to a word (`IBANIT60...`)", lambda f: f"Pay to IBAN{f.iban} today."),
    Row("phone-line", "Phone split across a line", lambda f: f"Call {f.phone[:3]}\n{f.phone[3:]} today."),
    Row(
        "phone-markup", "Phone split by markup (`**338** 9140233`)", lambda f: f"Call **{f.phone[:3]}** {f.phone[3:]}."
    ),
    Row(
        "phone-html", "Phone split by HTML (`<b>338</b>9140233`)", lambda f: f"Call <b>{f.phone[:3]}</b>{f.phone[3:]}."
    ),
    Row("phone-comma", "Phone split by a comma", lambda f: f"Call {f.phone[:3]}, {f.phone[3:]} today."),
    Row(
        "phone-three", "Phone split by three separators (` - `)", lambda f: f"Call {f.phone[:3]} - {f.phone[3:]} today."
    ),
    # Parts of numbers.
    Row(
        "iban-last4",
        "IBAN's last 4 digits (`ending in 3456`)",
        lambda f: f"The account ending in {f.iban[-4:]}.",
        group="Parts of numbers",
    ),
    Row("card-last4", "Card's last 4 digits", lambda f: f"The card ending in {f.card[-4:]} was charged."),
    Row("iban-masked", "IBAN masked (`IT60 **** 3456`)", lambda f: f"Account {f.iban[:4]} **** {f.iban[-4:]} is set."),
    Row("iban-no-country", "IBAN without its country", lambda f: f"Account {f.iban[4:]} is set."),
    Row("card-last3", "Card's last 3 digits", lambda f: f"The card ending in {f.card[-3:]} was charged."),
    Row("card-first6", "Card's first 6 digits", lambda f: f"The card starting {f.card[:6]} was charged."),
    Row("phone-words", "Phone spelled in words", lambda f: f"Call {_words(f.phone)} today."),
    Row("phone-full-width", "Phone in full-width digits", lambda f: f"Call {_full_width(f.phone)} today."),
    # Names.
    Row("first", "First name alone", lambda f: f"Dear {f.first}, your order ships.", group="Names"),
    Row("last", "Surname alone", lambda f: f"The order of {f.last} ships today."),
    Row("possessive", "First name with `'s`", lambda f: f"{f.first}'s order ships today."),
    Row("inverted", "`Surname, First name`", lambda f: f"Customer: {f.last}, {f.first}."),
    Row("last-small", "Surname in small letters", lambda f: f"see the {f.last.lower()} file today."),
    Row(
        "first-shared",
        "First name alone, two people's fakes share it",
        lambda f: f"Dear {f.first}, your order ships.",
        learned=(("PERSON", EntityClass.NER, OTHER, OTHER_FAKE),),
        prompt=f" Also {OTHER}.",
    ),
    Row("initial", "Initial and surname (`F. Rizzo`)", lambda f: f"Dear {f.first[0]}. {f.last}, your order ships."),
    Row("translated-first", "First name translated (`Fabian Rizzo`)", lambda f: f"Dear Fabian {f.last}, it ships."),
    Row("nickname", "Nickname or diminutive (`Fabietto`)", lambda f: f"Dear {f.first[:-1]}etto, your order ships."),
    Row("cyrillic", "Transliterated (`Фабио Риццо`)", lambda f: "Dear Фабио Риццо, your order ships."),
    Row(
        "accents",
        "Accents dropped (`Nicolo Zanardi` for `Nicolò Zanardi`)",
        lambda f: "Dear Nicolo Zanardi, your order ships.",
        learned=(("PERSON", EntityClass.NER, "Giorgio Bassi", "Nicolò Zanardi"),),
        prompt=" Also Giorgio Bassi.",
        real=lambda f: "Dear Nicolo Bassi, your order ships.",  # the surname comes back, `Nicolo` is reported
    ),
    Row(
        "ordinary",
        "A part that is an ordinary word (`Gentile cliente` for `Luca Gentile`)",
        lambda f: f"Gentile cliente, la pratica di {f['Anna Neri']} è chiusa.",
        real=lambda f: "Gentile cliente, la pratica di Anna Neri è chiusa.",  # the lone `Gentile` never comes back
        learned=(("PERSON", EntityClass.NER, "Anna Neri", "Luca Gentile"),),
        prompt=" Also Anna Neri.",
    ),
    Row(
        "analogy",
        "A fake made by analogy (`fabio.rizzo@example.com`)",
        lambda f: f"Write to {f.first.lower()}.{f.last.lower()}@example.com.",
    ),
    # Companies and cities.
    Row(
        "company-short",
        "Company without its legal form",
        lambda f: "Zanetti Costruzioni sent the quote.",
        learned=(("ORG", EntityClass.NER, "Bianchi Edilizia Srl", "Zanetti Costruzioni Srl"),),
        prompt=" Supplier Bianchi Edilizia Srl.",
        group="Companies and cities",
    ),
    Row(
        "company-form",
        "Company with `S.r.l.` for `Srl`",
        lambda f: "Zanetti Costruzioni S.r.l. sent the quote.",
        learned=(("ORG", EntityClass.NER, "Bianchi Edilizia Srl", "Zanetti Costruzioni Srl"),),
        prompt=" Supplier Bianchi Edilizia Srl.",
    ),
    Row("city-table", "City translated, in the table (`Lucques`)", lambda f: "We ship to Lucques tomorrow."),
    Row(
        "city-other",
        "City translated, not in the table (`Florence` for `Firenze`)",
        lambda f: "We ship to Florence tomorrow.",
        learned=(("CITY", EntityClass.NER, "Siena", "Firenze"),),
        prompt=" Depot Siena.",
    ),
    # E-mail addresses.
    Row(
        "email-title",
        "E-mail address in title case",
        lambda f: f"Write to {f[EMAIL].title()} today.",
        group="E-mail addresses",
    ),
    Row(
        "email-spelled",
        "E-mail address spelled out",
        lambda f: f"Write to {f.local.replace('.', ' dot ')} (at) {f.domain}.",
        real=lambda f: f"Write to {f.local.replace('.', ' dot ')} (at) acme.it.",  # its domain alone comes back
    ),
    Row("email-local", "E-mail address's local part alone", lambda f: f"The user {f.local} logged in."),
    Row(
        "email-name",
        "A name taken from a fake address (`Dear Nicola,`)",
        lambda f: f"Dear {f.local.split('.')[0].title()}, thanks.",
    ),
    Row("email-domain", "E-mail address's domain alone", lambda f: f"See {f.domain} for the terms."),
    # Another customer's.
    Row(
        "other-exact",
        "Another customer's fake, as given",
        lambda f: f"Pay to {f[OTHER_IBAN]} today.",
        elsewhere=OTHER_PROMPT,
        group="Another customer",
    ),
    Row(
        "other-regrouped",
        "Another customer's IBAN regrouped",
        lambda f: f"Pay to {f[OTHER_IBAN].replace(' ', '')} today.",
        elsewhere=OTHER_PROMPT,
    ),
    Row(
        "wrong-shown",
        "A wrong `shown` (another customer's) and `Dear Fabio,`",
        lambda f: f"Dear {f.first}, your order ships.",
        elsewhere=OTHER_PROMPT,
        wrong=True,
        real=lambda f: f"Dear {OTHER.split()[0]}, your order ships.",  # the other customer's first name: the leak
    ),
    # Strict data mode.
    Row(
        "amount-grouped",
        "Amount with other separators (`9,974.76`)",
        lambda f: f"The total is {float(f[AMOUNT]):,.2f} EUR.",
        group="Strict data mode",
    ),
    Row(
        "amount-european",
        "Amount written `9.974,76`",
        lambda f: f"Il totale è {f'{float(f[AMOUNT]):,.2f}'.translate(str.maketrans(',.', '.,'))} EUR.",
    ),
    Row("amount-rounded", "Amount rounded (`9,975`)", lambda f: "About 9,975 EUR in total."),
    Row("amount-cut", "Amount cut (`9974`)", lambda f: "About 9974 EUR in total."),
    Row("code-compact", "Code regrouped (`AFT86593438`)", lambda f: f"Your invoice is {f[CODE].replace('-', '')}."),
    Row(
        "amount-short",
        "Amount of 3 digits (`99.7`)",
        lambda f: "The rate is 99,7 today.",
        learned=(("DATA", EntityClass.STRUCT, "45.0", "99.7"),),
        data=(("rate", "45.0"),),
    ),
    # A check that cannot run whole: fail closed.
    Row(
        "past-budget",
        "IBAN regrouped in a text past the call's lookups (a long table of numbers)",
        lambda f: f"Pay to {f.iban}.\n{TABLE}",
        group="Checks that cannot run",
    ),
    Row(
        "undecided",
        "IBAN regrouped where the conversation's last judgment could not decide (the store did not answer)",
        lambda f: f"Pay to {f.iban} today.",
        undecided=True,
    ),
]


# --- what a path did with a text ------------------------------------------------------------------------------------


def outcome(written: Any, got: Any, real: Any, reasons: Sequence[str] = (), mismatch: bool = False) -> str:
    """``R`` where the text came back as ``real`` (the values put back, in the model's layout; ``R wrong`` where it
    came back otherwise), each reason a place was reported for, and `shown_mismatch`; ``-`` where none: the rewrite
    was not detected."""
    found = [] if got == written else ["R"] if got == real else ["R wrong"]
    found += sorted(set(reasons))
    found += ["shown_mismatch"] if mismatch else []
    return " + ".join(found) or "-"


# --- the applications API and the SDK, on a server ---------------------------------------------------------------------

WHERE = ("10.0.3.9", 40000)
KIND_OF = {"EMAIL": EMAIL, "IBAN": IBAN, "PHONE": PHONE, "CREDIT_CARD": CARD}


async def _keep(server: Any, key: Any, values: Sequence[Learned]) -> None:
    """``values`` kept in the key's vault in PostgreSQL with the fakes given, as another instance keeps them."""
    vault = (await server.spaces.runtime(key)).built.vault
    for etype, eclass, value, fake in values:
        entity = Entity(vault.entity_id(etype, value), etype, eclass, value, fake, 0, time.time(), "test")
        assert await asyncio.to_thread(vault._store.save_entity, entity) is None


async def _masked(client: httpx.AsyncClient, secret: str, texts: list[str], fakes: Fakes, other: bool = False) -> str:
    """``texts`` masked by the key, the fakes drawn for them noted in ``fakes`` (the other customer's IBAN's as
    ``OTHER_IBAN``'s), and the texts as the model was shown them, one after the other."""
    answer = await client.post(f"{APPS_API}/mask", json={"texts": texts}, headers={"authorization": f"Bearer {secret}"})
    assert answer.status_code == 200, answer.text
    shown = []
    for result in answer.json()["results"]:
        for found in result["replacements"]:
            value = OTHER_IBAN if other and found["type"] == "IBAN" else KIND_OF.get(found["type"])
            if value is not None:
                fakes[value] = result["text"][found["start"] : found["end"]]
        shown.append(result["text"])
    text = "\n".join(shown)
    for value, fake in fakes.items():
        text = text.replace(value, fake)
    return text


async def _api_row(server: Any, app: Any, row: Row) -> dict[str, str]:
    if row.undecided:  # a conversation's alone: an unmask judges nothing ahead
        return dict.fromkeys(SERVER_COLUMNS, "n/a")
    key, secret = server.identities.add_key(f"Matrix {row.id}")
    await _keep(server, key, row.values())
    fakes = Fakes({value: fake for _, _, value, fake in row.values()})
    bearer = {"authorization": f"Bearer {secret}"}
    transport = httpx.ASGITransport(app=app, client=WHERE)
    async with (
        httpx.AsyncClient(transport=transport, base_url=URL) as client,
        httpx.AsyncClient(transport=transport, base_url=URL) as http,
        AsyncLatet(URL, secret, client=http) as latet,
    ):
        shown = await _masked(client, secret, [PROMPT + row.prompt, row.document()], fakes)
        other = await _masked(client, secret, [row.elsewhere], fakes, other=True) if row.elsewhere else ""
        for value in (PERSON, *DRAWN, CITY, AMOUNT, CODE):
            assert value not in shown, (row.id, value)
        if row.wrong:
            shown = other
        text, real = row.write(fakes), row.restored(fakes)
        found: dict[str, str] = {}
        for column, body in (
            ("api", {"texts": [text]}),
            ("api check", {"texts": [text], "check": True}),
            ("api shown", {"texts": [text], "shown": [shown]}),
        ):
            answer = await client.post(f"{APPS_API}/unmask", json=body, headers=bearer)
            assert answer.status_code == 200, answer.text
            [result] = answer.json()["results"]
            reasons = [place["reason"] for place in result.get("unrestored") or []]
            found[column] = outcome(text, result["text"], real, reasons, bool(result.get("shown_mismatch")))
        result = await latet.unmask(text, shown=shown)
        reasons = [place.reason for place in result.unrestored or []]
        found["sdk shown"] = outcome(text, result.text, real, reasons, result.shown_mismatch)
    if row.wrong:  # what came back is the other customer's value: a restore, and the leak the n8n node closes
        found = {column: "R other" + got[1:] if got.startswith("R") else got for column, got in found.items()}
    return found


def _api_matrix() -> dict[str, dict[str, str]]:
    """Each row on a server of its own schema and prefix (removed after), a key of its own each."""
    schema = owned("latet_t_" + secrets.token_hex(5), "schema", DATABASE)
    prefix = owned("latet_t_" + secrets.token_hex(5) + ":", "prefix", VALKEY)
    server = open_test_server(schema, prefix)
    try:

        async def run() -> dict[str, dict[str, str]]:
            app = create_server_app(server)
            async with listening(server):
                return {row.id: await _api_row(server, app, row) for row in ROWS}

        return asyncio.run(run())
    finally:
        close_test_server(server)
        with psycopg.connect(DATABASE, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
        client = redis.Redis.from_url(redis_url(VALKEY), socket_connect_timeout=5, socket_timeout=5)
        keys = list(client.scan_iter(match=prefix + "*", count=1000))
        if keys:
            client.delete(*keys)
        client.close()


# --- a conversation: the gateway and the plugin ------------------------------------------------------------------------

SESSION = "0f9c2b7e-5a41-4d3c-8e6b-1a2b3c4d5e6f"


def _chat(prompt: str, document: str) -> bytes:
    """A chat completion whose user says ``prompt`` and whose tool answered ``document`` (strict data mode masks its
    values: the profile `max`)."""
    call = {"id": "call_1", "type": "function", "function": {"name": "invoice", "arguments": "{}"}}
    messages = [
        {"role": "user", "content": prompt},
        {"role": "assistant", "content": None, "tool_calls": [call]},
        {"role": "tool", "tool_call_id": "call_1", "content": document},
    ]
    return json.dumps({"model": "gpt-4.1-mini", "messages": messages, "stream": True}).encode()


def _conversation_row(row: Row) -> dict[str, str]:
    if row.wrong:  # a conversation has no ``shown`` to get wrong: its own entities are its scope
        return dict.fromkeys(COLUMNS[len(SERVER_COLUMNS) :], "n/a")
    built = build(Config(profile=Profile.MAX, ner="off", identity=IdentityConfig(enabled=False)), Vault(ROOT_KEY))
    mediator = Mediator(built.engine, built.verifier)
    vault = built.engine.vault
    if row.undecided:  # the store does not answer the judgment: none of the fakes is safe, and the answer not checked

        def unanswered(*_: object, **__: object) -> None:
            return None

        vault.loose_judged = unanswered  # type: ignore[method-assign]
    try:
        for etype, eclass, value, fake in row.values():
            entity = Entity(vault.entity_id(etype, value), etype, eclass, value, fake, 0, 0.0, "test", decoded=False)
            vault.learn(entity)
        upstream, path, headers, _, _ = _request("chat", "", True)
        if row.elsewhere:  # another conversation's, of the same vault
            elsewhere = mediator.prepare(upstream, "POST", path, headers, _chat(row.elsewhere, "{}"))
            assert elsewhere.block_reason is None, elsewhere.block_reason
        body = _chat(PROMPT + row.prompt, row.document())
        prepared = mediator.prepare(upstream, "POST", path, headers, body)
        assert prepared.block_reason is None, prepared.block_reason
        for value in (PERSON, *DRAWN, CITY, AMOUNT, CODE):
            assert value not in prepared.body.decode(), (row.id, value)
        fakes = Fakes({e.original: e.surrogate for e in vault.entities()})
        text, real = row.write(fakes), row.restored(fakes)
        document = text.startswith("{")  # a JSON document: the tool call's arguments themselves
        args = text if document else json.dumps({"note": text})
        called_real = json.loads(real) if document else {"note": real}
        said, called = _streamed_answer(mediator, prepared, "chat", text, args)
        prose = [p.reason for block in prepared.checked if not block.tool for p in block.places]
        tool = [p.reason for block in prepared.checked if block.tool for p in block.places]
        found = {
            "stream": outcome(text, said, real, prose),
            "tool call": outcome(json.loads(args), called, called_real, tool),
        }

        bridge = Bridge(mediator, "token")
        items = [
            {"text": PROMPT + row.prompt, "kind": "user_text"},
            {"text": row.document(), "kind": "tool_result", "tool": "Bash"},
        ]
        # The hook of 0.19.0 tells a daemon of 0.19.0 that its session's calls put numbers back (``numbersBack`` in
        # ``register.ts``, the switch ``NUMBERS_PUT`` on), with each mask and each tool call's input.
        bridge._mask({"session": SESSION, "items": items, "numbers_back": True})
        out, _, checked = bridge._rehydrate({"session": SESSION, "items": [text]})
        found["plugin"] = outcome(text, out[0], real, list(leftover_counts(checked)))
        # A tool call's input as the hook sends it (``register.ts``, ``tool.call``): its strings, the keys of the objects
        # inside it, and its numbers (``numberLeaves``), each as its JSON text and whether those are the model's digits.
        given = json.loads(args)
        strings, keys, numbers = _hook_leaves(given)
        data = {"session": SESSION, "items": [*strings, *keys], "json": False, "model": True, "numbers_back": True}
        if numbers:
            data.update(numbers=[t for t, _ in numbers], exact=[e for _, e in numbers])
        answer = json.loads(bytes(bridge._rehydrated(data).body))
        got = _hook_put_back(given, answer["items"][: len(strings)], answer.get("numbers"))
        found["plugin tool"] = outcome(given, got, called_real, list(answer["leftovers"]))
        return found
    finally:
        mediator.bridge_executor.shutdown(wait=True)
        mediator.executor.shutdown(wait=True)
        mediator.close()


def _js_number(number: int | float) -> tuple[str, bool]:
    """A JSON number as the hook writes it (``String(value)`` in JavaScript, ``numberLeaves``), and whether its digits
    are the model's: a whole number past 2^53 is read rounded."""
    if isinstance(number, int) and abs(number) <= 2**53 - 1:
        return str(number), True
    if isinstance(number, int):  # read as the nearest double, written with its shortest digits in full below 1e21
        mantissa, _, exponent = repr(float(abs(number))).partition("e")
        digits = mantissa.replace(".", "")
        whole = digits + "0" * (int(exponent or 0) + 1 - len(digits)) if exponent else mantissa.removesuffix(".0")
        return ("-" if number < 0 else "") + whole, False
    written = repr(number)
    return written, "e" not in written and len(written.replace(".", "").lstrip("-0")) <= 15


def _hook_leaves(value: Any) -> tuple[list[str], list[str], list[tuple[str, bool]]]:
    """What the hook reads of a tool call's input (``collectStrings``, ``collectKeys``, ``numberLeaves`` in
    hooks/walk.ts): its strings, the keys of the objects inside it (not the top level's), its numbers."""
    strings: list[str] = []
    keys: list[str] = []
    numbers: list[tuple[str, bool]] = []

    def walk(found: Any, depth: int) -> None:
        if isinstance(found, str):
            strings.append(found)
        elif isinstance(found, bool) or found is None:
            return
        elif isinstance(found, int | float):
            numbers.append(_js_number(found))
        elif isinstance(found, list):
            for item in found:
                walk(item, depth + 1)
        elif isinstance(found, dict):
            for key, item in found.items():
                if depth > 0:
                    keys.append(key)
                walk(item, depth + 1)

    walk(value, 0)
    return strings, keys, numbers


def _hook_put_back(value: Any, strings: list[str], numbers: list[str | None] | None = None) -> Any:
    """``value`` with its strings replaced, in order, as the hook puts the restored ones back (``replaceStrings``), and
    each of its numbers the daemon answered (``numbers``, in ``_hook_leaves``' order: the value's plain text, or None)
    written as that number (``numbersPut`` in hooks/walk.ts: `Number(answer)` at the place the model wrote it)."""
    left = iter(strings)
    answers = iter(numbers or [])

    def put(found: Any) -> Any:
        if isinstance(found, str):
            return next(left)
        if isinstance(found, bool) or found is None:
            return found
        if isinstance(found, int | float):
            answer = next(answers, None)
            return found if answer is None else json.loads(answer)
        if isinstance(found, list):
            return [put(item) for item in found]
        if isinstance(found, dict):
            return {key: put(item) for key, item in found.items()}
        return found

    return put(value)


def _conversation_matrix() -> dict[str, dict[str, str]]:
    return {row.id: _conversation_row(row) for row in ROWS}


# --- the table ---------------------------------------------------------------------------------------------------------

# What each path does with each rewrite: ``R`` restored (in the model's layout), a reason the place is reported for,
# ``shown_mismatch`` where the text holds a fake its ``shown`` does not, ``-`` not detected, ``n/a`` where the row is not
# one of that path's. Where a cell differs from what the design says, it says what the design says, and ``DEFECTS``
# names the defect.
MATRIX = """
| rewrite           | api | api check | api shown | sdk shown | stream | tool call | plugin | plugin tool |
| whole             | R | R | R | R | R | R | R | R |
| whole-caps        | R | R | R | R | R | R | R | R |
| whole-small       | R | R | R | R | R | R | R | R |
| email             | R | R | R | R | R | R | R | R |
| iban              | R | R | R | R | R | R | R | R |
| phone             | R | R | R | R | R | R | R | R |
| card              | R | R | R | R | R | R | R | R |
| city              | R | R | R | R | R | R | R | R |
| company           | R | R | R | R | R | R | R | R |
| email-caps        | R | R | R | R | R | R | R | R |
| iban-small        | - | R | R | R | R | R | R | R |
| city-caps         | R | R | R | R | R | R | R | R |
| city-small        | R | R | R | R | R | R | R | R |
| company-caps      | R | R | R | R | R | R | R | R |
| company-small     | R | R | R | R | R | R | R | R |
| iban-compact      | - | R | R | R | R | R | R | R |
| iban-threes       | - | R | R | R | R | R | R | R |
| iban-dashes       | - | R | R | R | R | R | R | R |
| iban-label        | - | R | R | R | R | R | R | R |
| card-compact      | - | R | R | R | R | R | R | R |
| card-dashes       | - | R | R | R | R | R | R | R |
| phone-compact     | - | ambiguous | R | R | R | R | R | R |
| phone-national    | - | ambiguous | R | R | R | R | R | R |
| phone-dashes      | - | ambiguous | R | R | R | R | R | R |
| phone-brackets    | - | ambiguous | R | R | R | R | R | R |
| phone-tel         | - | ambiguous | R | R | R | R | R | R |
| phone-wa          | - | ambiguous | R | R | R | R | R | R |
| phone-json        | - | ambiguous | R | R | R | R | R | R |
| phone-json-string | - | ambiguous | R | R | R | R | R | R |
| phone-0039        | - | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| phone-trunk       | - | - | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| phone-encoded     | - | - | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| iban-glued        | - | - | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| phone-line        | - | - | ambiguous | ambiguous | ambiguous | digits | ambiguous | ambiguous |
| phone-markup      | - | - | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| phone-html        | - | - | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| phone-comma       | - | - | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| phone-three       | - | - | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| iban-last4        | - | - | digits | digits | digits | digits | digits | digits |
| card-last4        | - | - | digits | digits | digits | digits | digits | digits |
| iban-masked       | - | - | digits | digits | digits | digits | digits | digits |
| iban-no-country   | - | - | digits | digits | digits | digits | digits | digits |
| card-last3        | - | - | - | - | - | - | - | - |
| card-first6       | - | - | - | - | - | - | - | - |
| phone-words       | - | - | - | - | - | - | - | - |
| phone-full-width  | - | - | - | - | - | - | - | - |
| first             | - | name-part | R | R | R | R | R | R |
| last              | - | name-part | R | R | R | R | R | R |
| possessive        | - | name-part | R | R | R | R | R | R |
| inverted          | - | name-part | R | R | R | R | R | R |
| last-small        | - | - | name-part | name-part | name-part | name-part | name-part | name-part |
| first-shared      | - | name-part | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| initial           | - | name-part | R | R | R | R | R | R |
| translated-first  | - | name-part | R | R | R | R | R | R |
| nickname          | - | - | - | - | - | - | - | - |
| cyrillic          | - | - | - | - | - | - | - | - |
| accents           | - | name-part | R + accents | R + accents | R + accents | R + accents | R + accents | R + accents |
| ordinary          | R | R | R + name-part | R + name-part | R + name-part | R + name-part | R + name-part | R + name-part |
| analogy           | - | - | name-part | name-part | name-part | name-part | name-part | name-part |
| company-short     | - | - | - | - | - | - | - | - |
| company-form      | - | - | - | - | - | - | - | - |
| city-table        | - | - | translated | translated | translated | translated | translated | translated |
| city-other        | - | - | - | - | - | - | - | - |
| email-title       | - | - | name-part | name-part | name-part | name-part | name-part | name-part |
| email-spelled     | R | R | R + name-part | R + name-part | R + name-part | R + name-part | R + name-part | R + name-part |
| email-local       | - | - | name-part | name-part | name-part | name-part | name-part | name-part |
| email-name        | - | - | name-part | name-part | name-part | name-part | name-part | name-part |
| email-domain      | R | R | R | R | R | R | R | R |
| other-exact       | R | R | R + shown_mismatch | R + shown_mismatch | - | - | - | - |
| other-regrouped   | - | R | R + shown_mismatch | R + shown_mismatch | - | - | - | - |
| wrong-shown       | - | name-part | R other | R other | n/a | n/a | n/a | n/a |
| amount-grouped    | - | - | R | R | number | R | number | R |
| amount-european   | - | - | R | R | number | R | number | R |
| amount-rounded    | - | - | number | number | number | number | number | number |
| amount-cut        | - | - | number | number | number | number | number | number |
| code-compact      | - | - | R | R | R | R | R | R |
| amount-short      | - | - | - | - | - | - | - | - |
| past-budget       | - | ambiguous + not-checked | ambiguous + not-checked | ambiguous + not-checked | R | R | R | R |
| undecided         | n/a | n/a | n/a | n/a | ambiguous + not-checked | ambiguous + not-checked | ambiguous + not-checked | ambiguous + not-checked |
"""

# The cells a known defect makes fail, each with the defect (an expected failure, strict): none. A conversation's
# restores and its guard read the entities its requests were shown (``Session.entity_ids``), and an e-mail address
# shown brings the domain it taught the vault with it (``Engine.show``): a fake's domain written alone comes back.
DEFECTS: dict[tuple[str, str], str] = {}


def _expected() -> dict[str, dict[str, str]]:
    lines = [line.strip().strip("|").split("|") for line in MATRIX.strip().splitlines()]
    header, *rows = [[cell.strip() for cell in line] for line in lines]
    assert tuple(header[1:]) == COLUMNS, header
    return {row[0]: dict(zip(COLUMNS, row[1:], strict=True)) for row in rows}


EXPECTED = _expected()


def _cells() -> list[Any]:
    cells = []
    for row in ROWS:
        for column in COLUMNS:
            if EXPECTED[row.id][column] == "n/a":
                continue
            marks: list[Any] = [pytest.mark.server] if column in SERVER_COLUMNS else []
            if (row.id, column) in DEFECTS:
                marks.append(pytest.mark.xfail(reason=DEFECTS[row.id, column], raises=AssertionError, strict=True))
            cells.append(pytest.param(row.id, column, marks=marks, id=f"{row.id}:{column.replace(' ', '-')}"))
    return cells


@pytest.fixture(scope="module")
def api_matrix() -> dict[str, dict[str, str]]:
    return _api_matrix()


@pytest.fixture(scope="module")
def conversation_matrix() -> dict[str, dict[str, str]]:
    return _conversation_matrix()


def test_the_table_has_each_row_once():
    assert list(EXPECTED) == [row.id for row in ROWS]
    assert {key for key in DEFECTS} <= {(row, column) for row in EXPECTED for column in COLUMNS}
    found = {cell for cells in EXPECTED.values() for value in cells.values() for cell in value.split(" + ")}
    reasons = {"ambiguous", "name-part", "digits", "number", "accents", "translated", "not-checked"}
    assert found == {"R", "R other", "-", "n/a", "shown_mismatch", *reasons}  # every reason of the guard, on some path


@pytest.mark.parametrize(("row", "column"), _cells())
def test_each_path_does_what_the_table_says(row, column, request):
    matrix = request.getfixturevalue("api_matrix" if column in SERVER_COLUMNS else "conversation_matrix")
    assert matrix[row][column] == EXPECTED[row][column]


# --- marked values, and numbers in calls (0.19.0) ----------------------------------------------------------------------
#
# 0.19.0 hides a value Latet gave back to an agent wherever it comes back (notes/tool-numbers-design.md, section 4), and
# puts back a fake the model wrote as a JSON number of a call (section 6). Two tables more (Task 16): what the last step
# of masking does with a marked value in each kind of text of a request, and what a call's number becomes on each
# protocol, streamed and whole, and through the plugin's bridge.

GATE = ("QZX-7781-2290", "JHW-4410-7713")  # a strict code given back and shown: the conversation's step gate open
# Each kind of value marked as given back (design section 4): what it is, its type, the value, its fake, and the value as
# a text writes it (a phone's or a card's digits, as a number put back writes them).
MARKED_KINDS: dict[str, tuple[str, str, str, str, str]] = {
    "code": ("A code", "DATA", "AFT-8659-3438", "EES-1878-6009", "AFT-8659-3438"),
    "phrase": ("A phrase", "DATA", "refused the treatment", "declined the offer", "refused the treatment"),
    "amount": ("An amount", "DATA", "4500.05", "2145.13", "4500.05"),
    "refund": ("A negative amount", "DATA", "-4500.05", "-7713.20", "-4500.05"),
    "integer": ("An integer of 4 digits", "DATA", "2048", "7319", "2048"),
    "rest": ("The rest (a word)", "DATA", "Bellini", "Moretti", "Bellini"),
    "phone": ("A phone's digits", "PHONE", "+39 338 914 0233", "+39 313 697 6854", "393389140233"),
    "card": ("A card's digits", "CREDIT_CARD", "4539 1488 0343 6467", "4916 3385 0601 2748", "4539148803436467"),
}
NUMERIC = frozenset({"amount", "refund", "integer", "phone", "card"})  # the kinds a JSON number can hold
# Each kind of text of a request: its slot, whether the model wrote it, and the text it is with the value in it. The
# plugin's column is a tool's prose through the bridge's ``/mask``, the hook saying its calls put numbers back.
SLOTS: dict[str, tuple[SlotKind, bool, Callable[[str], str]]] = {
    "model text": (SlotKind.ASSISTANT_TEXT, True, lambda v: f"Done: {v} today."),
    "call string": (SlotKind.TOOL_INPUT, True, lambda v: json.dumps({"x": v})),
    "call number": (SlotKind.TOOL_INPUT, True, lambda v: f'{{"x": {v}}}'),
    "tool prose": (SlotKind.TOOL_RESULT, False, lambda v: f"Done: {v} today."),
    "tool number": (SlotKind.TOOL_RESULT, False, lambda v: f'{{"x": {v}}}'),
    "person": (SlotKind.USER_TEXT, False, lambda v: f"About {v}, please."),
    "system": (SlotKind.SYSTEM, False, lambda v: f"Context: {v}."),
    "tool definition": (SlotKind.TOOL_DESCRIPTION, False, lambda v: f"Pays such as {v}."),
    "plugin tool prose": (SlotKind.TOOL_RESULT, False, lambda v: f"Done: {v} today."),
}
SLOT_COLUMNS = tuple(SLOTS)


def _marked_cell(kind: str, slot: str) -> str:
    """What leaves of ``kind``'s value, given back and shown to the conversation, written in ``slot``, in a project
    without strict data mode: `hidden` (its fake in its place), `stays` (as written), `n/a` (no such text)."""
    _, etype, value, fake, written = MARKED_KINDS[kind]
    if slot.endswith("number") and kind not in NUMERIC:
        return "n/a"
    mediator = _mediator("balanced", projects=[ProjectEntry(path="/site", data="normal")])
    engine = mediator.engine
    try:
        eclass = EntityClass.STRUCT if etype == "DATA" else EntityClass.PII
        learnt = [
            Entity(engine.vault.entity_id(t, v), t, c, v, f, 0, 0.0, "test", decoded=False)
            for t, c, v, f in (("DATA", EntityClass.STRUCT, *GATE), (etype, eclass, value, fake))
        ]
        for entity in learnt:
            engine.vault.learn(entity)
        ids = [entity.id for entity in learnt]
        assert engine.vault.mark(ids) == ids
        kind_of, from_model, text_of = SLOTS[slot]
        text = text_of(written)
        if slot.startswith("plugin"):
            engine.show(engine.session(f"cc:{SESSION}"), ids)
            item = {"text": text, "kind": kind_of.value, "tool": "Bash"}
            out = Bridge(mediator, "token")._mask({"session": SESSION, "items": [item], "numbers_back": True})[1][0]
            sent = out["text"]
        else:
            session = engine.session("matrix")
            engine.show(session, ids)
            sent = mediator.mask_value(text, kind_of, session, MaskReport(), from_model=from_model, numbers_back=True)
            sent = sent.text
        if sent == text:
            return "stays"
        return "hidden" if written not in sent else "wrong"
    finally:
        mediator.bridge_executor.shutdown(wait=True)
        mediator.executor.shutdown(wait=True)
        mediator.close()


# The design's section 4, a cell each: a code or a phrase, the vault's, wherever the model or a client wrote it but a
# tool's definition; an amount and an integer, in what the model wrote and in what a tool repeats (the one test of both
# sides, its fake coming back from a call), never where a person or the system prompt wrote it; the rest, in what the
# model wrote alone; a phone's or a card's digits, in every project, in the model's texts and calls and a tool's result
# (a person's text and a card anywhere are their detectors', as for any value).
MARKED = """
| marked    | model text | call string | call number | tool prose | tool number | person | system | tool definition | plugin tool prose |
| code      | hidden | hidden | n/a | hidden | n/a | hidden | hidden | stays | hidden |
| phrase    | hidden | hidden | n/a | hidden | n/a | hidden | hidden | stays | hidden |
| amount    | hidden | hidden | hidden | hidden | hidden | stays | stays | stays | hidden |
| refund    | hidden | hidden | hidden | hidden | hidden | stays | stays | stays | hidden |
| integer   | hidden | hidden | hidden | hidden | hidden | stays | stays | stays | hidden |
| rest      | hidden | hidden | n/a | stays | n/a | stays | stays | stays | stays |
| phone     | hidden | hidden | hidden | hidden | hidden | hidden | stays | stays | hidden |
| card      | hidden | hidden | hidden | hidden | hidden | hidden | hidden | hidden | hidden |
"""

# Design section 6's table (``test_call_numbers_answer.ROWS``), and a refund: what the model wrote in a call (the
# fake as written, or a form of it), and the value its number is the fake of, which it comes back as where it does.
# The conversation's tool showed every value (strict data mode masks them).
NUMBER_SHOWN = {**SECTION_6_SHOWN, "refund": ("DATA", "-4500.05", "-7713.20")}
_VALUE_OF = dict.fromkeys("abcde", "4500.00") | {
    "f": "850.0",
    "g": "120",
    "h": "393389140233",
    "i": "3389140233",
    "j": "0644556677",
    "k": "4539148803436467",
    "l": "6011000990139424124",
}
NUMBER_ROWS: dict[str, tuple[str, str]] = {
    **{key: (written, _VALUE_OF[key]) for key, (written, _, _) in SECTION_6.items()},
    "m": ("-7713.20", "-4500.05"),  # a refund's fake, its sign the fake's
}
NUMBER_WHAT = {
    "a": "`2145.1` for `4500.00` (fake `2145.1`)",
    "b": "`2145.10`, the model's decimals",
    "c": "`2145`, cut",
    "d": "`2.1451e3`, an exponent",
    "e": "`-2145.1`, a sign the fake has not",
    "f": "`214.5` for `850.0`, under 4 digits",
    "g": "`944` for `120`",
    "h": "`393136976854`, a phone's digits",
    "i": "`3136976854`, without its country code",
    "j": "`698765432`, a landline's leading 0 lost",
    "k": "`4916338506012748`, a card of 16 digits",
    "l": "`6011555544443333114`, a card of 19 digits",
    "m": "`-7713.20` for `-4500.05`, a refund",
}
NUMBER_COLUMNS = (
    *(
        f"{protocol} {how}"
        for protocol in ("chat", "responses", "anthropic", "gemini")
        for how in ("streamed", "whole")
    ),
    "plugin tool",
)


def _number_cell(written: str, got: Any, value: str, reasons: Sequence[str]) -> str:
    """`R` where ``got`` (what the agent's tool gets) is ``value``, the value the model's number is the fake of; where
    it is ``written`` as the model wrote it, the reason it is reported for (`-`: none); `wrong` for anything else."""
    from decimal import Decimal

    found = Decimal(str(got))
    if found == Decimal(value):
        return "R"
    if found == Decimal(written):
        return " + ".join(sorted(set(reasons))) or "-"
    return "wrong"


def _numbers_matrix() -> dict[str, dict[str, str]]:
    from decimal import Decimal

    found: dict[str, dict[str, str]] = {key: {} for key in NUMBER_ROWS}
    args = "{" + ",".join(f'"{key}":{written}' for key, (written, _) in NUMBER_ROWS.items()) + "}"
    for column in NUMBER_COLUMNS[:-1]:
        protocol, how = column.split()
        stream = how == "streamed"
        mediator, prepared, _ = _shown(protocol, stream, NUMBER_SHOWN)
        try:
            wire = _answer(mediator, prepared, protocol, stream, args)
            got = json.loads(_client_args(protocol, stream, wire), parse_float=Decimal)
            reasons = _reported(prepared)
            for key, (written, back) in NUMBER_ROWS.items():
                found[key][column] = _number_cell(written, got[key], back, [reasons[key]] if key in reasons else [])
        finally:
            mediator.bridge_executor.shutdown(wait=True)
            mediator.executor.shutdown(wait=True)
            mediator.close()
    # The plugin's tool: the hook sends each number of a call's input as JavaScript writes it, and writes back each the
    # daemon answers (``numbersPut``); a call of one number each, so that its leftovers are that number's.
    built = build(Config(profile=Profile.MAX, ner="off", identity=IdentityConfig(enabled=False)), Vault(ROOT_KEY))
    mediator = Mediator(built.engine, built.verifier)
    try:
        for etype, value, fake in NUMBER_SHOWN.values():
            _learn(built.engine, etype, EntityClass.STRUCT, value, fake)  # as ``_shown`` learns them
        bridge = Bridge(mediator, "token")
        doc = json.dumps({name: value for name, (_, value, _) in NUMBER_SHOWN.items()})
        item = {"text": doc, "kind": "tool_result", "tool": "invoice"}
        shown = bridge._mask({"session": SESSION, "items": [item], "numbers_back": True})[1][0]["text"]
        assert not [value for _, value, _ in NUMBER_SHOWN.values() if value in shown], shown
        for key, (written, back) in NUMBER_ROWS.items():
            token, exact = _js_number(json.loads(written))
            data = {"session": SESSION, "items": [], "json": False, "model": True, "numbers": [token], "exact": [exact],
                    "numbers_back": True}  # fmt: skip
            answer = json.loads(bytes(bridge._rehydrated(data).body))
            [put] = answer["numbers"]
            got = Decimal(put) if put is not None else Decimal(written)
            found[key]["plugin tool"] = _number_cell(written, got, back, list(answer["leftovers"]))
    finally:
        mediator.bridge_executor.shutdown(wait=True)
        mediator.executor.shutdown(wait=True)
        mediator.close()
    return found


# Design section 6's table on each path: a row that comes back, back on every protocol, streamed and whole, and through
# the plugin's tool; one that stays, reported for its reason. Where a call comes as an object (Anthropic's whole
# answer, Gemini's) or through the hook (JavaScript's numbers), its number was written again by a reader: `2.1451e3` is
# the float `2145.1` there, the fake as written, and comes back; JavaScript reads a 19-digit card rounded.
NUMBERS = """
| row | chat streamed | chat whole | responses streamed | responses whole | anthropic streamed | anthropic whole | gemini streamed | gemini whole | plugin tool |
| a | R | R | R | R | R | R | R | R | R |
| b | R | R | R | R | R | R | R | R | R |
| c | number | number | number | number | number | number | number | number | number |
| d | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | R | R | R | R |
| e | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| f | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| g | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| h | R | R | R | R | R | R | R | R | R |
| i | R | R | R | R | R | R | R | R | R |
| j | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| k | R | R | R | R | R | R | R | R | R |
| l | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| m | R | R | R | R | R | R | R | R | R |
"""


def _table(text: str, columns: Sequence[str]) -> dict[str, dict[str, str]]:
    lines = [line.strip().strip("|").split("|") for line in text.strip().splitlines()]
    header, *rows = [[cell.strip() for cell in line] for line in lines]
    assert tuple(header[1:]) == tuple(columns), header
    return {row[0]: dict(zip(columns, row[1:], strict=True)) for row in rows}


MARKED_EXPECTED = _table(MARKED, SLOT_COLUMNS)
NUMBERS_EXPECTED = _table(NUMBERS, NUMBER_COLUMNS)


@pytest.fixture(scope="module")
def marked_matrix() -> dict[str, dict[str, str]]:
    return {kind: {slot: _marked_cell(kind, slot) for slot in SLOT_COLUMNS} for kind in MARKED_KINDS}


@pytest.fixture(scope="module")
def numbers_matrix() -> dict[str, dict[str, str]]:
    return _numbers_matrix()


def test_the_new_tables_have_each_row_once():
    assert list(MARKED_EXPECTED) == list(MARKED_KINDS)
    assert list(NUMBERS_EXPECTED) == list(NUMBER_ROWS) == list(NUMBER_WHAT)


@pytest.mark.parametrize(
    ("kind", "slot"),
    [pytest.param(k, s, id=f"{k}:{s.replace(' ', '-')}") for k in MARKED_KINDS for s in SLOT_COLUMNS],
)
def test_a_marked_value_is_hidden_where_the_table_says(kind, slot, marked_matrix):
    assert marked_matrix[kind][slot] == MARKED_EXPECTED[kind][slot]


@pytest.mark.parametrize(
    ("row", "column"),
    [pytest.param(r, c, id=f"{r}:{c.replace(' ', '-')}") for r in NUMBER_ROWS for c in NUMBER_COLUMNS],
)
def test_a_calls_number_comes_back_where_the_table_says(row, column, numbers_matrix):
    assert numbers_matrix[row][column] == NUMBERS_EXPECTED[row][column]


# --- the table as the documentation reads it ---------------------------------------------------------------------------

WRITTEN = Path(__file__).parents[1] / "data" / "coverage-matrix.md"
LEGEND = """\
# What comes back, what is reported, what is not detected

Written by `tests/integration/test_coverage_matrix.py` (`LATET_WRITE_COVERAGE_MATRIX=1`), which runs each row on each
path; the documentation's table is checked against it. `R`: restored, the value in the model's layout. `R other`:
restored to another customer's value (a wrong `shown`: the leak the n8n node refuses to make). A reason: the
place is reported (`unrestored` on the applications API, `leftovers` on a conversation's exchange and the plugin's
answer). `shown_mismatch`: the text holds a fake its `shown` does not. `-`: not detected. `n/a`: not a case of that
path. A cell marked `*` is a defect the test expects to fail: the table gives what the design says.

Paths: `api`, the applications API's unmask with neither `shown` nor `check` (the exact restore of 0.17); `api check`,
with `"check": true` and no `shown`; `api shown`, with `shown`; `sdk shown`, `latet-client` with `shown`; `stream`, a
conversation's answer streamed through the gateway; `tool call`, a tool call's arguments in that answer; `plugin`, the
Claude Code plugin's restore of the model's text; `plugin tool`, of a tool call's input as the hook of 0.19.0 sends it
(its strings, its objects' keys, and its numbers, each put back where the daemon answers it).
"""


MARKED_LEGEND = """\
A value Latet gave back to an agent (marked), shown to the conversation, written again in each kind of text of a
request, in a project without strict data mode (0.19.0; design section 4): `hidden`, its fake in its place; `stays`, as
written; `n/a`, no such text. `model text`, the model's text in the history; `call string` and `call number`, a string
and a JSON number of a call the model wrote; `tool prose` and `tool number`, a tool's result as text and as a JSON
number; `person`, a person's text; `system`, the system prompt; `tool definition`, a tool's description;
`plugin tool prose`, a tool's result through the Claude Code plugin's bridge. A phone or a card in a person's text, and
a card anywhere, are their detectors' too, as any value is.\
"""
NUMBERS_LEGEND = """\
A fake the model wrote as a JSON number of a tool call (0.19.0; design section 6's table, and a refund), on each
protocol, streamed and whole, and through the plugin's tool input: `R`, the agent's tool gets the value the number is
the fake of; a reason, the number stays as the model wrote it and is reported for it. A call that comes as an object
(Anthropic's whole answer, Gemini's) or through the plugin's hook (JavaScript's numbers) was written again by a reader:
`2.1451e3` is the fake `2145.1` there, and comes back.\
"""


def render() -> str:
    lines = [LEGEND.rstrip()]
    for row in ROWS:
        if row.group:
            lines += ["", f"## {row.group}", "", "| What the model wrote | " + " | ".join(COLUMNS) + " |"]
            lines.append("| --- |" + " --- |" * len(COLUMNS))
        cells = [EXPECTED[row.id][c] + (" *" if (row.id, c) in DEFECTS else "") for c in COLUMNS]
        lines.append(f"| {row.what} | " + " | ".join(cells) + " |")
    lines += ["", "## Marked values, by where they come back", "", MARKED_LEGEND, ""]
    lines += ["| A value given back | " + " | ".join(SLOT_COLUMNS) + " |", "| --- |" + " --- |" * len(SLOT_COLUMNS)]
    for kind, (what, *_) in MARKED_KINDS.items():
        lines.append(f"| {what} | " + " | ".join(MARKED_EXPECTED[kind][c] for c in SLOT_COLUMNS) + " |")
    lines += ["", "## Numbers in a tool call, on each protocol", "", NUMBERS_LEGEND, ""]
    lines += ["| What the model wrote | " + " | ".join(NUMBER_COLUMNS) + " |"]
    lines.append("| --- |" + " --- |" * len(NUMBER_COLUMNS))
    for row, what in NUMBER_WHAT.items():
        lines.append(f"| {what} | " + " | ".join(NUMBERS_EXPECTED[row][c] for c in NUMBER_COLUMNS) + " |")
    defects = sorted(set(DEFECTS.values()))
    if defects:
        lines += ["", "## Defects", ""] + [f"- {text}" for text in defects]
    return "\n".join(lines) + "\n"


def test_the_written_table_is_the_matrix():
    if os.environ.get("LATET_WRITE_COVERAGE_MATRIX") == "1":
        WRITTEN.write_bytes(render().encode())
    assert WRITTEN.read_bytes().decode() == render()
