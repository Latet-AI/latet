"""The documentation's table of what comes back of a fake a model rewrote, what is reported and what is not detected
(Restoring answers, in the five languages) against the coverage matrix the tests write as they run each row on each
path (``tests/data/coverage-matrix.md``, ``tests/integration/test_coverage_matrix.py``): the same rows in the same
order, each cell the same outcome (plan 2 of the leftover fakes, Task 14; design revision item 22).

A row is known by its label. The English page's label of each matrix row is written out here (``ENGLISH``), so that a
row relabelled in the matrix, or a page label put on another row, fails until both are read again. A translated
label is known by its code spans (`338-914-0233`, `F. Rizzo`, `Lucques`...), which are the matrix's in every language
but for the few a translation writes in its own words (``SPANS``): so a translated label on the wrong row fails too,
wherever the rows it swaps have code spans of their own.

The page merges the matrix's columns that never differ: ``sdk shown`` into ``api shown`` (latet-client sends what the
API reads), and ``plugin`` into ``stream`` (the text of an answer, through the gateway or the plugin). A matrix where
they come to differ fails here, so that the page is split before it says something untrue. A cell is compared as the
matrix writes it: ``R``, a reason, ``R + reason``, two reasons joined by ``+``, ``-``, ``n/a`` and ``R other``; the page
writes reasons in code, ``R other`` and ``n/a`` in each language's words (``OTHER``, ``NOT_A_CASE``)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs" / "src" / "content" / "docs"
PAGE = "concepts/restoring-answers.md"
MATRIX = ROOT / "tests" / "data" / "coverage-matrix.md"
LANGUAGES = ("en", "it", "de", "fr", "es")
# What the page writes for the matrix's ``R other`` (a wrong shown's restore: another customer's value) and ``n/a``.
OTHER = {
    "en": "R, another's",
    "it": "R, di un altro",
    "de": "R, eines anderen",
    "fr": "R, d'un autre",
    "es": "R, de otro",
}
NOT_A_CASE = {"en": "n/a", "it": "n/a", "de": "entf.", "fr": "s.o.", "es": "n/a"}
# The matrix's columns, and the page's six: each page column is the matrix column it shows, and the ones it stands for.
MATRIX_COLUMNS = ("api", "api check", "api shown", "sdk shown", "stream", "tool call", "plugin", "plugin tool")
PAGE_COLUMNS = (
    ("api",),
    ("api check",),
    ("api shown", "sdk shown"),
    ("stream", "plugin"),
    ("tool call",),
    ("plugin tool",),
)
_SPAN = re.compile(r"`([^`]*)`")

# The English page's label of each row of the matrix, by the matrix's label.
ENGLISH = {
    "A person's whole fake, as given": "A person's whole fake, as given",
    "A person's whole fake in capitals": "A person's whole fake in capitals",
    "A person's whole fake in small letters": "A person's whole fake in small letters",
    "An e-mail address, as given": "An e-mail address, as given",
    "An IBAN, as given": "An IBAN, as given",
    "A phone, as given": "A phone number, as given",
    "A card, as given": "A card number, as given",
    "A city, as given": "A city, as given",
    "A company, as given": "A company, as given",
    "An e-mail address in capitals": "An e-mail address in capitals",
    "An IBAN in small letters": "An IBAN in small letters",
    "A city in capitals": "A city in capitals",
    "A city in small letters": "A city in small letters",
    "A company in capitals": "A company in capitals",
    "A company in small letters": "A company in small letters",
    "IBAN with no spaces": "An IBAN with no spaces",
    "IBAN in groups of three": "An IBAN in groups of three",
    "IBAN in small letters, groups joined by dashes": "An IBAN in small letters, its groups joined by dashes",
    "IBAN glued to `IBAN:`": "An IBAN glued to `IBAN:`",
    "Card with no spaces": "A card number with no spaces",
    "Card in groups joined by dashes": "A card number in groups joined by dashes",
    "Phone with no spaces": "A phone number with no spaces",
    "Phone without `+39`": "A phone number without `+39`",
    "Phone as `338-914-0233`": "A phone number as `338-914-0233`",
    "Phone as `(338) 914 0233`": "A phone number as `(338) 914 0233`",
    "Phone in a `tel:` link": "A phone number in a `tel:` link",
    "Phone in a `wa.me` link": "A phone number in a `wa.me` link",
    "Phone in JSON as a number": "A phone number in JSON, as a number",
    "Phone in JSON as a string": "A phone number in JSON, as a string",
    "Phone written `0039...`": "A phone number written `0039...`",
    "Phone with a trunk `0` before it": "A phone number with a trunk `0` before it",
    "Phone URL-encoded (`%2B39...`)": "A phone number URL-encoded (`%2B39...`)",
    "IBAN glued to a word (`IBANIT60...`)": "An IBAN glued to a word (`IBANIT60...`)",
    "Phone split across a line": "A phone number split across two lines",
    "Phone split by markup (`**338** 9140233`)": "A phone number split by markup (`**338** 9140233`)",
    "Phone split by HTML (`<b>338</b>9140233`)": "A phone number split by HTML (`<b>338</b>9140233`)",
    "Phone split by a comma": "A phone number split by a comma",
    "Phone split by three separators (` - `)": "A phone number split by three separators (` - `)",
    "IBAN's last 4 digits (`ending in 3456`)": "An IBAN's last 4 digits (`ending in 3456`)",
    "Card's last 4 digits": "A card number's last 4 digits",
    "IBAN masked (`IT60 **** 3456`)": "An IBAN masked (`IT60 **** 3456`)",
    "IBAN without its country": "An IBAN without its country",
    "Card's last 3 digits": "A card number's last 3 digits",
    "Card's first 6 digits": "A card number's first 6 digits",
    "Phone spelled in words": "A phone number spelled in words",
    "Phone in full-width digits": "A phone number in full-width digits",
    "First name alone": "A first name alone",
    "Surname alone": "A surname alone",
    "First name with `'s`": "A first name with `'s`",
    "`Surname, First name`": "`Surname, First name`",
    "Surname in small letters": "A surname in small letters",
    "First name alone, two people's fakes share it": "A first name alone that two people's fakes share",
    "Initial and surname (`F. Rizzo`)": "An initial and the surname (`F. Rizzo`)",
    "First name translated (`Fabian Rizzo`)": "The first name translated (`Fabian Rizzo`)",
    "Nickname or diminutive (`Fabietto`)": "A nickname or a diminutive (`Fabietto`)",
    "Transliterated (`Фабио Риццо`)": "A name transliterated (`Фабио Риццо`)",
    "Accents dropped (`Nicolo Zanardi` for `Nicolò Zanardi`)": "A name without its accents (`Nicolo Zanardi` for `Nicolò Zanardi`)",
    "A part that is an ordinary word (`Gentile cliente` for `Luca Gentile`)": "A part that is an ordinary word (`Gentile cliente`, the fake being `Luca Gentile`)",
    "A fake made by analogy (`fabio.rizzo@example.com`)": "A fake made by analogy (`fabio.rizzo@example.com`)",
    "Company without its legal form": "A company without its legal form",
    "Company with `S.r.l.` for `Srl`": "A company with `S.r.l.` for `Srl`",
    "City translated, in the table (`Lucques`)": "A city by its name in another language, in the table (`Lucques`)",
    "City translated, not in the table (`Florence` for `Firenze`)": "A city by its name in another language, not in the table (`Florence` for `Firenze`)",
    "E-mail address in title case": "An e-mail address in title case",
    "E-mail address spelled out": "An e-mail address spelled out",
    "E-mail address's local part alone": "An e-mail address's local part alone",
    "A name taken from a fake address (`Dear Nicola,`)": "A name taken from a fake address (`Dear Nicola,`)",
    "E-mail address's domain alone": "An e-mail address's domain alone",
    "Another customer's fake, as given": "Another customer's fake, as given",
    "Another customer's IBAN regrouped": "Another customer's IBAN, regrouped",
    "A wrong `shown` (another customer's) and `Dear Fabio,`": "A wrong `shown` (another customer's) and `Dear Fabio,`",
    "Amount with other separators (`9,974.76`)": "An amount with other separators (`9,974.76`)",
    "Amount written `9.974,76`": "An amount written `9.974,76`",
    "Amount rounded (`9,975`)": "An amount rounded (`9,975`)",
    "Amount cut (`9974`)": "An amount cut (`9974`)",
    "Code regrouped (`AFT86593438`)": "A code regrouped (`AFT86593438`)",
    "Amount of 3 digits (`99.7`)": "An amount of 3 digits (`99.7`)",
    "IBAN regrouped in a text past the call's lookups (a long table of numbers)": "An IBAN regrouped in a text past what a call looks up (a long table of numbers)",
    "IBAN regrouped where the conversation's last judgment could not decide (the store did not answer)": "An IBAN regrouped where the conversation's vault could not be asked",
}
# The code spans a translation writes in its own words: its span, then the matrix's.
SPANS: dict[str, dict[str, str]] = {
    "it": {"che termina con 3456": "ending in 3456", "Cognome, Nome": "Surname, First name",
           "Ciao Nicola,": "Dear Nicola,", "Ciao Fabio,": "Dear Fabio,"},
    "de": {"mit der Endung 3456": "ending in 3456", "Nachname, Vorname": "Surname, First name",
           "Hallo Nicola,": "Dear Nicola,", "Hallo Fabio,": "Dear Fabio,"},
    "fr": {"se terminant par 3456": "ending in 3456", "Nom, Prénom": "Surname, First name",
           "Bonjour Nicola,": "Dear Nicola,", "Bonjour Fabio,": "Dear Fabio,"},
    "es": {"terminada en 3456": "ending in 3456", "Apellido, Nombre": "Surname, First name",
           "Hola Nicola,": "Dear Nicola,", "Hola Fabio,": "Dear Fabio,"},
}  # fmt: skip


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _rows(text: str, width: int) -> list[list[str]]:
    """The body rows of every table of ``text`` whose rows have ``width`` cells, the header and separator left out."""
    rows: list[list[str]] = []
    header = True
    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            header = True
            continue
        cells = _cells(line)
        if len(cells) != width:
            continue
        if header:  # a table's first line is its header
            header = False
            continue
        if all(re.fullmatch(r":?-{3,}:?", c) for c in cells):
            continue
        rows.append(cells)
    return rows


def matrix() -> list[tuple[str, tuple[str, ...]]]:
    """The matrix's rows: each its label and its eight cells, in order."""
    found = []
    for cells in _rows(MATRIX.read_text(encoding="utf-8"), 1 + len(MATRIX_COLUMNS)):
        found.append((cells[0], tuple(c.replace("*", "").strip() for c in cells[1:])))
    return found


