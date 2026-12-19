"""The numbers of a tool call's input the Claude Code plugin restores (plan 2's Task 13, defect D3): the hook sends them
beside the input's strings (``numbers``, each as its JSON text, and ``exact``, whether that text is the model's own
digits), and the daemon checks each for a fake of the conversation the model wrote as a number. None is ever put back
(it would go back to the provider in clear with the conversation, the hook masking a tool input's strings alone, as
the gateway leaves a tool call's JSON numbers as written); one where a fake may be is reported `ambiguous`, and held
under the rule "hold" as a string with a place is. Two cases where the digits are not the fake's as written: a landline
`06...` written as a number loses its leading zero, and a number past 2^53 may have been rounded by the JSON reader."""

from __future__ import annotations

import json
import re
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import HealthCheck, event, given, settings
from hypothesis import strategies as st
from starlette.applications import Starlette
from starlette.testclient import TestClient

from latet.bridge import api
from latet.bridge.api import NUMBERS_CHECKED, STORE_UNAVAILABLE, Bridge
from latet.config import Config, IdentityConfig, Profile
from latet.engine import json_numbers
from latet.engine.build import build
from latet.engine.loose import loose_key
from latet.engine.pipeline import Session
from latet.engine.types import EntityClass
from latet.engine.vault import Entity, Vault
from latet.gateway.mediate import VERIFY, Mediator
from latet.protocols.rewrite import Guard, NumbersBack

from ..conftest import ROOT_KEY
from .test_unmask_checked import _learn
from .test_what_leaves import ANTHROPIC, CLAUDE_CODE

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
    assert found.input(["42", "3.5"], [True, True]) == {
        "items": [],
        "restored": 0,
        "leftovers": {},
        "numbers": [None, None],  # each answered: none put back (0.19.0's Task 13)
    }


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


# --- 0.19.0's Task 13: a number put back, its mark written first -----------------------------------------------------
#
# The hook says that the session's calls put numbers back (``numbers_back``), and the bridge answers each number of a
# tool call's input (``numbers`` of the answer): its value's plain text where design section 6's eight conditions hold
# (the gateway's own test, ``NumbersBack``), else None, the number then reported as before. The bridge gets each number
# as JavaScript writes it (``String(value)``): `2145.1`, `4500` for the model's `4500.0`, `1e+21`.

AMOUNT, AMOUNT_FAKE = "4500.00", "2145.1"  # strict data mode's `DATA`: a tool's amount, whose fake a model writes


class _Marks:
    """A vault's store of marks (its ``on_mark``): each write's ids, noted in ``order`` too, where the answers rendered
    are noted (``_rendered``); ``failing``, it does not answer."""

    def __init__(self, order: list[str]) -> None:
        self.order = order
        self.writes: list[list[str]] = []
        self.failing = False

    def __call__(self, ids: Any) -> list[str]:
        if self.failing:
            raise OSError("the disk is full")
        self.order.append("mark")
        self.writes.append(list(ids))
        return list(ids)


class _Shown:
    """A plugin's bridge whose session a tool's result showed ``AMOUNT``, the mobile and the landline (strict data mode
    masks the amount as ``AMOUNT_FAKE``), the vault writing its marks through ``marks``."""

    def __init__(self, hold: bool = False) -> None:
        self.order: list[str] = []
        self.marks = _Marks(self.order)
        config = Config(profile=Profile.MAX, ner="off", identity=IdentityConfig(enabled=False))
        built = build(config, Vault(ROOT_KEY, on_mark=self.marks))
        self.mediator = Mediator(built.engine, built.verifier)
        self.mediator.leftovers = "hold" if hold else "report"
        self.amount = _learn(built.engine, "DATA", EntityClass.STRUCT, AMOUNT, AMOUNT_FAKE)
        self.phone = _learn(built.engine, "PHONE", EntityClass.PII, MOBILE, MOBILE_FAKE)
        _learn(built.engine, "PHONE", EntityClass.PII, LANDLINE, LANDLINE_FAKE)
        self.bridge = Bridge(self.mediator, "token")
        result = json.dumps({"amount": AMOUNT, "phone": MOBILE, "office": LANDLINE})
        item = {"text": result, "kind": "tool_result", "tool": "invoices"}
        masked = self.bridge._mask({"session": SESSION, "items": [item]})[1][0]["text"]
        assert AMOUNT not in masked and MOBILE not in masked and LANDLINE not in masked, masked
        assert AMOUNT_FAKE in masked, masked

    def data(self, numbers: list[str], **said: Any) -> dict[str, Any]:
        """A tool call's input of ``numbers`` alone, each the model's digits, as the hook sends it, with ``said``."""
        return {
            "session": SESSION,
            "items": [],
            "json": False,
            "model": True,
            "numbers": numbers,
            "exact": [True] * len(numbers),
            **said,
        }

    def call(self, numbers: list[str], **said: Any) -> dict[str, Any]:
        return json.loads(bytes(self.bridge._rehydrated(self.data(numbers, **said)).body))

    def close(self) -> None:
        self.mediator.bridge_executor.shutdown(wait=True)
        self.mediator.executor.shutdown(wait=True)
        self.mediator.close()


