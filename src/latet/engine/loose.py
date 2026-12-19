"""Loose forms of a fake: the letters and digits a model keeps when it regroups one (`347 555 1234` for
`+39 347 5551234`, `it60x054...` for an IBAN in groups of four).

A fake of the kinds of ``LOOSE_TYPES`` has a loose key, its ASCII letters and digits in order, folded to one case
(``loose_key``), and a phone a second one, its national number without the country code (``national_key``). A text's
``windows`` are the runs of letters and digits in it that may be such a key. ``drawn`` counts the characters of a fake
its generator drew at random, which decides where a loose key may be restored (the floors below).

A `DATA` fake of strict data mode that is a number (`9974.76`) is found by its value instead (``number_key``), whatever
separators and grouping the model writes it with (`9,974.76`, `9.974,76`), in a text's runs that may be a number
(``number_runs``), and put back in the model's layout (``number_like``).
"""

from __future__ import annotations

import bisect
import collections
import itertools
import re
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

import phonenumbers

from latet.engine.anchors import _folded
from latet.engine.detectors.ids import ID_TYPES

if TYPE_CHECKING:
    # Only for the annotations: engine/vault.py imports this module, so importing it here would make a cycle.
    from latet.engine.vault import Entity

# The kinds whose fake is a string of letters and digits that people regroup. Not secrets (an agent copies them), IP
# addresses, e-mail addresses (their case forms exist already) or words.
LOOSE_TYPES: frozenset[str] = frozenset({"PHONE", "IBAN", "CREDIT_CARD", "VAT_NUMBER", *ID_TYPES})

KeyKind = Literal["full", "national"]

# The version of how loose keys are made, kept with each key a server's vault holds: a change of ``loose_key``,
# ``national_key`` or ``LOOSE_TYPES`` raises it, and the keys are written again.
LOOSE_VERSION = 1

DRAWN_IN_SCOPE = 8  # characters drawn at random a fake needs, at least, to be restored by a loose key
DRAWN_OUT_OF_SCOPE = 12  # the same for a fake not in the text the model was shown (by its full key only, not a phone)
SEPARATORS_MOST = 2  # separators between two letters or digits of a loose key, at most
SPAN_TIMES = 3  # a loose match spans at most this many times its key's length
WINDOW_SHORTEST = 8  # letters and digits of a window (``windows``), at least
WINDOW_LONGEST = 34  # and at most: an IBAN's longest
PART_SHORTEST = 3  # letters of a part of a person's fake (`Luca` of `Luca Ferri`) looked for, at least

# The separators but the dashes (``is_separator``): the space, the no-break, thin and narrow no-break ones, and signs.
_SEPARATORS = frozenset(" \u00a0\u2009\u202f./()")
_TOKEN = re.compile(r"[A-Za-z0-9]+")
_TOKEN_CHARACTERS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789")
_DIGIT = re.compile(r"[0-9]")
_NOT_KEY = re.compile(r"[^0-9A-Za-z]+")  # every character but an ASCII letter or digit (``loose_key``)
# The most code points a window spans: ``WINDOW_LONGEST`` letters and digits, ``SEPARATORS_MOST`` between each two.
_SPAN = WINDOW_LONGEST + SEPARATORS_MOST * (WINDOW_LONGEST - 1)
# A token start a window may begin at (``iter_windows``): ``WINDOW_SHORTEST`` letters and digits from it, one to the
# next with at most ``SEPARATORS_MOST`` characters between them that may be separators (the ASCII ones, and every
# character past ASCII: more than ``is_separator`` takes, never fewer). A start where it does not match begins no
# window, nor does any start after it up to the next match: the ``WINDOW_SHORTEST`` letters and digits a window holds
# are joined by separators, and they are characters of this class. Made of ``chr`` so that the source holds no
# character past ASCII.
_JOINING = "[" + re.escape(" ./()-") + chr(0x80) + "-" + chr(0x10FFFF) + "]"
_MAY_START = re.compile(
    f"(?<![A-Za-z0-9])[A-Za-z0-9](?:{_JOINING}{{0,{SEPARATORS_MOST}}}[A-Za-z0-9]){{{WINDOW_SHORTEST - 1}}}"
)

