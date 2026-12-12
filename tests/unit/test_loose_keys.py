"""The loose keys of a fake (its letters and digits, a phone's national number) and the windows of a text that may be
one: what lets a fake the model regrouped (`347 555 1234` for `+39 347 5551234`) be found again."""

import itertools
import random
import re
import sys
import time

from latet.engine import loose
from latet.engine.detectors.ids import ID_TYPES
from latet.engine.loose import (
    _SPAN,
    _TOKEN_CHARACTERS,
    DRAWN_OUT_OF_SCOPE,
    LOOSE_TYPES,
    SEPARATORS_MOST,
    Window,
    _first_start,
    drawn,
    is_separator,
    iter_windows,
    loose_key,
    may_be_key,
    national_key,
    windows,
)
from latet.engine.types import EntityClass
from latet.engine.vault import Entity, loose_keys


def _entity(etype: str, value: str, decoded: bool | None = False) -> Entity:
    """An entry of ``value`` with any fake, found as it is written unless ``decoded`` says otherwise."""
    return Entity("a" * 20, etype, EntityClass.PII, value, "any fake", 0, 0.0, decoded=decoded)


def test_loose_key_drops_separators_and_folds():
    assert loose_key("+39 347 555 1234") == "393475551234"
    assert loose_key("IT60 X054 2811") == "it60x0542811"


def test_national_key_of_a_phone():
    assert national_key("+39 347 555 1234", ["IT"]) == "3475551234"
    assert national_key("+39 06 1234567", ["IT"]) == "061234567"  # the leading zero stays
    assert national_key("3475551234", ["IT"]) is None  # already national: no second key
    assert national_key("not a phone", ["IT"]) is None


def test_national_key_reads_00_as_a_plus_and_a_plus_without_regions():
    assert national_key("0039 347 5551234", ["IT"]) == "3475551234"
    assert national_key("0039 347 555 1234", ["IT"]) == "3475551234"
    assert national_key("+1 202 555 0123", ["IT"]) == "2025550123"


def test_a_phone_without_its_country_code_has_no_national_key_in_any_region():
    # Read in a region, `3475551234` would be a UK number for GB (`0347 555 1234`) and give a key it never had.
    assert national_key("3475551234", ["GB", "IT"]) is None
    assert national_key("1 202 555 0123", ["US"]) is None


def test_drawn_counts_what_the_generator_drew():
    assert drawn(_entity("PHONE", "+39 333 1234567")) == 9  # 12 digits, 3 kept
    assert drawn(_entity("PHONE", "333 1234567")) == 9  # 10 digits, 1 kept
    assert drawn(_entity("IBAN", "IT60X0542811101000000123456")) == 23
    assert drawn(_entity("CREDIT_CARD", "4111 1111 1111 1111")) == 14
    # Fifteen characters drawn, but its month, day and place are no free digits: below the floor out of scope.
    assert drawn(_entity("IT_FISCAL_CODE", "RSSMRA80A01H501U")) == 11


def test_drawn_of_a_vat_number_an_id_by_its_form_and_other_kinds():
    assert drawn(_entity("VAT_NUMBER", "DE123456789")) == 8  # nine digits, the last a check
    assert drawn(_entity("VAT_NUMBER", "CHE-123.456.789 MWST")) == 8  # neither the prefix nor the suffix is drawn
    assert drawn(_entity("LV_PERSONAL_CODE", "321234-56789")) == 8  # the form since 2017: `32`, then drawn digits
    assert drawn(_entity("LV_PERSONAL_CODE", "010180-10006")) == 9  # a dated one: its century is kept
    assert drawn(_entity("FR_NIR", "1 85 05 78 006 084 36")) == 11  # twelve drawn, its month and département bounded
    assert drawn(_entity("EMAIL", "anna@acme.it")) == 0


def test_drawn_of_a_vat_number_leaves_out_the_digits_its_country_computes_or_fixes():
    assert drawn(_entity("VAT_NUMBER", "SE556677889901")) == 9  # the Luhn check and the `01` at the end
    assert drawn(_entity("VAT_NUMBER", "GB123456789")) == 7  # two check digits
    assert drawn(_entity("VAT_NUMBER", "XI123456789")) == 7
    assert drawn(_entity("VAT_NUMBER", "GB123456789012")) == 10  # a branch: the same two checks of the first nine
    assert drawn(_entity("VAT_NUMBER", "LT123456715")) == 7  # the `1` before the check, and the check
    assert drawn(_entity("VAT_NUMBER", "LT123456789112")) == 10
    assert drawn(_entity("VAT_NUMBER", "BE0123456749")) == 8  # two check digits (mod 97)
    assert drawn(_entity("VAT_NUMBER", "LU12345613")) == 6  # two check digits (mod 89)
    assert drawn(_entity("VAT_NUMBER", "IT12345678903")) == 10  # one check digit
    assert drawn(_entity("VAT_NUMBER", "RO1234567890123")) == 11  # twelve but the check, past the cap