@pytest.fixture
def shown():
    found = _Shown()
    yield found
    found.close()


def test_the_bridge_answers_4500_for_2145_1_and_marks_it_first(shown, monkeypatch):
    """The model's `2145.1`, the fake of the amount `4500.00` a tool showed, comes back as `4500`: the value's plain
    text, which the hook writes as the number 4500. Its mark is written before the answer is (``_rendered``). The
    mobile's fake written as its digits comes back as the mobile's digits; a number that is no fake is answered None,
    and nothing of the three is reported."""
    rendered = api._rendered

    def noted(answer: dict[str, Any]) -> Any:
        shown.order.append("answer")
        return rendered(answer)

    monkeypatch.setattr(api, "_rendered", noted)
    answer = shown.call([AMOUNT_FAKE, loose_key(MOBILE_FAKE), "42"], numbers_back=True)
    assert answer["numbers"] == ["4500", loose_key(MOBILE), None]
    assert answer["leftovers"] == {} and answer["restored"] == 2 and "held" not in answer
    assert shown.marks.writes == [sorted([shown.amount.id, shown.phone.id])]
    assert shown.order == ["mark", "answer"]
    # Marked once: the same call again writes no mark, and answers the same.
    assert shown.call([AMOUNT_FAKE], numbers_back=True)["numbers"] == ["4500"]
    assert shown.marks.writes == [sorted([shown.amount.id, shown.phone.id])]


def test_a_mark_that_fails_denies_the_call(shown):
    """A mark the store cannot write answers 503, as a store that does not answer: the plugin denies the call, and
    nothing of the value goes back."""
    shown.marks.failing = True
    with TestClient(Starlette(routes=shown.bridge.routes())) as client:
        answer = client.post(
            "/_latet/engine/v1/rehydrate",
            json=shown.data([AMOUNT_FAKE], numbers_back=True),
            headers={"x-latet-token": "token"},
        )
    assert answer.status_code == 503 and answer.json() == {"error": STORE_UNAVAILABLE}
    assert "4500" not in answer.text and shown.marks.writes == []


@pytest.mark.parametrize("said", [{}, {"numbers_back": False}], ids=["absent", "false"])
def test_an_old_hook_puts_no_number_back(shown, said):
    """A hook older than 0.19.0 says nothing of ``numbers_back`` (an open Claude Code session keeps its hooks after an
    update), and one whose numbers are not written says false: no number is put back, each fake is reported as in
    0.18.0, and nothing is marked."""
    answer = shown.call([AMOUNT_FAKE, loose_key(MOBILE_FAKE), "42"], **said)
    assert answer["numbers"] == [None, None, None]
    assert answer["leftovers"] == {"ambiguous": 2} and answer["restored"] == 0
    assert shown.marks.writes == []


def test_a_number_not_said_to_be_the_models_digits_is_never_put_back(shown):
    """``exact`` false (a whole number past 2^53, or one of more than 15 digits: JavaScript may have rounded it), or not
    given: the number stays, reported, and nothing is marked."""
    data = shown.data([AMOUNT_FAKE, loose_key(MOBILE_FAKE)], numbers_back=True)
    for exact in ([False, False], None):
        given = {**data, "exact": exact} if exact is not None else {k: v for k, v in data.items() if k != "exact"}
        answer = json.loads(bytes(shown.bridge._rehydrated(given).body))
        assert answer["numbers"] == [None, None] and sum(answer["leftovers"].values()) == 2
    assert shown.marks.writes == []


def test_a_call_held_puts_no_number_back_and_marks_nothing():
    """Under the rule "hold" a call with a place is held whole: the landline's fake that lost its leading 0 holds it,
    and the amount beside it, which would come back, is answered None, nothing of it marked."""
    found = _Shown(hold=True)
    try:
        answer = found.call([AMOUNT_FAKE, loose_key(LANDLINE_FAKE).lstrip("0")], numbers_back=True)
        assert answer["held"] and answer["numbers"] == [None, None] and answer["restored"] == 0
        assert found.marks.writes == []
    finally:
        found.close()


