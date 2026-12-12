"""The numbers of a tool call's input the Claude Code plugin restores (plan 2's Task 13, defect D3): the hook sends them
beside the input's strings (``numbers``, each as its JSON text, and ``exact``, whether that text is the model's own
digits), and the daemon checks each for a fake of the conversation the model wrote as a number. None is ever put back
(it would go back to the provider in clear with the conversation, the hook masking a tool input's strings alone, as
the gateway leaves a tool call's JSON numbers as written); one where a fake may be is reported `ambiguous`, and held
under the rule "hold" as a string with a place is. Two cases where the digits are not the fake's as written: a landline
`06...` written as a number loses its leading zero, and a number past 2^53 may have been rounded by the JSON reader."""

from __future__ import annotations

import json
from typing import Any

import pytest

from latet.bridge.api import NUMBERS_CHECKED, Bridge
from latet.config import Config, IdentityConfig
from latet.engine.build import build
from latet.engine.loose import loose_key
from latet.engine.types import EntityClass
from latet.engine.vault import Vault
from latet.gateway.mediate import Mediator
from latet.protocols.rewrite import Guard

from ..conftest import ROOT_KEY
from .test_unmask_checked import _learn

SESSION = "6a1f0c2e-3b4d-4e5f-8a9b-0c1d2e3f4a5b"
MOBILE, MOBILE_FAKE = "+39 338 914 0233", "+39 313 697 6854"
LANDLINE, LANDLINE_FAKE = "06 1234 5678", "06 9876 5432"  # a landline of Rome, as Italians write it: its 0 is a digit
CARD, CARD_FAKE = "4539 1488 0343 6467", "4987 0375 0819 0726"  # 16 digits under 2^53: read exactly
LONG, LONG_FAKE = "6011 0009 9013 9424 127", "6011 5555 4444 3333 111"  # 19 digits: past 2^53
PROMPT = f"Customer phone {MOBILE}, office {LANDLINE}, card {CARD}, store card {LONG}."


class _Plugin:
    def __init__(self, hold: bool) -> None:
        built = build(Config(ner="off", identity=IdentityConfig(enabled=False)), Vault(ROOT_KEY))
        self.mediator = Mediator(built.engine, built.verifier)
        self.mediator.leftovers = "hold" if hold else "report"
        for value, fake in ((MOBILE, MOBILE_FAKE), (LANDLINE, LANDLINE_FAKE)):
            _learn(built.engine, "PHONE", EntityClass.PII, value, fake)
        for value, fake in ((CARD, CARD_FAKE), (LONG, LONG_FAKE)):
            _learn(built.engine, "CREDIT_CARD", EntityClass.PII, value, fake)
        self.bridge = Bridge(self.mediator, "token")
        masked = self.bridge._mask({"session": SESSION, "items": [{"text": PROMPT, "kind": "user_text"}]})[1]
        assert all(value not in masked[0]["text"] for value in (MOBILE, LANDLINE, CARD, LONG)), masked

    def input(self, numbers: list[str], exact: list[bool] | None = None, items: list[str] | None = None) -> Any:
        """The answer to a tool call's input as the hook sends it: its strings (``items``) and its numbers."""
        data: dict[str, Any] = {"session": SESSION, "items": items or [], "json": False, "model": True}
        data["numbers"] = numbers
        if exact is not None:
            data["exact"] = exact
        return json.loads(bytes(self.bridge._rehydrated(data).body))

    def close(self) -> None:
        self.mediator.bridge_executor.shutdown(wait=True)
        self.mediator.executor.shutdown(wait=True)
        self.mediator.close()


@pytest.fixture(params=[False, True], ids=["report", "hold"])
def plugin(request):
    found = _Plugin(request.param)
    yield found, request.param
    found.close()


def _js(number: int) -> str:
    """``String(value)`` in JavaScript of a whole number the JSON reader read from ``number``'s digits: the nearest
    double, written with its shortest digits."""
    # Python's repr is the shortest round trip too (`6.011555544443333e+18`); JavaScript writes it in full below 1e21.
    mantissa, _, exponent = repr(float(number)).partition("e")
    if not exponent:
        return str(int(float(number)))
    digits = mantissa.replace(".", "")
    return digits + "0" * (int(exponent) + 1 - len(digits))


