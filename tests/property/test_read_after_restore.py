"""A text restored read again only around its replacements (plan 2's Task 3b): its windows (``loose.windows_after``)
and its words (``guard.words_after``), made from those of the text given, are those read from it whole, whatever the
texts and wherever the replacements; and a restore says where each replacement's run was (``Restored.sources``)."""

from hypothesis import given, settings
from hypothesis import strategies as st

from latet.engine.guard import name_words, words_after
from latet.engine.loose import windows, windows_after
from latet.engine.rehydrate import Restore, restore_checked

pieces = st.sampled_from(
    [
        "a", "Ab", "word", "1", "23", "456", "7a8", "IT60", "X054", "12345678", "x" * 40, "9" * 36,
        " ", "  ", "   ", "-", ".", "/", "(", ")", ", ", "\n", chr(0xA0), chr(0x2013), chr(0xE9), "o" + chr(0x301),
        chr(0x301), "_", "Niccol" + chr(0xF2),
        # A number of strict data mode as a model lays it out (plan 2's Task 6): its group separators, full-width digits.
        "4,500.00", "'", chr(0x2019), chr(0x202F), chr(0xFF19) + chr(0xFF10),
    ]
)  # fmt: skip
texts = st.lists(pieces, max_size=60).map("".join)


@st.composite
def restores(draw, ahead: int = 0):
    """A text, and the text made of it by replacing runs of it (none over another) with other text; ``ahead``: the
    text begins with at least that many characters no replacement touches (the windows and words ahead of one kept)."""
    unit = draw(texts) or "x"
    lead = unit * (ahead // len(unit) + 1) if ahead else ""
    before = lead + draw(texts)
    cuts = sorted(draw(st.lists(st.integers(len(lead), len(before)), max_size=8, unique=True)))
    sources = [(cuts[i], cuts[i + 1]) for i in range(0, len(cuts) - 1, 2) if cuts[i] < cuts[i + 1]]
    after, spans, at = [], [], 0
    for start, end in sources:
        after.append(before[at:start])
        put = draw(texts)
        place = sum(map(len, after))
        after.append(put)
        spans.append((place, place + len(put)))
        at = end
    after.append(before[at:])
    return before, "".join(after), spans, sources


@settings(max_examples=3000, deadline=None)
@given(restores())
def test_a_restored_texts_windows_and_words_are_read_around_its_replacements(case):
    before, after, spans, sources = case
    assert windows_after(before, windows(before), after, spans, sources) == windows(after)
    assert words_after(before, name_words(before), after, spans, sources) == name_words(after)


@settings(max_examples=1000, deadline=None)
@given(restores(ahead=300))
def test_what_lies_well_ahead_of_the_replacements_is_moved_with_the_text(case):
    """Review 1's minor 4: texts whose first 300 characters at least no replacement touches, so that the windows and
    words ahead of the first replacement (past ``loose._DEPENDS``) are those moved, every time."""
    before, after, spans, sources = case
    assert windows_after(before, windows(before), after, spans, sources) == windows(after)
    assert words_after(before, name_words(before), after, spans, sources) == name_words(after)


@settings(max_examples=500, deadline=None)
@given(texts, st.lists(st.sampled_from(["IT60", "12345678", "word", "Ab"]), min_size=1, max_size=3, unique=True))
def test_a_restore_says_where_each_run_was(text, fakes):
    restored = restore_checked(text, [Restore(fake, f"<{fake.lower()}!>", "e" + fake, False) for fake in fakes])
    assert len(restored.sources) == len(restored.spans)
    for (start, end), (place, stop) in zip(restored.sources, restored.spans, strict=True):
        assert restored.text[place:stop] == f"<{text[start:end].lower()}!>"
    pieces, at = [], 0
    for (start, end), (place, stop) in zip(restored.sources, restored.spans, strict=True):
        pieces += [text[at:start], restored.text[place:stop]]
        at = end
    assert "".join(pieces) + text[at:] == restored.text


def _restore_every(unit: str, size: int, value: str, put: str) -> tuple[str, str, list, list]:
    """``unit`` repeated to ``size`` characters, and the text with each ``value`` in it replaced by ``put``."""
    before = unit * (size // len(unit))
    sources, at = [], 0
    while (start := before.find(value, at)) >= 0:
        sources.append((start, start + len(value)))
        at = start + len(value)
    parts, spans, at = [], [], 0
    for start, end in sources:
        parts.append(before[at:start])
        place = sum(map(len, parts))
        parts.append(put)
        spans.append((place, place + len(put)))
        at = end
    parts.append(before[at:])
    return before, "".join(parts), spans, sources


class _Stepped:
    """A compiled search of ``guard``'s, counting the characters each call may step over."""

    def __init__(self, pattern, counted: list[int]) -> None:
        self.pattern, self.counted = pattern, counted

    def match(self, text, pos, endpos):
        self.counted.append(endpos - pos)
        return self.pattern.match(text, pos, endpos)

    def search(self, text, pos):
        found = self.pattern.search(text, pos)
        self.counted.append((found.start() if found is not None else len(text)) - pos)
        return found


def test_a_text_without_blanks_is_read_once_whatever_its_replacements(monkeypatch):
    """Fix round 1 of Task 3 (review 1, Important 1): minified JSON, Chinese and one run of letters of 100 KB, with
    hundreds of replacements, their words made again from a read of each part of the text once at most (the searches
    for the characters no word holds step over the text once, and what is read again is around the replacements
    alone, or the run once), where each replacement widened on its own read the whole run again (2.5 s for 200 KB
    and 200 replacements); and their windows likewise (the tokens a start's windows read, counted)."""
    from latet.engine import guard, loose

    stepped: list[int] = []
    reread: list[int] = []
    monkeypatch.setattr(guard, "_BREAK", _Stepped(guard._BREAK, stepped))
    monkeypatch.setattr(guard, "_LAST_BREAK", _Stepped(guard._LAST_BREAK, stepped))
    real_words = guard.name_words

    def counted_words(text):
        reread.append(len(text))
        return real_words(text)

    tokens: list[int] = []
    real_token = loose._TOKEN

    class Counting:
        """The tokens read."""

        def finditer(self, text, *at):
            for found in real_token.finditer(text, *at):
                tokens.append(found.start())
                yield found

        def match(self, text, at):
            return real_token.match(text, at)  # the rest of a token begun before a start: passed over

    iban, laid_out = "IT60X0542811101000000123456", "IT60 X054 2811 1010 0000 0123 456"
    chinese = "".join(map(chr, (0x4E2D, 0x6587, 0x5B57, 0x7B26, 0xFF0C)))  # four characters and a full-width comma
    for unit, near in (
        ('{"k":"v","n":"' + iban + '"},', True),
        (chinese + iban + chr(0x3002), True),
        ("abcdefghij" * 40 + iban, False),  # one run of letters and digits: read again once, whole
    ):
        before, after, spans, sources = _restore_every(unit, 100_000, iban, laid_out)
        assert len(sources) > 200
        read = name_words(before)
        stepped.clear()
        reread.clear()
        monkeypatch.setattr(guard, "name_words", counted_words)
        assert words_after(before, read, after, spans, sources) == real_words(after)
        monkeypatch.setattr(guard, "name_words", real_words)
        assert sum(stepped) <= len(before) + len(sources) * len(iban)
        assert sum(reread) <= (len(sources) * 2 * len(laid_out) if near else len(after))
        tokens.clear()
        made = windows(before)
        monkeypatch.setattr(loose, "_TOKEN", Counting())
        derived = windows_after(before, made, after, spans, sources)
        monkeypatch.setattr(loose, "_TOKEN", real_token)
        assert derived == windows(after)
        # Around each replacement alone, each stretch read no further than its last start's reach: a token read twice
        # only within that reach, past the end of a stretch (WINDOW_LONGEST letters and digits, a token each at most).
        assert len(set(tokens)) <= len(real_token.findall(after))
        assert len(tokens) - len(set(tokens)) <= len(sources) * loose.WINDOW_LONGEST