def test_number_key_reads_a_number_in_any_grouping():
    """Plan 2's Task 6: a number of strict data mode written with other separators or grouping (`9,974.76`,
    `9.974,76`) has one key, its digits with one `.` before its decimals; None where its separators may be read two
    ways (`9,974`: nine thousand or nine and a fraction), or it is no number (a version, a date, an address, a time)."""
    for written in ("9974.76", "9,974.76", "9.974,76", "9974,76", "€ 9.974,76", "9 974,76", "9'974.76"):
        assert loose.number_key(written) == "9974.76", written
    for written in ("9,974", "9.974", "1.2.3", "09.12.2026", "10.0.0.1", "12:30", "00123", "9,97,476", "1e5"):
        assert loose.number_key(written) is None, written


def test_number_key_of_a_sign_more_groups_and_other_digits():
    assert loose.number_key("-9,974.76") == "9974.76"  # a sign is no part of it
    assert loose.number_key(chr(0x2212) + "9.974,76") == "9974.76"  # nor the minus sign
    assert loose.number_key("1,234,567") == "1234567"  # two group separators: no decimal one
    assert loose.number_key("1.234.567,89") == "1234567.89"
    assert loose.number_key("9" + chr(0x202F) + "974,76") == "9974.76"  # a narrow no-break space
    assert loose.number_key("0,768") == "0.768"  # no group begins with 0
    assert loose.number_key("9974.768") == "9974.768"  # no group has four digits
    assert loose.number_key("9974.76 $") == "9974.76"
    # Digits of another script read as their values (`9,974.76` in full-width digits).
    assert loose.number_key("".join(chr(0xFF10 + int(c)) if c.isdigit() else c for c in "9,974.76")) == "9974.76"
    for written in ("9,974.76.1", "1 234,567.89", "9..974", "9,974,76", "", "-", "9974.76EUR"):
        assert loose.number_key(written) is None, written


def test_only_ibans_and_cards_reach_the_floor_out_of_scope():
    # An id's or a VAT number's characters are not all free (a check, a month, a country's fixed digits), so that none
    # is restored loosely out of scope; an IBAN and a card are.
    assert drawn(_entity("IBAN", "IT60X0542811101000000123456")) >= DRAWN_OUT_OF_SCOPE
    assert drawn(_entity("CREDIT_CARD", "4111 1111 1111 1111")) >= DRAWN_OUT_OF_SCOPE
    vats = ("SE556677889901", "RO1234567890123", "IT12345678903", "GB123456789012", "LT123456789112", "BG1234567890")
    assert all(drawn(_entity("VAT_NUMBER", value)) < DRAWN_OUT_OF_SCOPE for value in vats)
    assert all(drawn(_entity(etype, "1 85 05 78 006 084 36")) < DRAWN_OUT_OF_SCOPE for etype in ID_TYPES)


def test_every_id_type_has_loose_keys_and_a_count_of_drawn_characters():
    assert {"PHONE", "IBAN", "CREDIT_CARD", "VAT_NUMBER", *ID_TYPES} == LOOSE_TYPES
    assert all(drawn(_entity(etype, "010180-10006")) > 0 for etype in ID_TYPES)


def test_a_value_kept_in_escapes_has_no_drawn_characters():
    # Its fake is drawn from what it reads and written in its escapes: the count of the value as written would hold
    # the escapes' digits (10 drawn in `6759%201234%205678`, 14 counted), and the fake's key holds their characters.
    backslash = chr(92)
    json_iban = f"NO93{backslash}u00208601{backslash}u00201117{backslash}u0020947"
    assert drawn(_entity("CREDIT_CARD", "6759%201234%205678", decoded=True)) == 0
    assert drawn(_entity("PHONE", "%2B39%20347%205551234", decoded=True)) == 0
    assert drawn(_entity("IBAN", json_iban, decoded=True)) == 0
    assert drawn(_entity("CREDIT_CARD", "6759%201234%205678", decoded=None)) == 0  # kept before Latet recorded how
    assert drawn(_entity("PHONE", "+39 333 1234567", decoded=False)) == 9  # a `+` found as it is written is a sign