# The characters each generator of ``ids.generators`` draws at random, the others being kept from the value (a sex,
# a century, a prefix), fixed or computed (check digits and letters).
_ID_DRAWN = {
    "BE_NATIONAL_NUMBER": 9,  # regions/be.py gen_nn: birth date, serial
    "CA_SIN": 8,  # regions/ca.py gen_sin: first digit, seven digits
    "CH_AHV": 9,  # regions/ch.py gen_ahv: nine digits after 756
    "DE_TAX_ID": 10,  # regions/de.py gen_idnr: ten digits
    "ES_DNI": 8,  # regions/es.py gen_dni: eight digits
    "ES_NIE": 7,  # regions/es.py gen_nie: seven digits after the value's letter
    "FI_HETU": 9,  # regions/fi.py gen_hetu: birth date, serial (the century's sign kept)
    "FR_NIR": 12,  # regions/fr.py gen_nir: birth year and month, place, serials (the sex kept)
    "GB_NINO": 8,  # regions/gb.py gen_nino: two prefix letters, six digits (the suffix kept)
    "IT_FISCAL_CODE": 15,  # regions/it.py gen_fiscal_code: letters, birth date, place
    "IT_VAT_CODE": 10,  # regions/it.py gen_vat_code: company number, office
    "NL_BSN": 8,  # regions/nl.py gen_bsn: eight digits
    "PL_PESEL": 10,  # regions/pl.py gen_pesel: birth date, four digits
    "PT_NIF": 7,  # regions/pt.py gen_nif: seven digits (the first kept)
    "SE_PERSONNUMMER": 9,  # regions/se.py gen_personnummer: birth date, serial
    "US_SSN": 9,  # regions/us.py gen_ssn: area, group, serial
    "US_ITIN": 8,  # regions/us.py gen_itin: two digits, the group, four digits (the 9 fixed)
}
# The digits of a VAT number's body its country's rule computes or fixes (detectors/ids/vat.py, its validators), by
# the prefix: two check digits (GB and XI, of the first nine also in a branch's number; BE, mod 97; LU, mod 89),
# Lithuania's `1` before its check, Sweden's Luhn check and its `01`; one check in every other country.
_VAT_FIXED = {"GB": 2, "XI": 2, "BE": 2, "LU": 2, "LT": 2, "SE": 3}
# The most characters drawn of any kind but an IBAN and a card, the only ones the design restores out of scope (by
# their full key): one below ``DRAWN_OUT_OF_SCOPE``. The characters of an id or a VAT number are not all free (a
# month of twelve, a day, a département, a fixed digit), so that one counted above it would stand for far fewer fakes
# than the floor means.
_BELOW_OUT_OF_SCOPE = DRAWN_OUT_OF_SCOPE - 1


def loose_key(text: str) -> str:
    """The ASCII letters and digits of ``text`` in order, in one case (``anchors._folded``). ASCII only: every fake
    Latet draws is, and a digit of another script (full-width, Arabic-Indic) is never part of a key."""
    return _folded(_NOT_KEY.sub("", text))


def may_be_key(key: str) -> bool:
    """Whether ``key`` (a ``loose_key``: a fake's, a value's, a window's) may be a loose key: it holds an ASCII digit.
    The one rule of both sides, the keys a vault keeps (``vault.loose_keys``: none without a digit, of a fake or a
    value) and the windows a text is read for (``iter_windows``: none without one).

    Why it is safe: every fake the generators of ``LOOSE_TYPES`` draw for a value Latet's detectors find holds a digit
    (an IBAN's check digits, the digits a phone, a card, a VAT number or an id is drawn with), so no such fake loses its
    key; and a window without a digit is then the key of no fake and no value, claims no run, and leaving it unread
    changes no claim and no restore. A fake of letters alone has no loose form: a value without a digit in a field a
    rule of yours types as one of these kinds (`{name: iban, type: IBAN}` on a column that says `DEFERRED PAYMENT`),
    whose fake is drawn in the value's shape, comes back in its exact form alone, and in another layout is left as
    written and listed nowhere, as before loose keys were kept. What it saves: most windows of prose hold no digit (an
    ordinary reply of 115 words makes 569 windows, 154 with a digit), and a server asks its store for each it reads,
    within one budget for the whole call (``engine.stored``)."""
    return _DIGIT.search(key) is not None


def national_key(phone: str, regions: Sequence[str]) -> str | None:
    """The loose key of ``phone``'s national number (`3475551234` for `+39 347 555 1234`, `061234567` for
    `+39 06 1234567`: a leading zero of the country's stays), for a phone written with its country code (`+`, or `00`
    read as one), which names its country: ``regions`` are not read. None for a phone written without one, whose key
    is its national number already (read in a region of ``regions``, `3475551234` would be a UK number for GB and give
    `03475551234`, a key it never had), when it does not parse, or when its national number is the key it has."""
    value = phone.lstrip()
    if value.startswith("00"):
        value = "+" + value[2:]
    if not value.startswith("+"):
        return None
    try:
        number = phonenumbers.parse(value, None)
    except phonenumbers.NumberParseException:
        return None
    key = loose_key(phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.NATIONAL))
    return None if key == loose_key(phone) else key