def test_with_numbers_put_back_off_the_bridge_puts_none_back(shown, monkeypatch):
    """``json_numbers.NUMBERS_PUT_BACK`` off: the hook's word changes nothing, every number stays as in 0.18.0."""
    monkeypatch.setattr(json_numbers, "NUMBERS_PUT_BACK", False)
    answer = shown.call([AMOUNT_FAKE], numbers_back=True)
    assert answer["numbers"] == [None] and answer["leftovers"] == {"ambiguous": 1}
    assert shown.marks.writes == []


def test_a_number_that_needs_more_decimals_than_javascript_wrote_stays(monkeypatch):
    """Condition 6 on the fake as written: the fake `2145.1` has one decimal, so a value of two decimals (`4500.05`)
    would be a rounding: it stays, reported, whether the model wrote `2145.1` or `2145.10` (JavaScript writes both
    `2145.1`). The step's (*) test reads the fake so too, and never hides the value for it."""
    order: list[str] = []
    config = Config(profile=Profile.MAX, ner="off", identity=IdentityConfig(enabled=False))
    built = build(config, Vault(ROOT_KEY, on_mark=_Marks(order)))
    mediator = Mediator(built.engine, built.verifier)
    try:
        _learn(built.engine, "DATA", EntityClass.STRUCT, "4500.05", AMOUNT_FAKE)
        bridge = Bridge(mediator, "token")
        item = {"text": json.dumps({"amount": "4500.05"}), "kind": "tool_result", "tool": "invoices"}
        bridge._mask({"session": SESSION, "items": [item]})
        data = {"session": SESSION, "items": [], "model": True, "numbers": [AMOUNT_FAKE], "exact": [True]}
        answer = json.loads(bytes(bridge._rehydrated({**data, "numbers_back": True}).body))
        assert answer["numbers"] == [None] and answer["leftovers"] == {"ambiguous": 1} and order == []
    finally:
        mediator.bridge_executor.shutdown(wait=True)
        mediator.executor.shutdown(wait=True)
        mediator.close()


def test_a_screens_restore_answers_no_numbers(shown):
    """A text restored for the screen (no ``model``) answers no ``numbers``: they are a tool input's alone."""
    data = {"session": SESSION, "items": ["ok"], "numbers": [AMOUNT_FAKE], "exact": [True], "numbers_back": True}
    assert "numbers" not in json.loads(bytes(shown.bridge._rehydrated(data).body))
    assert shown.marks.writes == []


# --- Task 13's review, fix round 1: a fake whose decimals end in 0 -----------------------------------------------------
#
# JavaScript writes a number with no zero at the end of its decimals: the model's `2145.10` reaches the bridge as
# `2145.1`, its `2145.0` as `2145`. The step hides a value by the fake as written (design section 4's (*) rule reads
# `2145.10`, two decimals), so the bridge reads the one fake of the conversation that JavaScript's number is, as the fake
# is written; where two fakes of the conversation are that number, which one the model wrote cannot be told, and none is
# put back.


class _Given:
    """A plugin's bridge whose session holds the amounts ``amounts`` (each a value and its fake): a tool's JSON result
    showed them (strict data mode masks each as its fake), and a call's string put each back, which marks it as given
    back. Every mask says that the session's calls put numbers back (``numbers_back``), as the hook says it once its
    switch is on (0.19.0's Task 15). ``marks_on`` false: an API key's vault, which marks nothing. ``given`` false: shown
    alone, never put back, the vault holding no mark."""

    def __init__(self, *amounts: tuple[str, str], marks_on: bool = True, given: bool = True) -> None:
        self.order: list[str] = []
        self.marks = _Marks(self.order)
        config = Config(profile=Profile.MAX, ner="off", identity=IdentityConfig(enabled=False))
        built = build(config, Vault(ROOT_KEY, on_mark=self.marks, marks_on=marks_on))
        self.mediator = Mediator(built.engine, built.verifier)
        self.entities = [_learn(built.engine, "DATA", EntityClass.STRUCT, value, fake) for value, fake in amounts]
        self.bridge = Bridge(self.mediator, "token")
        shown = self.mask(json.dumps({f"amount{n}": value for n, (value, _) in enumerate(amounts)}), "invoices")
        assert json.loads(shown) == {f"amount{n}": fake for n, (_, fake) in enumerate(amounts)}, shown
        for value, fake in amounts if given else ():
            assert self.call([], [f"refund {fake}"])["items"] == [f"refund {value}"]

    def mask(self, text: str, tool: str = "Bash", **said: Any) -> str:
        """A tool's result, masked as the hook says (``said``: ``numbers_back`` true unless it says otherwise)."""
        item = {"text": text, "kind": "tool_result", "tool": tool}
        return self.bridge._mask({"session": SESSION, "items": [item], "numbers_back": True, **said})[1][0]["text"]

    def call(self, numbers: list[str], items: list[str] | None = None, **said: Any) -> dict[str, Any]:
        """A tool call's input: ``items``, its strings, and ``numbers``, each the model's digits as JavaScript writes
        them; ``said`` as for ``mask``."""
        data: dict[str, Any] = {"session": SESSION, "items": items or [], "json": False, "model": True}
        if numbers:
            data |= {"numbers": numbers, "exact": [True] * len(numbers)}
        return json.loads(bytes(self.bridge._rehydrated({**data, "numbers_back": True, **said}).body))

    def close(self) -> None:
        self.mediator.bridge_executor.shutdown(wait=True)
        self.mediator.executor.shutdown(wait=True)
        self.mediator.close()


