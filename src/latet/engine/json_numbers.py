"""The numbers of a model's tool calls (design section 6).

``KNOWN_PORTS``: the ports people write by themselves, a server's or a tool's default (`5432`, `8080`, `11434`). A plain
number's new fake never reads as one (``surrogates.generators.gen_data``), nor as a multiple of 100, a power of 2 or a
year from 1900 to 2100: a model's own `"port": 8080` must never be the fake of an id of the conversation, put back as
that id with no report. More than 8,500 of the 9,000 integers of 4 digits are left, the design's figure
(``tests/unit/test_number_fakes.py`` holds the list to it).

``plain`` and ``from_float``: how a number of a model's call is read (the request side, 0.19.0's Task 10). Every number
of the call, read from its token or from Python's float with its exponent applied, is read by the last step of masking
as its plain value, the zeros that end its decimals gone: `4500.0`, `4500.00` and `4.5e3` are one value, and
`393389140233.0` is the digits of a phone. One written with a point or an exponent keeps a point (`4500.0`): an amount
by its token, never the plain integer `4500` (``protocols.base.plain_number``).

``comes_back`` and ``puts_back``: the answer side (0.19.0's Task 11). A JSON number of a tool call that holds a fake of
the conversation is put back as its value where the eight conditions of design section 6 all hold, else it stays as the
model wrote it and is reported. The step asks the same test (``puts_back``) of the numbers a person or a tool writes
(the (*) rule of design section 4, Task 12): it hides one only where a call would put it back. ``NUMBERS_PUT_BACK``
holds both sides: off, every number stays as in 0.18.0.

The generator reads this module, and the vault imports the generator: what this module imports at its top stays clear
of both (``engine.vault``, ``engine.surrogates``), an entry or a session named for the type checker alone, so that
either can be imported first; what reads an entry imports what it needs where it runs."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Container, Iterable, Iterator
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from latet.engine.pipeline import Session
    from latet.engine.vault import Entity

# Whether a JSON number of a model's tool call is put back as the value whose fake it holds (design section 6), and the
# step hides, by the same test, the numbers a person or a tool writes (the (*) rule of design section 4): one switch for
# both sides, so that no number is hidden that a call cannot put back. Read where it is asked, never copied: while it is
# False each number stays as in 0.18.0, as the model wrote it and reported, and the step hides none.
NUMBERS_PUT_BACK: bool = True

# By the kind of service each is the default of. Those another of the rules leaves out already (`3000`, a multiple of
# 100; `2049`, a year) are named too, so that the list reads whole.
KNOWN_PORTS: frozenset[int] = frozenset(
    {
        # The Internet's own services.
        20, 21, 22, 23, 25, 53, 67, 68, 69, 80, 88, 110, 119, 123, 135, 137, 138, 139, 143, 161, 162, 179, 389, 443,
        445, 465, 514, 554, 587, 631, 636, 853, 873, 989, 990, 993, 995, 1080, 1194, 1723, 1812, 1813, 2049, 2222,
        2525, 3389, 3478, 5060, 5061, 5222, 5353, 5985, 5986, 6667, 6697, 9050, 51820,
        # Databases, caches and queues.
        1433, 1434, 1521, 1883, 2181, 2379, 2380, 3306, 4222, 4369, 5432, 5433, 5672, 5984, 6333, 6334, 6379, 6380,
        6432, 7474, 7687, 8086, 8091, 8529, 8883, 8983, 9042, 9092, 9200, 9300, 11211, 15672, 19530, 26257, 27017,
        27018, 27019, 28015, 61616,
        # Development servers and their tools.
        1025, 1234, 1313, 1337, 2345, 3000, 3001, 4000, 4040, 4173, 4200, 4321, 4443, 4444, 4566, 4567, 5000, 5001,
        5005, 5050, 5173, 5174, 5500, 5555, 5678, 6006, 6274, 6277, 7860, 8000, 8001, 8008, 8025, 8069, 8080, 8081,
        8082, 8088, 8090, 8188, 8443, 8501, 8787, 8888, 9000, 9001, 9003, 9222, 9229, 9443, 9999, 11434,
        # Containers, clusters and their monitoring.
        2375, 2376, 2377, 3128, 3690, 4317, 4318, 5044, 5601, 6443, 7001, 7077, 7233, 8089, 8096, 8123, 8161, 8265,
        8333, 8384, 8545, 8761, 9090, 9091, 9093, 9100, 9411, 9418, 10250, 16686, 25565, 32400, 50051,
        # Latet's own.
        5283,
    }
)  # fmt: skip


# Condition 2's plain token: ASCII digits alone (a digit of another script, which ``loose.number_key`` reads as its
# ASCII digit, is no plain token), a `-` its only sign, no exponent, no zero before another digit at its start.
_PLAIN = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?")


def plain(token: str) -> str | None:
    """The plain value of ``token`` (design section 6, condition 2: the token is `-?(0|[1-9][0-9]*)(\\.[0-9]+)?`, as
    written), the zeros that end its decimals gone (`4500` for `4500.0`, `2145.1` for `2145.10`); None where the token
    is no plain number (an exponent, a `+`, a leading zero, a separator, a blank, a digit of another script)."""
    if _PLAIN.fullmatch(token) is None:
        return None
    whole, _, decimals = token.partition(".")
    decimals = decimals.rstrip("0")
    return f"{whole}.{decimals}" if decimals else whole


def from_float(value: float) -> str:
    """Python's ``value`` as the token it is (``Decimal(repr(value))``), its exponent applied: `4500.0` for 4.5e3,
    `100000000000000000000` for 1e20, `0.00000015` for 1.5e-07, `393389140233.0` for 3.93389140233e11; `NaN`,
    `Infinity` or `-Infinity` for those (no plain value: ``plain`` gives None). A double's repr holds 17 significant
    digits at most and an exponent of 308 at most: some 330 characters, never more."""
    return format(Decimal(repr(value)), "f")


# Condition 5: what a double holds exactly, an integer to 2^53, else 15 significant digits down to 10^-15.
_EXACT_INTEGER = 2**53
_EXACT_DIGITS = 15
_EXACT_SMALLEST = Decimal("1e-15")
# The kinds whose fake a model writes as a JSON number of its digits alone (a phone's, with its country code or without
# it; a card's): put back as the value's digits, read by its loose key (``loose.loose_key``, ``loose.national_key``).
_DIGITS_TYPES = frozenset({"PHONE", "CREDIT_CARD"})
_ASCII_DIGITS = frozenset("0123456789")
_MINUS = frozenset("-\u2212")
# The exponent a JSON number of a call is read with, at most, where none of its fakes' restores matched it
# (``fake_of``): a fake's number is a few dozen digits at most, and `1e999999999` is no string to write out.
_EXPONENT_MOST = 40
_JSON_TOKEN = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][-+]?[0-9]+)?")  # a JSON number, ASCII digits alone


def _negative(text: str) -> bool:
    """Whether ``text``, a fake or a value as written, is a negative number: the first character that is no blank and no
    currency sign is a `-` or the minus sign."""
    for c in text:
        if c.isspace() or unicodedata.category(c) == "Sc":
            continue
        return c in _MINUS
    return False


def _digits(number: str) -> int:
    """How many digits ``number`` (a plain value without its sign, ``plain``) has."""
    return len(number) - ("." in number)


def _exact(number: str) -> bool:
    """Condition 5: whether ``number`` (a plain value without its sign) keeps its value as a double: an integer up to
    2^53, else of 15 significant digits at most and 10^-15 or more."""
    whole, _, decimals = number.partition(".")
    if not decimals:  # read as an int where it may be one: 2^53 has 16 digits, and Python reads 4,300 at most
        return len(whole) <= len(str(_EXACT_INTEGER)) and int(whole) <= _EXACT_INTEGER
    return len((whole + decimals).lstrip("0")) <= _EXACT_DIGITS and Decimal(number) >= _EXACT_SMALLEST


def comes_back(token: str, entity: Entity, others: Container[str]) -> str | None:
    """What a JSON number of a model's tool call, ``token`` as written, is put back as, where it holds ``entity``'s
    fake (design section 6, conditions 1 to 7; condition 1, that ``token`` is a whole number token of the document or an
    object's number leaf, is its reader's): the value written as a JSON number, or None where it stays as written.

    2. ``token`` and the value are plain (``plain``: ASCII digits, a `-` the only sign, no exponent, no zero before a
       digit at the start); a value written in another script, or that would begin with a zero (a landline's
       `0644556677`), is none.
    3. ``token``'s sign is the fake's as written; the value is written with its own.
    4. Both have ``loose.DATA_NUMBER_DIGITS`` digits or more, the zeros that end their decimals not counted.
    5. Both keep their value as a double (``_exact``).
    6. The value is written with the model's count of decimals (`4500.00` for `2145.10`), where that holds it exactly:
       one that needs more (`4500.05` for `2145.1`) would be a rounding, and stays.
    7. The value is no number of another fake of the conversation (``others``, ``fake_numbers``): the agent would send
       back a number the next request reads as that fake.

    What it reads as (rule 8 is its caller's): a `DATA` number by its value (``vault.data_number``: `2145.1` and
    `2145.10` for the fake `2145.1`); a phone's digits with its country code or without it, a card's digits
    (``loose.loose_key``, ``loose.national_key``). Nothing else is a number put back."""
    from latet.engine.loose import DATA_NUMBER_DIGITS, loose_key, national_key, number_key, number_value
    from latet.engine.vault import as_read, data_number

    read = plain(token)
    if read is None:
        return None
    negative, number = read.startswith("-"), read.removeprefix("-")
    fake, value = as_read(entity)
    if any(c.isdecimal() and c not in _ASCII_DIGITS for c in value):
        return None  # condition 2: a digit of another script is no plain value
    if entity.etype == "DATA":
        key = data_number(entity)
        if key is None or number_value(key) != number or _negative(fake) != negative:
            return None
        found = number_key(value)
        if found is None:
            return None
        back, sign = number_value(found), "-" if _negative(value) else ""
    elif entity.etype in _DIGITS_TYPES:
        if negative or "." in token:
            return None  # a phone or a card is digits alone
        if token == loose_key(fake):
            back = loose_key(value)
        elif entity.etype == "PHONE" and token == national_key(fake, ()):
            back = national_key(value, ()) or ""
        else:
            return None
        sign = ""
    else:
        return None
    if _PLAIN.fullmatch(back) is None or back.startswith("-"):
        return None  # condition 2, the value's
    if _digits(number) < DATA_NUMBER_DIGITS or _digits(back) < DATA_NUMBER_DIGITS:
        return None  # condition 4
    if not (_exact(number) and _exact(back)):
        return None  # condition 5
    places = len(token.partition(".")[2])
    whole, _, decimals = back.partition(".")
    if len(decimals) > places:
        return None  # condition 6
    if back in others:
        return None  # condition 7
    return f"{sign}{whole}.{decimals.ljust(places, '0')}" if places else f"{sign}{whole}"


def puts_back(token: str, entity: Entity, session: Session, others: Container[str], numbers_back: bool) -> bool:
    """Whether a JSON number ``token`` of a tool call of ``session``'s answer that holds ``entity``'s fake is put back
    (``comes_back``): the (*) rule of design section 4, one test that the step and the answer side both ask. Never
    while ``NUMBERS_PUT_BACK`` is off, where the request says its calls put no number back (``numbers_back``: Gemini's
    arguments streamed in pieces, a plugin's hook that says no), or in a call that is no conversation Latet keeps (an
    application's, ``Session.kept``), whose values are never marked as given back."""
    return NUMBERS_PUT_BACK and numbers_back and session.kept and comes_back(token, entity, others) is not None


def fake_numbers(entities: Iterable[Entity]) -> dict[str, str]:
    """The numbers the fakes of ``entities`` (a conversation's) are, each without its sign and the zeros that end its
    decimals, with the id of the first fake that is it: what each reads as (``loose.number_readings``, as the step reads
    a conversation's fakes), and the digits alone of a fake of ``loose.LOOSE_TYPES`` that is digits and separators (a
    phone's, its national number too, a card's; the zeros that begin it gone, as a JSON number writes it). Condition 7
    of ``comes_back``, and what a JSON number no restore matched is reported by (``number_fake``)."""
    return number_tables(entities)[0]


def shared_numbers(entities: Iterable[Entity]) -> frozenset[str]:
    """The numbers of ``fake_numbers`` that the fakes of two entities of ``entities`` or more read as (`2145.1` for
    the fakes `2145.10` and `2145.1`): a reader that writes a number again without the zeros that end its decimals
    (JavaScript's ``String(value)``, the plugin's) writes both alike, and which one the model wrote cannot be told
    (``rewrite.NumbersBack.as_written``)."""
    return number_tables(entities)[1]


def number_tables(entities: Iterable[Entity]) -> tuple[dict[str, str], frozenset[str]]:
    """``fake_numbers`` and ``shared_numbers`` of ``entities``, made in one pass over what their fakes read as: a
    conversation's guard makes both (``ConversationScope``)."""
    first: dict[str, str] = {}
    shared: set[str] = set()
    for number, entity_id in _fake_readings(entities):
        if first.setdefault(number, entity_id) != entity_id:
            shared.add(number)
    return first, frozenset(shared)


def _fake_readings(entities: Iterable[Entity]) -> Iterator[tuple[str, str]]:
    """Each number a fake of ``entities`` reads as (``fake_numbers``), with its entity's id, in their order."""
    from latet.engine.loose import LOOSE_TYPES, loose_key, national_key, number_readings, number_value
    from latet.engine.vault import as_read

    for entity in entities:
        fake, _ = as_read(entity)
        if not any(c.isdigit() for c in fake):
            continue
        for reading in number_readings(fake):
            yield number_value(reading), entity.id
        if entity.etype not in LOOSE_TYPES:
            continue  # a `DATA` number's digits without its point are another number
        keys = [loose_key(fake)]
        if entity.etype == "PHONE":
            keys.append(national_key(fake, ()) or "")
        for key in keys:
            if key.isdigit() and key.isascii():
                yield key.lstrip("0") or "0", entity.id


def number_fake(token: str, fakes: dict[str, str]) -> str | None:
    """The id of the fake of ``fakes`` (``fake_numbers``) that ``token``, a JSON number of a call as written, reads as
    by its value, its exponent applied (`2.1451e3` for `2145.1`) and its sign not read; None where it reads as none, or
    is no JSON number."""
    if _JSON_TOKEN.fullmatch(token) is None:
        return None
    try:
        value = abs(Decimal(token))
    except InvalidOperation:  # pragma: no cover - a JSON number token always reads
        return None
    if abs(value.adjusted()) > _EXPONENT_MOST:
        return None
    read = plain(format(value, "f"))
    return fakes.get(read) if read is not None else None