def drawn(entity: Entity) -> int:
    """How many characters of ``entity``'s fake its generator drew at random, read from the shape of its value: those it
    kept from the value (a phone's country code), fixed or computed (check digits) do not count; an id's or a VAT
    number's count stops below ``DRAWN_OUT_OF_SCOPE`` (``_BELOW_OUT_OF_SCOPE``). 0 for a kind of no loose key, and for
    a value kept as written in escapes. A comment names each generator, so that a change there is seen here."""
    # Imported here: engine/vault.py imports this module.
    from latet.engine.vault import written_in_escapes

    if written_in_escapes(entity) is not None:
        # Its fake is drawn from what it reads and written in its escapes (``Vault.intern``): its value as written
        # counts the escapes' digits (`%20`), and the fake's loose key holds their characters, which no model writes.
        return 0
    value = entity.original
    etype = entity.etype
    if etype == "PHONE":
        # surrogates/generators.py gen_phone: written with `+` or `00`, its first three digits kept, whatever the
        # length of the country code (`39` and the `3` of `+39 347...`, but `00` and the `3` of `0039 347...`); else
        # its first digit.
        kept = 3 if value.lstrip().startswith(("+", "00")) else 1
        return max(0, sum(c.isdigit() for c in value) - kept)
    if etype == "IBAN":
        # surrogates/generators.py gen_iban: the country and the check digits kept or computed, the rest drawn.
        return max(0, sum(c.isalnum() for c in value) - 4)
    if etype == "CREDIT_CARD":
        # surrogates/generators.py gen_card: the first digit kept, the Luhn digit computed.
        return max(0, sum(c.isdigit() for c in value) - 2)
    if etype == "VAT_NUMBER":
        # detectors/ids/vat.py generate: each digit of the number after the country's prefix (`DE`, `CHE`; a suffix,
        # `MWST`, holds none either) drawn and the whole kept when it is valid (``by_rejection``), so that the digits
        # its country's rule computes or fixes (``_VAT_FIXED``) are no random ones.
        fixed = _VAT_FIXED.get(value.lstrip()[:2].upper(), 1)
        count = max(0, sum(c.isdigit() for c in value) - fixed)
    elif etype == "LV_PERSONAL_CODE":
        # detectors/ids/regions/lv.py gen_personal_code: since 2017, eight digits after `32`; before, the birth date
        # and three digits (the century kept).
        count = 8 if "".join(c for c in value if c.isdigit()).startswith("32") else 9
    else:
        count = _ID_DRAWN.get(etype, 0)
    return min(count, _BELOW_OUT_OF_SCOPE)


def is_separator(c: str) -> bool:
    """Whether the character ``c`` may stand between two letters or digits of a loose key: a space (the no-break, thin
    and narrow no-break ones too), `.`, `/`, `(`, `)` or a dash (Unicode's dash punctuation, `-` among them). Never a
    line break."""
    return c in _SEPARATORS or unicodedata.category(c) == "Pd"


@dataclass(frozen=True, slots=True)
class Window:
    """A run of ``text[start:end]`` that may be a loose key: ``key``, its ``loose_key``."""

    start: int
    end: int
    key: str


def windows(text: str) -> list[Window]:
    """The runs of ``text`` that may be a loose key: from the start of each token (a run of ASCII letters and digits),
    to the end of it or of a later token of the same group, a token joining the next when one or two separators
    (``is_separator``) stand between them; each holding ``WINDOW_SHORTEST`` to ``WINDOW_LONGEST`` letters and digits,
    an ASCII digit among them (``may_be_key``: a run of letters alone is no loose key). The windows of one start end
    within ``WINDOW_LONGEST`` letters and digits of it, so that their number grows with the text, not with its square
    (``iter_windows``, one at a time)."""
    return list(iter_windows(text))