@pytest.mark.parametrize(
    ("value", "fake", "token"),
    [("4500.05", "2145.10", "2145.1"), ("4500.5", "2145.0", "2145"), ("4500.05", "2145.13", "2145.13")],
    ids=["two decimals, the last 0", "one decimal, 0", "no 0"],
)
def test_a_fake_whose_decimals_end_in_zero_comes_back_from_javascripts_token(value, fake, token):
    """The review's probe (``probe_trailing_zero.py``), with the switch on: the step hides a tool's prose repeat of the
    value given back as its fake as written (`Paid 2145.10 today.`), and the model's call writes that fake as a JSON
    number, which reaches the bridge as JavaScript writes it (`2145.1`): it comes back as the value (`4500.05`), as the
    step's (*) test said it would. Before, the bridge read condition 6 on `2145.1`, one decimal, and the tool got the
    fake where 0.18.0's tool got the value, which the model had copied from the prose left in clear."""
    found = _Given((value, fake))
    try:
        [entity] = found.entities
        assert found.marks.writes == [[entity.id]]  # given back by the call's string
        assert found.mask(f"Paid {value} today.") == f"Paid {fake} today."
        answer = found.call([token])
        assert answer["numbers"] == [value] and answer["leftovers"] == {} and answer["restored"] == 1
    finally:
        found.close()


def test_a_refunds_fake_ending_in_zero_comes_back_with_its_sign():
    """A refund a tool showed (`-4500.05`, its fake `-2145.10`), whose fake the model writes in a call: JavaScript
    sends `-2145.1`, read as the fake as written, its sign kept (condition 3), and the value comes back with its own."""
    found = _Given(("-4500.05", "-2145.10"))
    try:
        answer = found.call(["-2145.1"])
        assert answer["numbers"] == ["-4500.05"] and answer["leftovers"] == {}
    finally:
        found.close()


@pytest.mark.parametrize("marks_on", [True, False], ids=["marked", "strict data mode alone"])
def test_a_refund_a_tool_repeats_in_prose_is_hidden_and_comes_back_with_its_sign(marks_on):
    """Task 13's round 1, on the plugin's bridge: a refund given back (`-4500.05`) that a tool repeats in prose
    (`Paid -4500.05 today.`, the minus sign too) stayed in clear: the step asked whether the fake written there unsigned
    would come back, and condition 3 said no. It asks of the fake with the text's sign now: the prose leaves as
    `-2145.10`, and the call that writes it (`-2145.1`, as JavaScript does) gives the tool `-4500.05`. A refund
    repeated unsigned (`4500.05`) stays: its fake written there would not come back. An API key's vault marks nothing
    (``marks_on`` false): the step has nothing to read, and the prose stays, as in 0.18.0."""
    found = _Given(("-4500.05", "-2145.10"), marks_on=marks_on)
    minus = chr(0x2212)
    try:
        for prose in ("Paid -4500.05 today.", f"Paid {minus}4500.05 today."):
            hidden = prose.replace("4500.05", "2145.10")
            assert found.mask(prose) == (hidden if marks_on else prose), prose
        assert found.mask("Refunded 4500.05 today.") == "Refunded 4500.05 today."
        if marks_on:  # a JSON number, written in place: the fake the one test of both sides asked of, never `-2145.1`
            assert found.mask('{"refund": -4500.05}') == '{"refund": -2145.10}'
        if marks_on:
            answer = found.call(["-2145.1"])
            assert answer["numbers"] == ["-4500.05"] and answer["leftovers"] == {}
    finally:
        found.close()


