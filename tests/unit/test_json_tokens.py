"""A JSON document's tokens (0.19.0's Task 16B, the speed gate): ``_TOKENS`` and ``_DOCUMENT_TOKENS`` read a string's
body as runs of plain characters between escapes, and ``_spliced`` passes over the tokens it keeps without a step of
Python each. Each finds and writes what the reading it replaces did, over random JSON-like texts: strings closed and
not, escapes, a backslash at the end, numbers, `Infinity`, `NaN`."""

import re

from hypothesis import example, given, settings
from hypothesis import strategies as st

from latet.protocols import base, rewrite

# The readings they replace, as 0.19.0's Task 16A left them.
_OLD_TOKENS = re.compile(
    r'"(?:[^"\\]|\\.)*"|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][-+]?[0-9]+)?|-?Infinity|NaN', re.DOTALL
)
_OLD_DOCUMENT_TOKENS = re.compile(r'"(?:[^"\\]|\\.)*"|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][-+]?[0-9]+)?', re.DOTALL)


def _old_spliced(raw: str, outs: list[str | None]) -> str | None:
    spans = [match.span() for match in _OLD_TOKENS.finditer(raw)]
    if len(spans) != len(outs):
        return None
    parts: list[str] = []
    at = 0
    for (start, end), out in zip(spans, outs, strict=True):
        if out is None:
            continue
        parts.append(raw[at:start])
        parts.append(out)
        at = end
    parts.append(raw[at:])
    return "".join(parts)


_PIECES = (
    '"', "\\", '\\"', "\\\\", '"ab"', '"a\\"b"', '"a\\\\"', '"\\u00e9"', "12", "-0.5e3", "007", "1.", ".5", "-",
    "Infinity", "-Infinity", "NaN", "{", "}", "[", "]", ":", ",", " ", "\n", "x", "\N{LATIN SMALL LETTER E WITH ACUTE}",
)  # fmt: skip
_TEXTS = st.lists(st.sampled_from(_PIECES), max_size=30).map("".join)


@settings(max_examples=1000, deadline=None, derandomize=True, database=None)
@given(_TEXTS)
@example('"abc\\"')  # a string whose escape takes its closing quote: none closes it
@example('"a\\')  # a backslash at the end
@example('{"k": "v\\\\", "n": -1.5e3, "s": "x\\"y"}')
def test_the_tokens_are_those_the_old_reading_found(text):
    assert [m.span() for m in base._TOKENS.finditer(text)] == [m.span() for m in _OLD_TOKENS.finditer(text)]
    assert [m.span() for m in rewrite._DOCUMENT_TOKENS.finditer(text)] == [
        m.span() for m in _OLD_DOCUMENT_TOKENS.finditer(text)
    ]


@settings(max_examples=1000, deadline=None, derandomize=True, database=None)
@given(_TEXTS, st.data())
@example('{"a": 1, "b": "two"}', None)  # every token kept
def test_a_splice_writes_what_the_old_one_wrote(raw, data):
    """Each token kept or written anew, the same count as the tokens or up to two fewer or more (the guard)."""
    count = len(_OLD_TOKENS.findall(raw))
    if data is None:
        outs: list[str | None] = [None] * count
    else:
        size = data.draw(st.integers(max(0, count - 2), count + 2))
        outs = data.draw(st.lists(st.sampled_from([None, None, '"new"', "7", '""']), min_size=size, max_size=size))
    assert base._spliced(raw, outs) == _old_spliced(raw, outs)