def test_a_phone_written_as_a_number_is_reported_never_restored(plugin):
    """The fake mobile written as a JSON number (its full key, `393136976854`): the model's digits, exact; left as
    written and reported, held under hold; a number that is no fake passes, unreported."""
    found, hold = plugin
    number = loose_key(MOBILE_FAKE)
    answer = found.input([number, "42"], [True, True])
    assert answer["leftovers"] == {"ambiguous": 1}
    assert answer["restored"] == 0
    assert ("held" in answer) is hold
    assert found.input(["42", "3.5"], [True, True]) == {"items": [], "restored": 0, "leftovers": {}}


def test_a_landline_that_lost_its_leading_zero_is_reported(plugin):
    """Owner's case 1: `06 9876 5432` written as the JSON number `698765432` (JSON writes no leading zero): its digits
    are the fake's key but for its zero; reported, never restored (the value's own zero could not be written either)."""
    found, hold = plugin
    whole = loose_key(LANDLINE_FAKE)
    assert whole.startswith("0")
    answer = found.input([whole.lstrip("0")], [True])
    assert answer["leftovers"] and set(answer["leftovers"]) <= {"ambiguous", "digits"}
    assert answer["restored"] == 0 and ("held" in answer) is hold


def test_a_card_past_two_to_the_53_is_reported_by_its_value(plugin):
    """Owner's case 2: a card of 19 digits written as a JSON number is past 2^53: Claude Code's JSON reader rounds it
    (`6011555544443333111` reads as 6011555544443333000), so the hook says its digits are not exact; the number equal to
    the fake's key as a number is reported, never restored, held under hold. A card of 16 digits (under 2^53) is read
    exactly, and reported as the mobile is."""
    found, hold = plugin
    rounded = _js(int(loose_key(LONG_FAKE)))
    assert rounded != loose_key(LONG_FAKE) and float(rounded) == float(loose_key(LONG_FAKE))
    answer = found.input([rounded], [False])
    assert answer["leftovers"] == {"ambiguous": 1} and answer["restored"] == 0 and ("held" in answer) is hold
    # Not said exact (an older hook, or `exact` lost): read as possibly rounded, the same.
    assert found.input([rounded])["leftovers"] == {"ambiguous": 1}
    # Another number past 2^53 near it, not the fake's: nothing.
    assert found.input([_js(int(loose_key(LONG_FAKE)) + 10**6)], [False])["leftovers"] == {}
    answer = found.input([loose_key(CARD_FAKE)], [True])
    assert answer["leftovers"] == {"ambiguous": 1} and ("held" in answer) is hold


def test_a_number_the_hook_did_not_write_as_a_json_number_is_not_checked(plugin):
    """Fail closed: a `numbers` entry that is no JSON number, or `numbers` given as no list, is `not-checked`."""
    found, hold = plugin
    answer = found.input(["12 34"], [True])
    assert answer["leftovers"] == {"not-checked": 1} and ("held" in answer) is hold
    data = {"session": SESSION, "items": [], "json": False, "model": True, "numbers": "393136976854"}
    assert json.loads(bytes(found.bridge._rehydrated(data).body))["leftovers"] == {"not-checked": 1}


def test_a_tool_inputs_strings_and_numbers_are_restored_and_checked_together(plugin):
    """The strings still come back; the number beside them is reported, and under hold the whole call is held (its
    items given back as they came, nothing restored)."""
    found, hold = plugin
    text = f"call {MOBILE_FAKE}"
    answer = found.input([loose_key(MOBILE_FAKE)], [True], items=[text])
    if hold:
        assert answer["items"] == [text] and answer["held"] == ["ambiguous"]
    else:
        assert answer["items"] == [f"call {MOBILE}"] and answer["restored"] == 1
    assert answer["leftovers"] == {"ambiguous": 1}