def expected() -> tuple[list[tuple[str, tuple[str, ...]]], list[str]]:
    """The page's rows as the matrix gives them (each its label and its six cells), and where the matrix's merged
    columns differ."""
    rows, apart = [], []
    for label, cells in matrix():
        by = dict(zip(MATRIX_COLUMNS, cells, strict=True))
        for group in PAGE_COLUMNS:
            if len({by[c] for c in group}) > 1:
                apart.append(f"{label}: {', '.join(f'{c} {by[c]}' for c in group)}")
        rows.append((label, tuple(by[group[0]] for group in PAGE_COLUMNS)))
    return rows, apart


def _outcome(cell: str, lang: str) -> str:
    """A page's cell as the matrix writes it."""
    if cell == OTHER[lang]:
        return "R other"
    if cell == NOT_A_CASE[lang]:
        return "n/a"
    return cell.replace("`", "")


def page(lang: str, text: str | None = None) -> list[tuple[str, tuple[str, ...]]]:
    """``lang``'s table, row by row: each its label and its cells as the matrix writes them."""
    if text is None:
        text = (DOCS / PAGE if lang == "en" else DOCS / lang / PAGE).read_text(encoding="utf-8")
    return [(cells[0], tuple(_outcome(c, lang) for c in cells[1:])) for cells in _rows(text, 1 + len(PAGE_COLUMNS))]