def iter_windows(text: str, start: int = 0, stop: int | None = None) -> Iterator[Window]:
    """``windows(text)``, one at a time in the same order (``start``: those that start there or after, a token begun
    before it left out whole; ``stop``: those that start before it, the text searched for the next start or digit no
    further than such a start's windows may reach), the text read no further than the windows given: a reader
    that stops after some of them (a vault bounding a call's lookup, ``engine.stored``) spends nothing on the rest. A
    text of `1 ` repeated 200,000 times has 5.4 million windows, made in seconds; the first thousand, in a
    millisecond. Only the tokens a start's windows may reach are held: those within ``WINDOW_LONGEST`` letters and
    digits of it, one at least each (``reach``, which moves on with the start, so that each token is read once).

    A start whose reach holds no digit makes no window (``may_be_key``) and costs nothing more; and the tokens before
    the first a window holding the next ASCII digit of the text may start at (``_first_start``: of its group, within
    ``_SPAN`` code points of it) are not read at all. Prose without numbers costs one search for a digit, numbers
    in it no more than their neighbourhoods: 8 MB of prose with a lone digit every 99 characters in a third of a
    second, where reading every token took 5.6 s. Where a group begins (no token of the start before carried over), the
    next start that has ``WINDOW_SHORTEST`` letters and digits joined from it (``_MAY_START``) is looked for, and the
    tokens before it are not read: a text of short groups each with a digit (`a 1, ` again and again, `abc 1234, `)
    costs one search, 0.25 s for 8 MB, where reading it token by token took 6.6 s (plan 2's Task 3)."""
    if 0 < start < len(text) and text[start - 1] in _TOKEN_CHARACTERS and (inside := _TOKEN.match(text, start)):
        start = inside.end()  # within a token, whose windows start before it: from the next, which reads nothing before
    tokens = _TOKEN.finditer(text, start)
    ahead: collections.deque[tuple[int, int, bool, str]] = collections.deque()  # the tokens from the current start
    # on, each with whether it holds a digit and its letters in one case (``_folded``: of ASCII, ``lower``), made once
    joined: collections.deque[bool] = collections.deque()  # whether each of them joins the next, read with the next
    reach = 0  # the tokens of ``ahead`` the current start's windows are made of (none: its token is longer than any)
    length = 0  # their letters and digits
    digits = 0  # how many of them hold a digit
    digit_at = -1  # the next ASCII digit of the text from the current start on, once looked for
    first = 0  # where the first window that may hold it starts
    may_at = -1  # the next token start a window may begin at (``_MAY_START``), once looked for

    def more() -> bool:
        """The next token of the text read into ``ahead``, and whether the one before joins it; False at its end."""
        found = next(tokens, None)
        if found is None:
            return False
        after, end = found.span()
        if ahead:
            before = ahead[-1][1]
            gap = text[before:after]
            joined.append(gap == " " or (len(gap) <= SEPARATORS_MOST and all(is_separator(c) for c in gap)))
        piece = found.group()
        ahead.append((after, end, not piece.isalpha(), piece.lower()))  # ASCII: a digit, or letters alone
        return True

    # How far the searches for a start (``_MAY_START``, at most 3 characters a letter or digit) and for a digit (one a
    # window from a start before ``stop`` holds, within ``_SPAN`` of it) look.
    may_end = len(text) if stop is None else min(len(text), stop + (SEPARATORS_MOST + 1) * WINDOW_SHORTEST)
    digit_end = len(text) if stop is None else min(len(text), stop + _SPAN)
    while ahead or more():
        start = ahead[0][0]
        if stop is not None and start >= stop:
            return
        if not reach:  # no token of the start before it carried over (a group begins): it may begin no window
            if may_at < start:
                found = _MAY_START.search(text, start, may_end)
                if found is None:
                    return  # no start from here on has the letters and digits of a window
                may_at = found.start()
            if may_at > start:
                # No start from here to there begins a window: read on from that one, the tokens before it unread.
                tokens = _TOKEN.finditer(text, may_at)
                ahead.clear()
                joined.clear()
                length = digits = 0
                continue
        if not digits:  # none in the tokens of the start before it but this one: the next digit may be far
            if digit_at < start:
                found = _DIGIT.search(text, start, digit_end)
                if found is None:
                    return  # no digit from here on: no window holds one
                digit_at = found.start()
                # Read back from it only when it is far enough for tokens to be passed over (a digit two characters
                # on, in a text of short groups, would cost more read back than read on).
                first = _first_start(text, digit_at) if digit_at - start >= WINDOW_SHORTEST else start
            if first > start:
                # No window from here to there holds a digit (none before it, and none of their windows reaches it):
                # read on from that token, the tokens before it unread.
                tokens = _TOKEN.finditer(text, first)
                ahead.clear()
                joined.clear()
                reach = length = 0
                continue
        # The start's windows reach as far as its tokens join, within WINDOW_LONGEST letters and digits: past the
        # tokens of the start before it (the same, one fewer), never short of them.
        while (reach < len(ahead) or more()) and (
            length + ahead[reach][1] - ahead[reach][0] <= WINDOW_LONGEST and (reach == 0 or joined[reach - 1])
        ):
            token_start, token_end, digit, _ = ahead[reach]
            length += token_end - token_start
            digits += digit
            reach += 1
        if digits:
            key = ""
            held = False
            for at in range(reach):
                _, token_end, digit, piece = ahead[at]
                key += piece
                held = held or digit
                if held and len(key) >= WINDOW_SHORTEST:
                    yield Window(start, token_end, key)
        token_start, token_end, digit, _ = ahead.popleft()
        if joined:
            joined.popleft()
        if reach:
            reach -= 1
            length -= token_end - token_start
            digits -= digit