@pytest.mark.parametrize(("value", "fake"), [("4500.05", "2145.10"), ("-4500.05", "-2145.10")])
def test_strict_data_modes_json_number_leaves_as_its_fake_before_any_mark_on_the_bridge(value, fake):
    """Task 16A's review, Important 1, on the plugin's bridge: in strict data mode, a vault holding no mark yet, a
    tool's JSON result whose fake ends in 0 left as Python's json writes it again (`{"amount":2145.1,"s":1}`). It is
    written in place now, as the gateway writes it: the fake as drawn, the tool's own blanks kept. The model's call
    that writes it reaches the bridge as JavaScript writes it (`2145.1`), and gives the tool the value."""
    found = _Given((value, fake), given=False)
    try:
        assert found.marks.writes == [] and len(found.mediator.engine.vault.marks) == 0
        assert found.mask(f'{{"amount": {value}, "s": 1}}', "invoices") == f'{{"amount": {fake}, "s": 1}}'
        answer = found.call([_javascript(fake)])
        assert answer["numbers"] == [value] and answer["leftovers"] == {} and answer["restored"] == 1
    finally:
        found.close()


def test_a_number_is_read_as_its_fake_as_written_only_where_that_is_its_number():
    """``NumbersBack.as_written`` gives back a fake's number as written only where it is the number JavaScript wrote,
    more decimals to it: a phone whose fake reads as a number with a point (`612.345678`, no layout of a real phone's)
    is read by its digits (`612345678`) as before, never as that other number; a number no fake is, or none of a plain
    form, comes as it was given."""
    phone = Entity("p" + "0" * 19, "PHONE", EntityClass.PII, MOBILE, "612.345678", 0, 0.0)
    amount = Entity("a" + "0" * 19, "DATA", EntityClass.STRUCT, "4500.05", "2145.10", 0, 0.0)
    back = NumbersBack(Session("plugin"), [phone, amount], True, lambda entity_id, written: True)
    assert back.as_written("612345678") == "612345678"
    assert back.as_written("2145.1") == "2145.10" and back.as_written("-2145.1") == "-2145.10"
    assert back.as_written("2145.10") == "2145.10"
    assert back.as_written("42") == "42" and back.as_written("2.1451e3") == "2.1451e3"


def test_an_integer_is_read_as_a_fakes_number_where_the_wire_has_no_integers():
    """JavaScript writes the model's `2145.00` as `2145`, as Gemini's doubles do: the bridge, and the gateway for a
    Gemini call (fix round 2's amendment), read an integer as the one fake whose number it is (`2145.00`, its sign
    kept). The gateway reads Anthropic's call given as an object by Python's numbers, which keep an integer apart from
    a float: it gives the fake's decimals to a token with a point alone (``integers=False``), and an integer is the
    model's own (Task 13's re-review 1, Minor 2)."""
    amount = Entity("a" + "0" * 19, "DATA", EntityClass.STRUCT, "4500.05", "2145.00", 0, 0.0)
    back = NumbersBack(Session("plugin"), [amount], True, lambda entity_id, written: True)
    assert back.as_written("2145") == "2145.00" and back.as_written("-2145") == "-2145.00"
    assert back.as_written("2145", integers=False) == "2145" and back.as_written("-2145", integers=False) == "-2145"
    assert back.as_written("2145.0", integers=False) == "2145.00"
    assert back.as_written("2145.0") == "2145.00"


def test_two_fakes_javascript_writes_alike_put_neither_back():
    """Two amounts of the conversation whose fakes JavaScript writes alike (`2145.10` and `2145.1`): the model's call
    reaches the bridge as `2145.1` whichever it wrote, so neither is put back (fail closed), the number reported as a
    fake left, nothing marked for it."""
    found = _Given(("4500.05", "2145.10"), ("7000.5", "2145.1"))
    try:
        before = list(found.marks.writes)
        answer = found.call(["2145.1"])
        assert answer["numbers"] == [None] and answer["leftovers"] == {"ambiguous": 1} and answer["restored"] == 0
        assert found.marks.writes == before
    finally:
        found.close()


def test_an_api_keys_vault_puts_no_number_back():
    """An API key's vault marks nothing (``Vault.marks_on``; its applications hold both texts), so no number is put
    back as a value (``marking`` is None): every number of the call is answered None, each fake reported."""
    found = _Given(("4500.05", "2145.13"), marks_on=False)
    try:
        answer = found.call(["2145.13", "42"])
        assert answer["numbers"] == [None, None] and answer["leftovers"] == {"ambiguous": 1}
        assert found.marks.writes == []
    finally:
        found.close()


def _javascript(token: str) -> str:
    """A JSON number ``token`` as the hook sends it, JavaScript's ``String(value)`` of the double it reads: the shortest
    digits that read back as it, no zero at the end of its decimals, no point where it is whole. Python's ``repr`` of a
    float writes the same digits; it differs in its exponents alone, which no number drawn here (from 1,000 to under
    10^10) has."""
    text = repr(float(token))
    return text.removesuffix(".0")