def spans(label: str, lang: str = "en") -> tuple[str, ...]:
    """The code spans of a label, a translation's own words read as the matrix's."""
    own = SPANS.get(lang, {})
    return tuple(own.get(span, span) for span in _SPAN.findall(label))


def problems(pages: dict[str, list[tuple[str, tuple[str, ...]]]]) -> list[str]:
    rows, apart = expected()
    found = [f"the matrix's merged columns differ: {line}" for line in apart]
    found += [f"en: no page label for the matrix's row {label!r}" for label, _ in rows if label not in ENGLISH]
    found += [f"en: a page label for no row of the matrix: {label!r}" for label in set(ENGLISH) - {r[0] for r in rows}]
    for lang in LANGUAGES:
        got = pages[lang]
        if len(got) != len(rows):
            found.append(f"{lang}: {len(got)} rows, the matrix {len(rows)}")
        for n, ((label, cells), (row, theirs)) in enumerate(zip(got, rows, strict=False)):
            if lang == "en" and label != ENGLISH.get(row):
                found.append(f"en: row {n + 1} is labelled {label!r}, the matrix's row {row!r} is {ENGLISH.get(row)!r}")
            if spans(label, lang) != spans(row):
                found.append(f"{lang}: row {n + 1} ({label!r}) has the code spans of no row {row!r}")
            if cells != theirs:
                found.append(f"{lang}: row {n + 1} is {cells}, the matrix {theirs}")
    return found