def test_separators():
    assert all(is_separator(c) for c in " \u00a0\u2009\u202f./()-\u2010\u2013\u2014")
    assert not any(is_separator(c) for c in "\n\r\t_:,+a1\u3000")


def test_windows_from_each_token_start():
    found = {w.key for w in windows("chiamare 347 555 1234 o 06 1234567")}
    assert "3475551234" in found and "061234567" in found
    assert all(8 <= len(key) <= 34 for key in found)


def test_a_window_spans_its_text_in_code_points():
    text = "Tél. 347 555 1234"
    assert Window(5, 17, "3475551234") in windows(text)
    assert loose_key(text[5:17]) == "3475551234"


def test_windows_stop_at_three_separators_and_line_breaks():
    assert all(w.key != "3475551234" for w in windows("347 - - 555 1234"))
    assert all(w.key != "3475551234" for w in windows("347 555\n1234"))


def test_two_separators_join_and_three_do_not():
    assert "3475551234" in {w.key for w in windows("(347) 555-1234")}
    assert "3475551234" not in {w.key for w in windows("347 - 555 1234")}
    assert "3475551234" not in {w.key for w in windows("347, 555 1234")}


def test_a_window_holds_8_to_34_letters_and_digits():
    assert "it60x0542811101000000123456" in {w.key for w in windows("IT60 X054 2811 1010 0000 0123 456")}
    seventeen = "1234567890abcdefg"
    assert [(w.start, w.end) for w in windows(f"{seventeen} {seventeen} 1")] == [(0, 17), (0, 35), (18, 35), (18, 37)]
    assert windows("a" * 35) == []
    assert windows("1234567") == []
    assert windows("12345 " * 4) == [
        Window(0, 11, "1234512345"),
        Window(0, 17, "123451234512345"),
        Window(0, 23, "12345123451234512345"),
        Window(6, 17, "1234512345"),
        Window(6, 23, "123451234512345"),
        Window(12, 23, "1234512345"),
    ]


def test_other_scripts_are_no_key():
    # Full-width and Arabic-Indic digits are digits to Python, never to a fake: every fake Latet draws is ASCII.
    full_width = "".join(chr(0xFF10 + int(d)) for d in "3475551234")
    arabic_indic = "".join(chr(0x0660 + int(d)) for d in "3475551234")
    assert full_width.isdigit() and arabic_indic.isdigit()
    assert loose_key(full_width) == "" and loose_key(arabic_indic) == ""
    assert windows(full_width) == [] and windows(arabic_indic) == []


def test_windows_one_at_a_time():
    """``iter_windows`` gives ``windows``' runs in the same order, and reads the text no further than those taken: the
    first thousand of a text of 5.4 million windows (`1 ` 200,000 times, seconds whole) in a moment (Task 7)."""
    for text in (
        "(347) 555-1234 or 347 - 555 1234",
        "12345 " * 4,
        "IT60 X054 2811 1010 0000 0123 456",
        "1-2--3---4" * 9,
    ):
        assert list(iter_windows(text)) == windows(text)
    began = time.monotonic()
    first = list(itertools.islice(iter_windows("1 " * 200_000), 1000))
    assert len(first) == 1000 and first[0] == Window(0, 15, "11111111")
    assert time.monotonic() - began < 0.5


# --- a loose key holds a digit (Task 11b, Ruling R30) -----------------------------------------------------------------

REPLY = (  # an ordinary reply of 115 words, as Task 11b measured it
    "Dear customer, thank you for your message about the invoice for October. We have checked your account and the "
    "payment of 120 euros was received on 14 November. The remaining balance will be charged to the card you gave us, "
    "and you will receive a confirmation by email within two working days. If you would like to change the payment "
    "method, please reply to this message or call our office between nine and five. Your reference number is AB 1234 "
    "5678 and the transfer was sent to IT60 X054 2811 1010 0000 0123 456. Kind regards, the billing team of the "
    "company, who wish you a pleasant week and remain available for any further question."
)


def _every_window(text: str) -> list[Window]:
    """The windows of ``text`` made the plain way, every token start walked to the end of its group, then those that
    may be a key kept: what ``windows`` gives, read another way."""
    tokens = [(m.start(), m.end()) for m in re.finditer(r"[A-Za-z0-9]+", text)]
    found: list[Window] = []
    for first, (start, _) in enumerate(tokens):
        key = ""
        for at in range(first, len(tokens)):
            begin, end = tokens[at]
            gap = text[tokens[at - 1][1] : begin] if at > first else ""
            if len(gap) > 2 or not all(is_separator(c) for c in gap) or len(key) + end - begin > 34:
                break
            key += loose_key(text[begin:end])
            if len(key) >= 8 and may_be_key(key):
                found.append(Window(start, end, key))
    return found