@st.composite
def _amounts(draw: st.DrawFn) -> tuple[str, str]:
    """An amount and its fake, strict data mode's: 4 to 9 digits before the point, 1 to 3 decimals; the fake's last
    decimal any digit, 0 among them (``gen_data`` draws 200 of 2,000 two-decimal fakes so), the two of other numbers."""
    whole = str(draw(st.integers(1000, 999_999_999)))
    value = f"{whole}.{draw(st.text('0123456789', min_size=0, max_size=2))}{draw(st.sampled_from('123456789'))}"
    fake_whole = str(draw(st.integers(1000, 999_999_999)))
    fake = f"{fake_whole}.{draw(st.text('0123456789', max_size=2))}{draw(st.sampled_from('0123456789'))}"
    if Decimal(fake) == Decimal(value):
        fake = f"{int(fake_whole) + 1}.{fake.partition('.')[2]}"
    return value, fake


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(amount=_amounts())
def test_every_amount_the_step_hides_comes_back_from_javascripts_token(amount):
    """For random amounts given back (their fakes ending in 0 among them), a tool's prose repeat of the value is hidden
    by the step where its fake, written as a JSON number in a call, would come back (the (*) rule); the model's call
    then writes that fake, which reaches the bridge as JavaScript writes it, and comes back equal in value to the value.
    One the step leaves is one whose fake would not come back: the bridge answers no value for it."""
    value, fake = amount
    found = _Given(amount)
    try:
        prose = found.mask(f"Please settle the balance of {value} before Friday.")
        hidden = re.search(rf"(?<![0-9.,]){re.escape(value)}(?![0-9])", prose) is None  # `1000.7` is in `1000.710`
        event("hidden" if hidden else "stays")
        event("the fake ends in 0" if fake.endswith("0") else "the fake ends in 1 to 9")
        answer = found.call([_javascript(fake)])["numbers"]
        if hidden:
            assert fake in prose, prose
            assert answer != [None] and Decimal(answer[0]) == Decimal(value), (answer, value, fake)
        else:
            assert answer == [None], (answer, value, fake)
    finally:
        found.close()


# --- 0.19.0's Task 15: the hook's final check, its switch on ----------------------------------------------------------
#
# Once the hook says its calls put numbers back (``numbers_back``, its switch on), the last step of masking writes a
# card's or a phone's fake as its digits where a tool repeats one a call put back as a number, and the hook's final
# check (``/verify``) reads its calls' numbers too (``apiSlots``): the model's own, the fake's digits. The gateway lets
# such digits through its final check, each a card's or a phone's fake of the vault that no value claims
# (``mediate._fakes_digits``); the bridge's ``/verify`` does the same (Task 12's review, M3). A card's digits written
# in a JSON number have no blanks, and no other check reads them as a fake.

_REPEATS = {
    "a JSON number": lambda n: json.dumps({"to": int(n), "status": "queued"}),
    "under metadata": lambda n: json.dumps({"metadata": {"to": int(n)}}),
    "a JSON string": lambda n: json.dumps({"to": n}),
    "prose": lambda n: f"Message to {n} queued.",
}


class _Repeated:
    """A plugin's bridge, a project without strict data mode, whose person typed ``value`` (a card or a phone): the
    model's call wrote its fake's digits as a JSON number, which the bridge put back as the value's digits (marked as
    given back), and the tool repeated them (``repeat``). Every call says that the session's calls put numbers back."""

    def __init__(self, value: str, repeat: str) -> None:
        built = build(
            Config(profile=Profile.BALANCED, ner="off", identity=IdentityConfig(enabled=False)), Vault(ROOT_KEY)
        )
        self.mediator = Mediator(built.engine, built.verifier)
        self.vault = built.engine.vault
        self.bridge = Bridge(self.mediator, "token")
        self.prompt = self.masked(f"Send the receipt to {value}, please.", "user_text")
        self.digits = loose_key(value)
        [fake] = [entity.surrogate for entity in self.vault.entities() if entity.original == value]
        self.fake = loose_key(fake)
        data = {"session": SESSION, "items": [], "model": True, "numbers": [self.fake], "exact": [True]}
        answer = json.loads(bytes(self.bridge._rehydrated({**data, "numbers_back": True}).body))
        assert answer["numbers"] == [self.digits], answer
        self.result = self.masked(_REPEATS[repeat](self.digits), "tool_result")
        assert self.digits not in self.result and self.fake in self.result, self.result

    def masked(self, text: str, kind: str) -> str:
        item = {"text": text, "kind": kind, **({"tool": "send"} if kind == "tool_result" else {})}
        return self.bridge._mask({"session": SESSION, "items": [item], "numbers_back": True})[1][0]["text"]

    def verified(self, *slots: tuple[str, str, bool]) -> dict[str, Any]:
        """The hook's final check of ``slots`` (text, kind, from the model), as ``turn.step`` sends it."""
        body = {"session": SESSION, "slots": [{"text": t, "kind": k, "from_model": m} for t, k, m in slots]}
        with TestClient(Starlette(routes=self.bridge.routes())) as client:
            answer = client.post("/_latet/engine/v1/verify", json=body, headers={"x-latet-token": "token"})
        assert answer.status_code == 200, answer.text
        return answer.json()

    def close(self) -> None:
        self.mediator.bridge_executor.shutdown(wait=True)
        self.mediator.executor.shutdown(wait=True)
        self.mediator.close()