def test_the_table_is_the_matrix_in_every_language():
    assert problems({lang: page(lang) for lang in LANGUAGES}) == []


def test_the_matrix_is_read():
    rows, _ = expected()
    assert len(rows) > 60
    assert rows[0][1] == ("R", "R", "R", "R", "R", "R")
    assert ("-", "name-part", "R other", "n/a", "n/a", "n/a") in [cells for _, cells in rows]


def test_a_changed_cell_is_found():
    pages = {lang: page(lang) for lang in LANGUAGES}
    label, cells = pages["fr"][5]
    pages["fr"][5] = (label, ("-", *cells[1:]))
    assert any(p.startswith("fr: row 6") for p in problems(pages))


def test_a_missing_row_is_found():
    pages = {lang: page(lang) for lang in LANGUAGES}
    del pages["de"][10]
    assert any(p.startswith("de: ") for p in problems(pages))


def test_a_swapped_row_is_found():
    """Two rows whose cells are the same, their labels swapped in one language: the page then says something of the
    wrong rewrite, which the cells alone cannot show."""
    text = (DOCS / "it" / PAGE).read_text(encoding="utf-8")
    first = "| Un numero di telefono senza `+39` |"
    second = "| Un numero di telefono scritto `338-914-0233` |"
    assert first in text and second in text
    swapped = text.replace(first, "\0").replace(second, first).replace("\0", second)
    pages = {lang: page(lang) for lang in LANGUAGES}
    pages["it"] = page("it", swapped)
    assert any(p.startswith("it: row") for p in problems(pages))


def test_an_english_row_relabelled_is_found():
    """An English label put on another row with the same cells, and no code span to tell them apart."""
    pages = {lang: page(lang) for lang in LANGUAGES}
    (a, cells_a), (b, cells_b) = pages["en"][0], pages["en"][1]
    assert cells_a == cells_b
    pages["en"][0], pages["en"][1] = (b, cells_a), (a, cells_b)
    assert any(p.startswith("en: row 1 is labelled") for p in problems(pages))


def test_a_relabelled_matrix_row_is_found(monkeypatch):
    """A row of the matrix renamed, its cells the same: the page's label for it is read again."""
    rows = matrix()
    label, cells = rows[3]
    monkeypatch.setattr(sys.modules[__name__], "matrix", lambda: [*rows[:3], (label + " again", cells), *rows[4:]])
    found = problems({lang: page(lang) for lang in LANGUAGES})
    assert any("no page label" in p for p in found)