def test_a_loose_key_holds_a_digit():
    """A key without an ASCII digit is none (``may_be_key``): no fake or value has one (``vault.loose_keys``), and no
    window is made of one (``windows``)."""
    assert may_be_key("it60x0542811") and may_be_key("abcdefg1") and not may_be_key("deferredpayment")
    full_width = "".join(chr(0xFF10 + int(d)) for d in "3475")  # digits to Python, no key's
    assert not may_be_key("") and not may_be_key(full_width)
    assert loose_keys("PHONE", "+39 347 555 1234", ["IT"]) == [("393475551234", "full"), ("3475551234", "national")]
    assert loose_keys("IBAN", "IT60 X054 2811 1010 0000 0123 456", []) == [("it60x0542811101000000123456", "full")]
    # A typed field's value of letters alone, and the fake drawn in its shape: no loose key, for either.
    assert loose_keys("IBAN", "OOCGDNMF XJENVAX FPGMSVZ ZMIMEA", []) == []
    assert loose_keys("PHONE", "unavailable on weekends", ["IT"]) == []
    assert loose_keys("IT_FISCAL_CODE", "RSSMRALLALLHLLLX", []) == []  # an omocodic code: letters in its digits' place


def test_windows_without_a_digit_are_not_made():
    """Prose makes no window; a reply's windows are those that hold a digit, 154 of its 569."""
    assert windows("Dear customer, thank you for your message about the invoice for October. Kind regards.") == []
    assert windows("DEFERRED PAYMENT ACCOUNT HOLDER") == []
    found = windows(REPLY)
    assert len(found) == 154 and all(may_be_key(w.key) for w in found)
    keys = {w.key for w in found}
    assert {"it60x0542811101000000123456", "ab12345678", "payment of120".replace(" ", "")} <= keys


def test_windows_are_those_of_the_rule_whatever_the_text():
    """``windows`` against the plain reading (``_every_window``) on texts of every shape: prose with numbers here and
    there, long stretches without a digit (read past at once), tokens longer than a window, separators of every kind."""
    rng = random.Random(11)
    pieces = ["a", "bc", "word", "x" * 40, "1", "23", "456", "7a8", "IT60", "X054", "abcdefghijklmnop", "9" * 36]
    gaps = [" ", "  ", "   ", "-", " - ", ".", "/", "(", ") ", ", ", "\n", chr(0xA0), chr(0x2013), ": "]
    texts = [REPLY, "word " * 300 + "1 2 3 4 5 6 7 8", "a " * 500 + "IT60 X054 2811" + " b" * 500]
    texts += [(", 1, " + "a " * 47) * 20, ("b " * 60 + "a 1, ") * 20, ("c " * 49 + "x" * 30 + "7 ") * 10]
    for _ in range(300):
        texts.append("".join(rng.choice(pieces) + rng.choice(gaps) for _ in range(rng.randrange(1, 120))))
    # Prose with a number now and then, long stretches between: where the reading passes over tokens.
    words = ["a", "of", "word", "the", "x" * 12]
    for _ in range(100):
        texts.append(
            "".join(
                (rng.choice(pieces[4:]) if rng.random() < 0.02 else rng.choice(words)) + rng.choice(gaps[:6])
                for _ in range(rng.randrange(50, 400))
            )
        )
    for text in texts:
        assert windows(text) == _every_window(text), text


def test_a_text_without_digits_is_read_in_a_moment():
    """A start none of whose windows holds a digit is passed over, and a stretch far from any digit is not read token
    by token: megabytes of prose cost a search, and numbers far apart in it no more than their own neighbourhoods."""
    began = time.monotonic()
    assert windows("word " * 1_000_000) == []
    sparse = ("word " * 2_000 + "call 347 555 1234 ") * 100 + "word " * 2_000
    assert len(windows(sparse)) == 100 * len(windows("word " * 30 + "call 347 555 1234 " + "word " * 30)) > 0
    # A lone digit every 99 characters, in no window: the tokens between are passed over, not read one by one.
    assert windows((", 1, " + "a " * 47) * 40_000) == []
    assert time.monotonic() - began < 1.5