@pytest.mark.parametrize("repeat", list(_REPEATS))
@pytest.mark.parametrize("value", [CARD, MOBILE], ids=["card", "phone"])
def test_the_final_check_lets_through_a_fakes_digits_the_step_wrote_and_the_models_call(value, repeat):
    """The person's card or phone, put back as its digits by a call and repeated by the tool: the step wrote its fake's
    digits in the tool's result, and the model's call holds them as a JSON number. The hook's final check of the turn
    after it (the person's text, the call's number, the result) stops nothing: each is a fake of the vault no value
    claims. Before, a card's digits in a JSON number stopped the request, the call's own number with them."""
    found = _Repeated(value, repeat)
    try:
        answer = found.verified(
            (found.prompt, "user_text", False), (found.fake, "tool_input", True), (found.result, "tool_result", False)
        )
        assert answer["blocking"] == [] and answer["inherited"] is False, answer
    finally:
        found.close()


@pytest.mark.parametrize("value", [CARD, MOBILE], ids=["card", "phone"])
def test_a_tools_decimal_holding_the_digits_is_no_phone_on_the_bridge(value):
    """Task 12's review, on the plugin's bridge: a tool's number whose digits, read across its point, after it, or
    before a fraction, are the person's phone's or card's given back leaves as the tool wrote it; the same digits as a
    whole JSON integer (``_Repeated`` masks them so) or an integral float leave as the fake's digits. A card's 16 digits
    left unbroken in a decimal (after its point, before its fraction) are a card all the same: the hook's final check
    (``/verify``) and the daemon's check of the request on the wire each stop it (Task 16A's review, Minor 1), fail
    closed, and neither names the digits."""
    found = _Repeated(value, "a JSON number")
    try:
        digits = found.digits
        for number in (f"{digits[:8]}.{digits[8:]}", f"0.{digits}", f"{digits}.5"):
            result = f'{{"x": {number}, "status": "queued"}}'
            assert found.masked(result, "tool_result") == result, number
            if value != CARD or number == f"{digits[:8]}.{digits[8:]}":
                continue
            answer = found.verified((found.prompt, "user_text", False), (result, "tool_result", False))
            assert [(b["type"], b["kind"]) for b in answer["blocking"]] == [("CREDIT_CARD", "tool_result")], answer
            assert digits not in json.dumps(answer)
            found.result = result
            assert _on_the_wire(found, "queued") == [("CREDIT_CARD", "tool_result")], number
        masked = found.masked(f'{{"x": {digits}.0, "status": "queued"}}', "tool_result")
        assert digits not in masked and f"{found.fake}.0" in masked
    finally:
        found.close()


def test_the_final_check_still_stops_a_card_no_fake_is():
    """Fail closed, as the gateway's: the value's own digits (a call's copy holding the number the hook wrote), and a
    card the vault does not know, each stop the request, wherever the turn holds them; only a fake of the vault's
    passes."""
    found = _Repeated(CARD, "a JSON number")
    try:
        for slot in (
            (found.digits, "tool_input", True),
            (json.dumps({"to": int(found.digits)}), "tool_result", False),
            ("4111111111111111", "tool_input", True),
            (json.dumps({"to": 4111111111111111}), "tool_result", False),
        ):
            answer = found.verified((found.prompt, "user_text", False), slot)
            assert [(b["type"], b["kind"]) for b in answer["blocking"]] == [("CREDIT_CARD", slot[1])], (slot, answer)
            assert found.digits not in json.dumps(answer)
    finally:
        found.close()