# The characters a window's start depends on, from it (``windows_after``): its windows end within ``_SPAN`` of it (a
# token that would take one past it is too long for one, however it ends); ``WINDOW_LONGEST`` more, a margin.
_DEPENDS = _SPAN + WINDOW_LONGEST + 2


def _merged(spans: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
    """``spans`` (start to end) sorted, those that overlap or touch made one."""
    found: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if found and start <= found[-1][1]:
            found[-1] = (found[-1][0], max(found[-1][1], end))
        else:
            found.append((start, end))
    return found


def shifted(sources: Sequence[tuple[int, int]], spans: Sequence[tuple[int, int]]) -> Callable[[int], int]:
    """Where a place of a text given (before) is in the text made of it by replacing each run ``sources[k]`` with what
    stands at ``spans[k]`` (after, both in order, none over another), for a place outside the runs replaced: moved by
    the replacements before it."""
    ends = [end for _, end in sources]
    moves = list(itertools.accumulate((b - a) - (e - s) for (s, e), (a, b) in zip(sources, spans, strict=True)))

    def at(place: int) -> int:
        before = bisect.bisect_right(ends, place)
        return place + (moves[before - 1] if before else 0)

    return at


def windows_after(
    before: str,
    made: Sequence[Window],
    after: str,
    spans: Sequence[tuple[int, int]],
    sources: Sequence[tuple[int, int]],
) -> list[Window]:
    """``windows(after)``, where ``after`` is ``before`` with each run ``sources[k]`` replaced by what stands at
    ``spans[k]`` (a restore: ``rehydrate.Restored``) and the same everywhere else, and ``made`` is ``windows(before)``,
    whole: the windows of a start that no replacement can change (none within ``_DEPENDS`` characters after it, nor
    the character before it) moved with the text, the others made again from ``after``. A text restored is read again
    only around its replacements (plan 2's Task 3b)."""
    if not sources:
        return list(made)
    move = shifted(sources, spans)
    found: list[Window] = []
    left = iter(made)
    window = next(left, None)
    for low, high in _merged((max(0, s - _DEPENDS), e + 1) for s, e in sources):
        while window is not None and window.start < low:
            moved = move(window.start)
            found.append(Window(moved, move(window.end), window.key) if moved != window.start else window)
            window = next(left, None)
        while window is not None and window.start < high:
            window = next(left, None)  # a start a replacement may change: made again below
        low_after, high_after = move(low), move(high) if high <= len(before) else len(after) + 1
        found.extend(again for again in iter_windows(after, low_after, high_after) if again.start >= low_after)
    while window is not None:
        found.append(Window(move(window.start), move(window.end), window.key))
        window = next(left, None)
    return found


def _first_start(text: str, at: int) -> int:
    """Where the first window that may hold the character at ``at`` starts (``iter_windows``): the start of the
    earliest token of its group (tokens one after the other, each joined to the next by one or two separators) that
    begins less than ``_SPAN`` code points before it, the most a window spans; the start of its own token at least.
    Read back from it, a token and a gap at a time, never a token joined before it past ``_SPAN``: one that goes on
    past it begins too far for a window to reach it, whatever its length (a token of megabytes was read back whole at
    each digit after it, half a second each time for 8 MB)."""
    floor = at - _SPAN + 1
    lowest = max(0, floor)
    first = at
    while first > 0 and text[first - 1] in _TOKEN_CHARACTERS:
        first -= 1
    while True:
        gap = first
        while gap > 0 and first - gap < SEPARATORS_MOST and is_separator(text[gap - 1]):
            gap -= 1
        if gap == first or gap == 0 or text[gap - 1] not in _TOKEN_CHARACTERS:
            return first  # no token joined before it: the first of its group
        before = gap - 1
        while before > lowest and text[before - 1] in _TOKEN_CHARACTERS:
            before -= 1
        if before < floor or (before > 0 and text[before - 1] in _TOKEN_CHARACTERS):
            return first  # one joined before it, but beginning too far for a window to reach it
        first = before


# What ``squeezed`` passes over whole, its letters and digits being none of the text's own: a markup tag (`<br>`,
# `</b>`, `<span class="n">`: a `<` and a letter or `/`, so that `a < 3` is no tag), unless ``tags`` is off; and always
# a character reference (`&nbsp;`, `&#160;`, `&#xA0;`) and a percent escape (`%2B`, `%20`).
_TAG = r"</?[A-Za-z][^<>]{0,200}>"
_ESCAPE = r"&(?:[A-Za-z]{2,10}|#[0-9]{1,7}|#[xX][0-9A-Fa-f]{1,6});|%[0-9A-Fa-f]{2}"
_PASSED = {True: re.compile(f"{_TAG}|{_ESCAPE}"), False: re.compile(_ESCAPE)}
_SQUEEZED = {
    (digits_only, tags): re.compile(rf"(?:{_PASSED[tags].pattern})|({kept}+)")
    for digits_only, kept in ((False, "[A-Za-z0-9]"), (True, "[0-9]"))
    for tags in (False, True)
}


def squeezed(text: str, digits_only: bool, *, tags: bool = True) -> tuple[str, list[int]]:
    """The ASCII letters and digits of ``text`` in order, in one case (as ``loose_key``), or its ASCII digits alone
    (``digits_only``), each with where it is in ``text``: what a fake's loose key is searched in where no window reads
    it (``guard.leftovers``: a `00` or a `0` before it, glued to a word, split across a line or markup). The letters
    and digits of a character reference or a percent escape are not the text's, nor, with ``tags``, those of a markup
    tag (``passed``), so that `347<br>5551234` and `%2B39%20347` hold the digits written, and no others. Without
    ``tags``, a tag's letters and digits are read as text: a fake inside one (`<a href="tel:0039...">`, a Markdown
    autolink `<tel:0039...>`), and text that only looks like a tag (`if a<b then 5 ... c>d`)."""
    pieces: list[str] = []
    places: list[int] = []
    for found in _SQUEEZED[digits_only, tags].finditer(text):
        piece = found.group(1)
        if piece is not None:
            pieces.append(piece)
            places.extend(range(found.start(1), found.end(1)))
    return "".join(pieces).lower(), places


def passed(text: str, *, tags: bool = True) -> str:
    """``text`` without what ``squeezed`` passes over in it (its character references and percent escapes, and with
    ``tags`` its markup tags): what stands between two of the letters and digits it gives, as ``guard`` judges it."""
    return _PASSED[tags].sub("", text)


# --- numbers of strict data mode -----------------------------------------------------------------------------------

DATA_NUMBER_DIGITS = 4  # digits a `DATA` fake that is a number has, at least, to be restored or reported by its value
# The digits a run of a conversation's answer needs, at least, to be reported as a fake's last ones (`digits`, unless
# that fake is a card, an IBAN or a phone of the request's own, ``Prepared.current``), or as a `DATA` number rounded or
# cut (`number`, unless it is one of the request's own; the very number written otherwise needs DATA_NUMBER_DIGITS): a
# conversation holds hundreds of fakes, and four digits of a log or a diff end one of them by chance (design revision
# items 11 and 15, Rulings P2-22 and P2-23, ``guard.conversation_leftovers``).
CONVERSATION_DIGITS = 6
# The separators of a number as people write it: those that only group its digits (the spaces, the apostrophes), and
# the points, each a decimal separator or a group's, by what it reads as (the full-width ones too).
_BLANKS = frozenset(" " + chr(0xA0) + chr(0x2009) + chr(0x202F))
_GROUPING = _BLANKS | {"'", chr(0x2019)}
_POINTS = {".": ".", ",": ",", chr(0xFF0E): ".", chr(0xFF0C): ","}
_SIGNS = frozenset("+-" + chr(0x2212))
_MINUS = frozenset("-" + chr(0x2212))
# A run of digits (of any script) one separator apart, no letter, digit or underscore before it: what may be a number.
_NUMBER_RUN = re.compile(r"(?<!\w)\d+(?:[" + re.escape("".join(sorted(_GROUPING | set(_POINTS)))) + r"]\d+)*")
_PIECE = re.compile("[^" + "".join(sorted(_BLANKS)) + "]+")  # a run's pieces between its blanks
# A piece that may go on a number begun before a blank: a group of three digits, the last with its decimals.
_GROUP_PIECE = re.compile(r"\d{3}(?:[" + re.escape("".join(sorted(_POINTS))) + r"]\d+)?")
_GROUPS_MOST = 6  # pieces a number begun before a blank is read over, at most (a number of 21 digits)
# A letter, or a digit that is no decimal one (`²`, `½`): no part of a number nor of what may stand around one (a
# blank, a sign, a currency sign), so that a text holding one is no number (``number_readings``), read no further.
_NO_NUMBER = re.compile(r"[^\W\d_]")


def _number_parts(core: str) -> tuple[list[str], list[str]] | None:
    """The runs of digits of ``core`` (each digit as its ASCII digit, whatever its script) and the separator between
    each two, as written; None where it holds anything else, or two separators in a row, or one at an end."""
    runs: list[str] = []
    seps: list[str] = []
    digits: list[str] = []
    for c in core:
        if c.isdecimal():
            digits.append(str(unicodedata.decimal(c)))
        elif (c in _GROUPING or c in _POINTS) and digits:
            runs.append("".join(digits))
            seps.append(c)
            digits = []
        else:
            return None
    if not digits:
        return None
    runs.append("".join(digits))
    return runs, seps


def _readings(runs: Sequence[str], seps: Sequence[str]) -> tuple[str, ...]:
    """The numbers digits ``runs`` with ``seps`` between them may be, each its digits with one `.` before its
    decimals: one, two where a lone point may be a decimal separator or a group's (`9,974`), or none."""

    def leads(run: str) -> bool:  # the first group of a number grouped by threes
        return 1 <= len(run) <= 3 and run[0] != "0"

    def whole(run: str) -> bool:  # a whole part, which begins with 0 only where it is 0
        return run == "0" or run[0] != "0"

    if not seps:
        return (runs[0],) if whole(runs[0]) else ()
    grouped = leads(runs[0]) and all(len(run) == 3 for run in runs[1:])
    if all(sep == seps[0] for sep in seps):
        if len(seps) > 1 or seps[0] not in _POINTS:  # a decimal separator stands once, and is a point
            return ("".join(runs),) if grouped else ()
        decimal = f"{runs[0]}.{runs[1]}" if whole(runs[0]) else None
        if grouped:
            return ("".join(runs), decimal) if decimal else ("".join(runs),)
        return (decimal,) if decimal else ()
    # Two kinds: the last a point, a decimal separator; the others one group separator, never what it reads as.
    point, group = seps[-1], seps[0]
    if point not in _POINTS or any(sep != group for sep in seps[:-1]) or _POINTS.get(group) == _POINTS[point]:
        return ()
    if leads(runs[0]) and all(len(run) == 3 for run in runs[1:-1]):
        return ("".join(runs[:-1]) + "." + runs[-1],)
    return ()


def number_readings(text: str) -> tuple[str, ...]:
    """The numbers ``text`` may be (``number_key``'s keys): one where its separators read one way, two where a lone
    point stands before three digits (`9,974`, nine thousand or nine and a fraction), none where it is no number.
    Around it, blanks and currency signs (`€ 9.974,76`), and before it a sign (`-`, the minus sign), are no part of
    it; inside it, only digits of any script and their separators (the spaces, the apostrophes, `.` and `,`)."""
    if _NO_NUMBER.search(text) is not None:  # a code's fake (`QZX-4410-2981`): most of a conversation's
        return ()
    parts = _number_parts(number_core(text))
    return _readings(*parts) if parts is not None else ()


def number_core(text: str) -> str:
    """``text`` without what ``number_readings`` reads as no part of a number: the blanks and currency signs around it,
    and a sign before it (`2.145,10` for `-€ 2.145,10`). What the step writes for an amount's fake in the place of a
    number it found in a text, which begins and ends with a digit: the sign and the currency the text holds around it
    stay, as they were."""
    start, end = 0, len(text)
    while start < end and (text[start].isspace() or text[start] in _SIGNS or unicodedata.category(text[start]) == "Sc"):
        start += 1
    while end > start and (text[end - 1].isspace() or unicodedata.category(text[end - 1]) == "Sc"):
        end -= 1
    return text[start:end]


def minus_before(text: str, start: int) -> bool:
    """Whether a minus (`-`, or the minus sign) stands right before ``text[start:]``, a number found in a text, a
    currency sign between the two or none (`-4500.05`, `-€4500.05`), and no letter, digit or underscore before it: a
    `-` after a word joins words (`Ref-4500`), and is no sign."""
    at = start
    while at > 0 and unicodedata.category(text[at - 1]) == "Sc":
        at -= 1
    if at == 0 or text[at - 1] not in _MINUS:
        return False
    return at == 1 or not (text[at - 2].isalnum() or text[at - 2] == "_")


def number_key(text: str) -> str | None:
    """The number ``text`` is, its digits with one `.` before its decimals (`9974.76` for `9,974.76`, `9.974,76`,
    `9 974,76`, `€ 9.974,76`), each digit of any script read as its ASCII digit: what a `DATA` fake that is a number
    (``gen_data``: `9974.76` for `4500.00`) is found by when the model writes it with other separators or grouping (plan
    2's Task 6). None where its separators may be read two ways (`9,974`, `9.974`), or it is no number: a version
    (`1.2.3`), a date (`09.12.2026`), an address (`10.0.0.1`), a time (`12:30`), a whole part that begins with 0
    (`00123`), groups of other than three digits (`9,97,476`), an exponent (`1e5`). A sign is no part of it."""
    found = number_readings(text)
    return found[0] if len(found) == 1 else None


def number_value(key: str) -> str:
    """The number of ``key`` (a ``number_key``) without the zeros that end its decimals: `9974.76` for `9974.760`,
    `2145` for `2145.0`, the same number."""
    whole, _, decimals = key.partition(".")
    decimals = decimals.rstrip("0")
    return f"{whole}.{decimals}" if decimals else whole


def number_runs(text: str) -> list[tuple[int, int, tuple[str, ...]]]:
    """The runs of ``text`` that may be a number, each with where it is and what it may be (``number_readings``),
    in order, none over another: a run of digits one separator apart, no letter, digit or underscore next to it, read
    whole where it is one number, else split at its blanks into the longest numbers from the left (`9974.76 1204.31`,
    `2024 9,974.76`: two each)."""
    found: list[tuple[int, int, tuple[str, ...]]] = []
    for match in _NUMBER_RUN.finditer(text):
        end = match.end()
        if end < len(text) and (text[end].isalnum() or text[end] == "_"):
            continue  # glued to a word (`9974.76EUR`): no number
        pieces = [piece.span() for piece in _PIECE.finditer(text, match.start(), end)]
        at = 0
        while at < len(pieces):
            reach = at
            while (
                reach + 1 < len(pieces)
                and reach - at < _GROUPS_MOST
                and _GROUP_PIECE.fullmatch(text, *pieces[reach + 1])
            ):
                reach += 1
            for last in range(reach, at - 1, -1):
                start, stop = pieces[at][0], pieces[last][1]
                readings = number_readings(text[start:stop])
                if readings:
                    found.append((start, stop, readings))
                    at = last + 1
                    break
            else:
                at += 1
    return found


_NUMBERS_LOOSELY = re.compile(_NUMBER_RUN.pattern.removeprefix(r"(?<!\w)"))  # ``_NUMBER_RUN``, wherever it begins
_NOT_A_DIGIT = re.compile(r"[^\d|]+")


def number_digits(text: str) -> str:
    """The digits of each run of ``text`` that may hold a number (``_NUMBER_RUN``, wherever it begins), as ASCII
    digits, each run's apart by `|`: the digits of every number ``number_runs`` finds stand together in it, in order (a
    number's ``number_key`` read without its point, its decimals' last zeros or not), so that a text where none of a set
    of numbers' digits stands is read no further (``guard.conversation_leftovers``)."""
    found = _NOT_A_DIGIT.sub("", "|".join(_NUMBERS_LOOSELY.findall(text)))  # a run holds no `|`
    if found.isascii():
        return found
    return "".join(c if c == "|" else str(unicodedata.decimal(c)) for c in found)


def number_like(run: str, key: str, point: str = ".") -> str:
    """The number ``key`` (a ``number_key``) laid out as ``run``, a number of one reading, is written: grouped by
    threes with its group separator, its decimals after its decimal separator and as many at least (zeros added; none
    of the key's left out), in its digits' script (`4,500.00` for `9,974.76` and `4500.00`). ``point``: the decimal
    separator where ``run`` has none and the key has decimals, unless its group separator tells it."""
    parts = _number_parts(run)
    if parts is None:
        raise ValueError("no number")
    runs, seps = parts
    decimal = "." in number_readings(run)[0]
    group = seps[0] if seps and (len(seps) > 1 or not decimal) else None
    whole, _, decimals = key.partition(".")
    decimals = decimals.rstrip("0").ljust(len(runs[-1]) if decimal else 0, "0")
    if group is not None:
        whole = group.join(whole[max(0, k - 3) : k] for k in range(len(whole) % 3 or 3, len(whole) + 1, 3))
    if decimals:
        if decimal:
            point = seps[-1]
        elif group is not None and group in _POINTS:
            point = "," if _POINTS[group] == "." else "."
    first = next(c for c in run if c.isdecimal())
    zero = ord(first) - unicodedata.decimal(first)
    laid = whole + (point + decimals if decimals else "")
    return "".join(chr(zero + int(c)) if c.isdigit() else c for c in laid)


@dataclass(frozen=True, slots=True)
class LooseClaims:
    """Who claims a loose key in a vault: the fakes whose key it is, each with the kind of key (``fakes``); whether it
    is the key of a value the vault knows (``value_taken``), or of a fake retired by a forget (``retired``)."""

    fakes: tuple[tuple[Entity, KeyKind], ...]
    value_taken: bool
    retired: bool


NO_CLAIMS = LooseClaims((), False, False)