def test_numbers_past_the_ceiling_are_one_block_not_checked(plugin):
    """Final review, agent I2: the numbers of one tool input are checked up to ``NUMBERS_CHECKED``; past it one block
    `not-checked` stands for the rest: reported under report (never a denial), held under hold. A fake among the
    numbers checked is still found."""
    found, hold = plugin
    numbers = [str(n * 7 + 13) for n in range(NUMBERS_CHECKED + 5)]
    answer = found.input(numbers, [True] * len(numbers))
    assert answer["leftovers"] == {"not-checked": 1} and ("held" in answer) is hold
    answer = found.input(numbers[:NUMBERS_CHECKED], [True] * NUMBERS_CHECKED)
    assert answer["leftovers"] == {} and "held" not in answer
    numbers[3] = loose_key(MOBILE_FAKE)
    assert found.input(numbers, [True] * len(numbers))["leftovers"] == {"ambiguous": 1, "not-checked": 1}


@pytest.mark.parametrize("hold", [False, True], ids=["report", "hold"])
def test_a_conversation_with_no_fake_of_digits_reads_its_numbers_for_their_form_alone(monkeypatch, hold):
    """Final review, agent I2: no fake of the conversation holds a digit (a person alone), so no number of a tool input
    may be one: none is checked, however many, and nothing is reported or held; one that is no JSON number still is
    `not-checked`."""
    built = build(Config(ner="off", identity=IdentityConfig(enabled=False)), Vault(ROOT_KEY))
    mediator = Mediator(built.engine, built.verifier)
    mediator.leftovers = "hold" if hold else "report"
    _learn(built.engine, "PERSON", EntityClass.NER, "Mario Rossi", "Ettore Zanardi")
    bridge = Bridge(mediator, "token")
    bridge._mask({"session": SESSION, "items": [{"text": "Write to Mario Rossi.", "kind": "user_text"}]})

    def never(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a number checked")

    monkeypatch.setattr(Guard, "checked", never)
    try:
        numbers = [str(n) for n in range(NUMBERS_CHECKED * 3)]
        data = {"session": SESSION, "items": [], "json": False, "model": True, "numbers": numbers}
        answer = json.loads(bytes(bridge._rehydrated({**data, "exact": [True] * len(numbers)}).body))
        assert answer["leftovers"] == {} and "held" not in answer
        answer = json.loads(bytes(bridge._rehydrated({**data, "numbers": ["12 34"], "exact": [True]}).body))
        assert answer["leftovers"] == {"not-checked": 1} and ("held" in answer) is hold
    finally:
        mediator.bridge_executor.shutdown(wait=True)
        mediator.executor.shutdown(wait=True)
        mediator.close()


def test_screen_only_restores_never_read_numbers():
    """A text restored for the screen (no ``model``) carries no numbers: they are a tool input's alone."""
    found = _Plugin(False)
    try:
        data = {"session": SESSION, "items": ["ok"], "numbers": [loose_key(MOBILE_FAKE)], "exact": [True]}
        assert json.loads(bytes(found.bridge._rehydrated(data).body))["leftovers"] == {}
    finally:
        found.close()


def test_a_launch_credential_among_the_numbers_is_screened_when_the_tables_cannot_be_made(plugin, monkeypatch):
    """The screen of a tool input's numbers for a launch credential never depends on whether the conversation's guard
    tables could be made (the fairness fix's re-review, N1): with them failing, a `numbers` entry that holds one is
    refused as it is when they are made."""
    found, _ = plugin
    launch = "latet_lk_" + "A" * 43
    data = {"session": SESSION, "items": [], "json": False, "model": True, "numbers": [launch], "exact": [True]}

    def outcome() -> str:
        try:
            response = found.bridge._rehydrated(dict(data))
        except Exception as error:
            return type(error).__name__
        return f"{response.status_code} {launch in bytes(response.body).decode()}"

    made = outcome()
    assert made == "_ProtectedRequest"  # refused, as a launch credential in a tool input is

    def failing(self, regions):
        raise RuntimeError("tables")

    scope = type(found.mediator.engine.guard_scope(found.mediator.engine.session(SESSION)))
    monkeypatch.setattr(scope, "tables", failing)
    assert outcome() == made