# In Claude Code's command line the plugin's daemon also checks each request on the wire, verify-only
# (``Mediator.prepare``'s ``checked_only`` path), as a connected computer's server does: the same allowance there (Task
# 15's review, I2), or the fake's digits the model copied into its call stop every request after.
_WIRE = {**CLAUDE_CODE, "x-claude-code-session-id": SESSION}
_CALL = "toolu_01QmZ2rT9xK4vB1nWcD8eF3h"


def _on_the_wire(found: _Repeated, to: object) -> list[tuple[str, str]]:
    """The request Claude Code sends after the call (``{"to": to}``) and the tool's result as the step masked it,
    checked as the daemon behind the plugin checks it: the types and kinds that stop it."""
    messages = [
        {"role": "user", "content": found.prompt},
        {"role": "assistant", "content": [{"type": "tool_use", "id": _CALL, "name": "send", "input": {"to": to}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": _CALL, "content": found.result}]},
    ]
    raw = json.dumps({"model": "claude-sonnet-4-5", "max_tokens": 10, "messages": messages}).encode()
    prepared = found.mediator.prepare(ANTHROPIC, "POST", "/anthropic/v1/messages", _WIRE, raw)
    assert prepared.mode == VERIFY
    return [(leak.etype, leak.kind.value) for leak in prepared.leaks if leak.blocks]


@pytest.mark.parametrize("value", [CARD, MOBILE], ids=["card", "phone"])
def test_the_daemons_check_behind_the_plugin_lets_through_a_fakes_digits_the_model_copied(value):
    """The person's card or phone, put back by a call and repeated by the tool as a JSON number, which the step wrote as
    its fake's digits: the model's next call holds them as a JSON number, and the daemon's check of the request on the
    wire lets them through, as the plugin's final check does."""
    found = _Repeated(value, "a JSON number")
    try:
        assert _on_the_wire(found, int(found.fake)) == []
        assert _on_the_wire(found, found.fake) == []
    finally:
        found.close()


def test_the_daemons_check_behind_the_plugin_still_stops_a_card_no_fake_is():
    """Fail closed there too: the card's own digits in the call, or a card the vault does not know, stop the request (a
    call's number is read as a text of the body, ``other``; its string as the call's input)."""
    found = _Repeated(CARD, "a JSON number")
    try:
        for to, kind in ((int(found.digits), "other"), (4111111111111111, "other"), ("4111111111111111", "tool_input")):
            assert _on_the_wire(found, to) == [("CREDIT_CARD", kind)], to
    finally:
        found.close()


# --- 0.19.0's Task 15: after the plugin's net stopped ---------------------------------------------------------------
#
# The hook keeps the places it wrote a number in each call, and stops a request whose copy of the call holds another
# number than the model's. It then says, for the rest of the session, that its calls put no number back
# (``numbers_back: false``): the bridge does as it does for a hook older than 0.19.0 (design section 9, step 6).


def test_the_tools_results_after_the_net_stopped_keep_their_numbers():
    """While the calls put numbers back, the step hides the given amount where a tool repeats it, and a call's fake of
    it comes back as the value. After the net stopped, the tools' results keep their numbers, a call's fake stays as
    the model wrote it (reported), and each answer is the one a hook that says nothing of ``numbers_back`` gets."""
    found = _Given(("4500.05", "2145.10"))

    def older(text: str, tool: str) -> str:
        """The same result masked for a hook that says nothing of ``numbers_back``."""
        item = {"text": text, "kind": "tool_result", "tool": tool}
        return found.bridge._mask({"session": SESSION, "items": [item]})[1][0]["text"]

    try:
        assert found.mask("Refund of 4500.05 sent.") == "Refund of 2145.10 sent."
        assert found.mask("Refund of 4500.05 sent.", "WebFetch") == "Refund of 2145.10 sent."
        assert found.call(["2145.1"])["numbers"] == ["4500.05"]
        for text, tool in [("Refund of 4500.05 sent again.", "Bash"), ("Refund of 4500.05 sent at last.", "WebFetch")]:
            assert found.mask(text, tool, numbers_back=False) == text
            assert older(text, tool) == text
        # A JSON result of the project's strict data mode is masked as before, its numbers among its values.
        assert json.loads(found.mask(json.dumps({"refund": 4500.05}), numbers_back=False)) == {"refund": 2145.1}
        answer = found.call(["2145.1"], numbers_back=False)
        assert answer == {"items": [], "restored": 0, "leftovers": {"ambiguous": 1}, "numbers": [None]}
        data = {"session": SESSION, "items": [], "json": False, "model": True, "numbers": ["2145.1"], "exact": [True]}
        assert json.loads(bytes(found.bridge._rehydrated(data).body)) == answer  # an older hook's answer
    finally:
        found.close()