def test_short_groups_are_passed_over_unread(monkeypatch):
    """A start with fewer than eight letters and digits joined from it begins no window, nor does any start up to the
    next that has them (``_MAY_START``): groups of short numbers (`a 1, `, `abc 1234, `) are passed over by one search,
    never read token by token. 8 MB of `a 1, ` took 6.6 s read token by token, 0.25 s so (plan 2's Task 3)."""
    real = loose._TOKEN
    read: list[re.Match[str]] = []

    class Counting:
        def finditer(self, text: str, *at: int):
            for found in real.finditer(text, *at):
                read.append(found)
                yield found

    monkeypatch.setattr(loose, "_TOKEN", Counting())
    assert windows("a 1, " * 200_000) == [] and windows("abc 1234, " * 100_000) == []
    assert len(read) <= 2
    read.clear()
    text = "abc 1234, " * 1000 + "call 347 555 1234 " + "a 1, " * 1000
    assert windows(text) == _every_window(text) != []
    assert len(read) < 20


def test_every_separator_may_join_the_letters_of_a_start():
    """``_MAY_START`` passes over no start a window may begin at: every character ``is_separator`` takes is one of the
    characters it lets stand between two letters or digits (more than those, never fewer)."""
    joining = re.compile(loose._JOINING)
    assert all(joining.fullmatch(c) for c in map(chr, range(sys.maxunicode + 1)) if is_separator(c))
    assert not joining.fullmatch("\n") and not joining.fullmatch(",") and not joining.fullmatch("a")


def test_windows_of_short_groups_are_those_of_the_rule():
    """``windows`` against the plain reading (``_every_window``) on texts of groups about as long as a window's least,
    joined and broken by every kind of character: separators (a dash of Unicode's among them), characters past ASCII
    that are none (a letter, a quote), three separators, a comma, a line break."""
    rng = random.Random(23)
    pieces = ["a", "1", "ab", "12", "abc", "123", "a1", "1234", "abcd", "abc1", "1234567", "abcdefg", "12345678"]
    gaps = [" ", "  ", "   ", "-", ".", "/", "()", ", ", "\n", chr(0xA0), chr(0x2014), chr(0xE9), chr(0x2019), "-" * 3]
    for _ in range(3000):
        text = "".join(rng.choice(pieces) + rng.choice(gaps) for _ in range(rng.randrange(1, 40)))
        assert windows(text) == _every_window(text), text


class _Counted(str):
    """A text that counts the characters read of it one at a time (``text[at]``)."""

    reads = 0

    def __getitem__(self, at):  # type: ignore[override]
        self.reads += 1
        return str.__getitem__(self, at)


def _unbounded_first_start(text: str, at: int) -> int:
    """``_first_start`` as phase 1 wrote it, each token before read back whole: the oracle of where it returns."""
    floor = at - _SPAN + 1
    first = at
    while first > 0 and text[first - 1] in _TOKEN_CHARACTERS:
        first -= 1
    while True:
        gap = first
        while gap > 0 and first - gap < SEPARATORS_MOST and is_separator(text[gap - 1]):
            gap -= 1
        if gap == first or gap == 0 or text[gap - 1] not in _TOKEN_CHARACTERS:
            return first
        before = gap - 1
        while before > 0 and text[before - 1] in _TOKEN_CHARACTERS:
            before -= 1
        if before < floor:
            return first
        first = before


def test_the_back_walk_stops_at_its_floor():
    """``_first_start`` reads back from a digit no further than a window may start (``_SPAN`` code points before it,
    and the digit's own token): a token of megabytes joined before the digit's group is not read back whole (an 8 MB
    one took half a second at each digit), and where it returns is where reading it whole returned, on every digit of
    texts whose joined tokens begin around the floor, before it and after it."""
    long = "a" * 1_000_000
    text = _Counted(long + " bcdefghij 12345678")
    at = text.index("1")
    assert _first_start(text, at) == len(long) + 1
    assert text.reads < 3 * _SPAN
    rng = random.Random(5)
    for _ in range(400):
        tokens = [rng.choice(["x" * rng.randrange(1, 120), "ab", "c", "7", "12"]) for _ in range(rng.randrange(1, 30))]
        gaps = [rng.choice([" ", "  ", "-", " - ", ", ", "."]) for _ in tokens]
        built = "".join(token + gap for token, gap in zip(tokens, gaps, strict=True)) + "1234"
        for at, c in enumerate(built):
            if c.isdigit():
                assert _first_start(built, at) == _unbounded_first_start(built, at), (built, at)
