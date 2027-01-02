"""Values by the field they sit in: a column of a table, a JSON key or path, the key of ``key=value``.

A tool output that is data (a query's rows, an API's JSON, a log's ``key=value`` pairs) says what
each value is by its column or key. Three rules use that:

- **Names that say secret** (``password_hash``, ``api_key``, ``reset_token``): their values are
  secrets, even when the name is on a line of its own, as in a CSV header. Always on.
- **Your field rules** (``fields:``): the values of a field masked with its type, or kept in clear.
- **Strict data mode** (``data: strict``): every other value of the structure is masked, as STRUCT.

A value found by its field stays in its structure (class STRUCT): it never becomes a value masked
everywhere, so ``admin`` in a table leaves ``admin`` in code alone. Values of one or two characters
stay in clear: they say little, and a fake that short could not be told apart in an answer.

The structures found in a text are psql, CSV, TSV, markdown and HTML tables, the tables of a
browser's accessibility snapshot, lines of ``key=value`` pairs and ``"key": value`` fragments. A JSON document's
values are masked one by one, each with its path (``items[].sku``). A key a field rule names is read in more forms,
alone on its line too, and in a text of any length (``_NamedKeys``).
"""

from __future__ import annotations

import bisect
import fnmatch
import re
import urllib.parse
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import re2

from latet.config import FieldRule
from latet.engine import document
from latet.engine.detectors.base import DetectContext, quiet_options
from latet.engine.detectors.pii import DEFAULT_PHONE_REGIONS, phone_end
from latet.engine.detectors.structural import (
    _PLACEHOLDER,
    _STATUS,
    _key_kind,
    _status_name,
    _status_shaped,
    connection_secrets,
)
from latet.engine.types import EntityClass, Policy, SlotKind, Span

# Tools that read files: what they return is code or documents, never "data" for strict mode.
FILE_TOOLS = frozenset(
    {"read", "notebookread", "grep", "glob", "ls", "read_file", "view", "list_dir", "list_directory", "search_files"}
)
# Tools that bring public web content: search results and pages are not your data, and masking every
# title and address in them would leave the model nothing to read or cite. Left alone unless
# `data_tools` names them; the other detectors still apply.
WEB_TOOLS = frozenset({"websearch", "webfetch", "web_search", "web_fetch"})
# The file tools that return a file's text: what a rule of `data_files` can make data (a search's lines and a listing
# are not a file).
READ_TOOLS = frozenset({"read", "notebookread", "read_file", "view"})
# The tools that change a file and echo its lines (Claude Code's Edit, MultiEdit and Write print the lines around the
# change, numbered as a read prints them, lines the agent may never have read): a file a rule of `data_files` names is
# read there as a read of it is.
EDIT_TOOLS = frozenset({"edit", "multiedit", "write", "notebookedit", "edit_file", "write_file"})
_MARKDOWN = (".md", ".markdown", ".mdx")
_MAX_TEXT = 2_000_000  # characters looked through for structures
_SHORTEST = 3  # a value shorter than this stays in clear (secret names have their own lengths)
# The longest field a rule can name (``FieldRule.name``): a value's rule names its field up to this length.
_NAMED = next(m.max_length for m in FieldRule.model_fields["name"].metadata if hasattr(m, "max_length"))
_NOTHING = re.compile(r"(?i)^(?:|null|none|nil|n/a|-+|true|false|\(null\))$")
# What Latet writes in place of a value it redacts (``Masker._apply``: ``[REDACTED:<its type>]``, the type in capitals,
# a field rule's own type in whatever characters it is written): no value of yours, and the one placeholder a secret
# field rule of your own leaves alone. The built-in names leave every placeholder (``_PLACEHOLDER``); a rule of yours
# masks the rest (`$Pa55word`, `<secret>` are passwords too).
_REDACTED = re.compile(r"^\[REDACTED:[^\]]+\]$")
# The words a name that says secret holds, which a text must hold somewhere for there to be anything to look for
# (``_secretish``), in any case. Read by RE2, in time in proportion to the text and letting the other threads run:
# Python's re read 4 MiB in a third of a second, holding the interpreter, and every other thread waited (an event
# loop's too). Case-insensitively as Python's re read them, which takes a dotted capital I and a dotless i for an i:
# RE2 takes neither, so they are named. Its other cases are Python's (a long s for an s, the Kelvin sign for a k).
_SECRETISH = re2.compile(
    "(?i)pass|pwd|secret|token|key|cred|auth|salt|"
    "cook[i\N{LATIN CAPITAL LETTER I WITH DOT ABOVE}\N{LATIN SMALL LETTER DOTLESS I}]e|dsn|bearer",
    quiet_options(),
)
# A value that names another rather than holding one, which strict data mode leaves in clear: a template's or a
# shell's interpolation of a variable (`${from}`, `{{ subject }}`, `$MAIL_FROM`, `%APPDATA%`, `%(name)s`,
# `{recipient}`), as code a command prints holds it. Narrower than the secret names' placeholders (``_PLACEHOLDER``):
# `<ann@acme.com>` or `[Ann Ross]` is a value of yours, and so are `$Secr3tPass` and `{marta.galli}` (a shell's
# variable is named in capitals, a format's field has no dots).
_INTERPOLATION = re2.compile(
    r"^(?:\$\{\s*[A-Za-z_$][\w$.]*\s*\}|\{\{\s*[A-Za-z_][\w.]*\s*\}\}|\$[A-Z_][A-Z0-9_]*|%[A-Za-z_]\w*%|"
    r"%\([A-Za-z_]\w*\)[sdifr]|\{[A-Za-z_]\w*\})$",
    quiet_options(),
)
# The attributes of markup that say how a page looks (an email template a command prints): `style="display: block"`,
# `class="btn"`. Strict data mode leaves their values in clear inside a tag alone, and a style that loads an address
# (`url(...)`) masked; a data attribute beside them is data, and a column, a key or a log field named class holds a
# school's or a clinic's class.
_MARKUP_FIELDS = frozenset({"style", "class", "classname"})
# A column name of a CSV header: an identifier, or up to three words (`First Name`), never prose.
_COLUMN = re.compile(r"^[A-Za-z_][\w.\-]{0,47}(?: [\w.\-]{1,24}){0,2}$")


@dataclass(frozen=True, slots=True)
class Cell:
    start: int
    end: int
    field: str
    markup: bool = False  # an attribute inside a tag of markup (``<a class="btn">``)
    alone: bool = False  # read because a field rule names its key (``_NamedKeys``), alone on its line or not


def _lines(text: str) -> list[tuple[int, str]]:
    out, pos = [], 0
    for line in text.splitlines(keepends=True):
        out.append((pos, line.rstrip("\r\n")))
        pos += len(line)
    return out


def _strip(line: str, start: int, end: int) -> tuple[int, int]:
    while start < end and line[start] in " \t":
        start += 1
    while end > start and line[end - 1] in " \t":
        end -= 1
    return start, end


def _split(line: str, sep: str) -> list[tuple[int, int]]:
    """Fields of a separated line as (start, end), outside double quotes; quotes are left out.

    The separators and the quotes are searched for (``str.find``), each part of the line once: a line read a character
    at a time in Python cost most of a long read of saved sessions (``latet leak``), whose code and prose are full of
    commas. Each quote opens or closes a quoted run, in which a separator is none."""
    fields, start = [], 0
    at, quote = line.find(sep), line.find('"')
    while at >= 0:
        if quote < 0 or at < quote:
            fields.append((start, at))
            start = at + 1
            at = line.find(sep, start)
            continue
        closed = line.find('"', quote + 1)
        if closed < 0:
            break  # quoted to its end: no separator after counts
        quote = line.find('"', closed + 1)
        if at < closed:
            at = line.find(sep, closed + 1)
    fields.append((start, len(line)))
    out = []
    for a, b in fields:
        a, b = _strip(line, a, b)
        if b - a >= 2 and line[a] == '"' and line[b - 1] == '"':
            a, b = a + 1, b - 1
        out.append((a, b))
    return out


# --- tables --------------------------------------------------------------------------------------

_PSQL_RULE = re.compile(r"^[ \t]*-+(?:\+-+)+[ \t]*$")
# Each run of blanks, dashes or colons is taken whole and never given back (``*+``), which no line that is a rule needs:
# the same lines, each read once, where the blanks beside an optional ``|`` were shared out between the two runs in
# every way first, and a line of twenty thousand blanks held the interpreter for three seconds and a half.
_MD_RULE = re.compile(r"^[ \t]*+\|?[ \t]*+:?+-{3,}+:?+[ \t]*+(?:\|[ \t]*+:?+-{3,}+:?+[ \t]*+)+\|?[ \t]*+$")


# Tables drawn with box characters (Node's console.table, psql's unicode style, the CLIs that draw so): their vertical
# bars read as ``|`` (one character for one, so every place stays), the rule under their header as a rule.
_BOX_BARS = str.maketrans({"│": "|", "┃": "|", "║": "|"})
_BOX_RULE = re.compile(r"^[ \t]*+[├┝┠┣╞╟╠]?+[─━═]++(?:[┼┿╂╋╪╫╬][─━═]++)++[┤┥┨┫╡╢╣]?+[ \t]*+$")
_QUOTES = ("'", '"')
# The field of a table's row that does not fit its columns, masked whole: no column's name, so that no rule keeping a
# column in clear (`row`) keeps it.
_ROW = "(row)"


def _box_tables(text: str, lines: list[tuple[int, str]], used: set[int]) -> tuple[list[Cell], set[int]]:
    """The cells of the tables drawn with box characters, without the quotes console.table writes around a string."""
    plain = [(b, line.translate(_BOX_BARS)) if i not in used else (b, "") for i, (b, line) in enumerate(lines)]
    found, rows = _pipe_tables(plain, _BOX_RULE, outer=True)
    out = []
    for cell in found:
        start, end = cell.start, cell.end
        if end - start >= 2 and text[start] in _QUOTES and text[end - 1] == text[start]:
            start, end = start + 1, end - 1
        out.append(Cell(start, end, cell.field))
    return out, rows


def _pipes(line: str, left: bool, right: bool) -> list[tuple[int, int]]:
    """Segments between ``|``; with ``left`` (``right``), the empty one before the first (after the last) goes: the
    table's outer border."""
    bounds = [-1, *[i for i, c in enumerate(line) if c == "|"], len(line)]
    segments = [_strip(line, bounds[i] + 1, bounds[i + 1]) for i in range(len(bounds) - 1)]
    if left and segments and line[: bounds[1]].strip() == "":
        segments = segments[1:]
    if right and segments and line[bounds[-2] + 1 :].strip() == "":
        segments = segments[:-1]
    return segments


def _pipe_tables(lines: list[tuple[int, str]], rule: re.Pattern[str], outer: bool) -> tuple[list[Cell], set[int]]:
    """The cells of the tables whose columns ``|`` parts. With ``outer`` a table may have an outer border, as its
    header says: a table without one (psql's) has an empty first or last cell where a value is NULL. A row that does not
    fit its columns (a bar inside a value) is one cell, the row's (``_ROW``): strict data mode masks it whole."""
    cells: list[Cell] = []
    used: set[int] = set()
    i = 0
    while i + 1 < len(lines):
        header, separator = lines[i][1], lines[i + 1][1]
        if "|" not in header or not rule.match(separator):
            i += 1
            continue
        left, right = outer and header.lstrip().startswith("|"), outer and header.rstrip().endswith("|")
        names = [header[a:b] for a, b in _pipes(header, left, right)]
        used.update((i, i + 1))
        j = i + 2
        while j < len(lines) and "|" in lines[j][1]:
            base, line = lines[j]
            segments = _pipes(line, left, right)
            if len(segments) == len(names):
                cells += [Cell(base + a, base + b, name) for (a, b), name in zip(segments, names, strict=True) if b > a]
            elif segments:
                cells.append(Cell(base + segments[0][0], base + segments[-1][1], _ROW))
            used.add(j)
            j += 1
        i = j
    return cells, used


def _may_be_named(header: str, sep: str) -> bool:
    """Whether the first field of ``header`` may be a column's name, seen before the line is split: most lines with a
    comma are code or prose, whose first field is none. A quote before the first separator: the split tells."""
    first = header[: header.find(sep)]
    if '"' in first:
        return True
    start, end = _strip(first, 0, len(first))
    return _COLUMN.match(first[start:end]) is not None


def _delimited(lines: list[tuple[int, str]], used: set[int]) -> list[Cell]:
    """CSV, TSV and semicolon tables: a header of names, then rows with as many fields."""
    cells: list[Cell] = []
    i = 0
    while i + 1 < len(lines):
        if i in used:
            i += 1
            continue
        header = lines[i][1]
        sep = next((s for s in ("\t", ",", ";") if s in header), None)
        if sep is None or not _may_be_named(header, sep):
            i += 1
            continue
        names = [header[a:b] for a, b in _split(header, sep)]
        if len(names) < 2 or not all(_COLUMN.match(n) for n in names):
            i += 1
            continue
        rows: list[Cell] = []
        j = i + 1
        while j < len(lines) and j not in used:
            base, line = lines[j]
            fields = _split(line, sep or ",")
            if len(fields) != len(names):
                break
            rows += [Cell(base + a, base + b, name) for (a, b), name in zip(fields, names, strict=True) if b > a]
            j += 1
        # Names of more words could be a sentence with commas: such a header needs two rows under it.
        if j - i - 1 >= (2 if any(" " in n for n in names) else 1):
            cells += rows
        i = j if j > i + 1 else i + 1
    return cells


# An HTML table's rows and cells are what ``<tr\b[^>]*>(.*?)</tr>`` and ``<(t[hd])\b[^>]*>([^<]*)</t[hd]>`` find, read
# once from start to end: those patterns read the text again to its end from every row or cell left open, and a text
# of rows opened twenty thousand times held the interpreter for seven seconds (an hour at the detector's two million
# characters).
_ROW_OPEN = re.compile(r"<tr\b", re.I)
_ROW_CLOSE = re.compile(r"</tr>", re.I)
_CELL_OPEN = re.compile(r"<(t[hd])\b", re.I)
_CELL_CLOSE = re.compile(r"</t[hd]>", re.I)


def _rows(text: str) -> Iterator[tuple[int, int]]:
    """Where each row of an HTML table holds its cells: from the end of its tag (the first ``>`` after ``<tr``) to the
    first ``</tr>`` after it. A row whose tag or whose end is not there is none, nor is any row after it, whose tag and
    end would come later still."""
    pos = 0
    while (opened := _ROW_OPEN.search(text, pos)) is not None:
        tag_end = text.find(">", opened.end())
        closed = _ROW_CLOSE.search(text, tag_end + 1) if tag_end >= 0 else None
        if closed is None:
            return
        yield tag_end + 1, closed.start()
        pos = closed.end()


def _row_cells(row: str) -> Iterator[tuple[str, int, int]]:
    """Each cell of a row: its tag's name (``td``, ``th``) and where its text is, from the end of its tag to the next
    ``<``, which must close it (``</td>``, ``</th>``). A cell that is not closed there is none, nor is any other cell
    begun in its tag, which ends where its tag ends: the next one begins at that ``<`` at the earliest."""
    pos = 0
    while (opened := _CELL_OPEN.search(row, pos)) is not None:
        tag_end = row.find(">", opened.end())
        text_end = row.find("<", tag_end + 1) if tag_end >= 0 else -1
        if text_end < 0:
            return
        closed = _CELL_CLOSE.match(row, text_end)
        if closed is None:
            pos = text_end
            continue
        yield opened.group(1), tag_end + 1, text_end
        pos = closed.end()


def _html(text: str) -> list[Cell]:
    cells: list[Cell] = []
    names: list[str] = []
    for base, stop in _rows(text):
        row = text[base:stop]
        found = list(_row_cells(row))
        if found and all(name.lower() == "th" for name, _, _ in found):
            names = [row[a:b].strip() for _, a, b in found]
            continue
        for index, (_, a, b) in enumerate(found):
            start, end = base + a, base + b
            while start < end and text[start].isspace():
                start += 1
            while end > start and text[end - 1].isspace():
                end -= 1
            if end > start:
                cells.append(Cell(start, end, names[index] if index < len(names) else f"column {index + 1}"))
    return cells


_SNAP_HEADER = re.compile(r'\bcolumnheader "((?:[^"\\]|\\.)*)"')
_SNAP_CELL = re.compile(r'\b(?:grid)?cell "((?:[^"\\]|\\.)*)"')
_SNAP_ROW = re.compile(r"(?:^|[\s-])row\b")
_SNAP_TABLE = re.compile(r"(?:^|[\s-])(?:table|grid)\b")


def _snapshot(lines: list[tuple[int, str]]) -> list[Cell]:
    """Tables in a browser's accessibility snapshot: ``columnheader "Name"``, then ``cell "Marta"``."""
    cells: list[Cell] = []
    names: list[str] = []
    index = 0
    for base, line in lines:
        if _SNAP_TABLE.search(line) and "cell" not in line and "columnheader" not in line:
            names, index = [], 0
        header = _SNAP_HEADER.search(line)
        if header:
            names.append(header.group(1))
            continue
        cell = _SNAP_CELL.search(line)
        if cell:
            if cell.end(1) > cell.start(1):
                field = names[index] if index < len(names) else f"column {index + 1}"
                cells.append(Cell(base + cell.start(1), base + cell.end(1), field))
            index += 1
        elif _SNAP_ROW.search(line):
            index = 0
    return cells


# --- key=value and "key": value -----------------------------------------------------------------

_KV = re.compile(r'(?<![\w.\-/])([A-Za-z_][\w.\-]{0,40})=("([^"\n]{0,2000})"|[^\s&,;"\'<>()\[\]{}]{1,2000})')
_JSONISH = re.compile(r'"([A-Za-z_][\w.\-]{0,64})"\s*:\s*(?:"((?:[^"\\\n]|\\.){0,4000})"|(-?\d+(?:\.\d+)?)(?![\w.]))')


def _kv_pairs(line: str, regions: Sequence[str]) -> list[tuple[re.Match[str], int]]:
    """The ``key=value`` pairs of a line, each with where its value ends: at the first space or delimiter, but over the
    groups of a phone number that begins it (``phone=+39 347 123 4567``), whose spaces are no end."""
    pairs: list[tuple[re.Match[str], int]] = []
    for m in _KV.finditer(line):
        end = m.end()
        if m.group(3) is None:  # not quoted
            stop = phone_end(line, m.start(2), regions, limit=end)
            if stop is not None and stop > end:
                end = stop
        pairs.append((m, end))
    return pairs


def _key_values(lines: list[tuple[int, str]], regions: Sequence[str] = DEFAULT_PHONE_REGIONS) -> list[Cell]:
    """``key=value`` pairs on log lines (two or more, apart by spaces only, so that a sentence holding an ``=`` is no
    data) and ``"key": value``. A key a field rule names is read alone too, and in more forms (``_NamedKeys``)."""
    cells: list[Cell] = []
    for base, line in lines:
        if "=" in line:
            angles = _angles(line)
            run: list[tuple[re.Match[str], int]] = []
            for pair in _kv_pairs(line, regions):
                if run and line[run[-1][1] : pair[0].start()].strip(" \t"):
                    if len(run) >= 2:
                        cells += [_kv_cell(base, line, r, end, angles) for r, end in run]
                    run = []
                run.append(pair)
            if len(run) >= 2:
                cells += [_kv_cell(base, line, r, end, angles) for r, end in run]
        if '":' in line or '" :' in line:
            for m in _JSONISH.finditer(line):
                group = 2 if m.group(2) is not None else 3
                if m.end(group) > m.start(group):
                    cells.append(Cell(base + m.start(group), base + m.end(group), m.group(1)))
    return cells


_ANGLE = re.compile(r"[<>]")


def _angles(line: str) -> tuple[list[int], list[int]]:
    """Where the ``<`` and the ``>`` of a line are, in order: a pair asks for the last of each before it once, not by
    reading back through the line, which costs the square of its length on a long line of pairs."""
    opens: list[int] = []
    closes: list[int] = []
    if "<" in line:
        for m in _ANGLE.finditer(line):
            (opens if m.group() == "<" else closes).append(m.start())
    return opens, closes


def _last_before(places: list[int], at: int) -> int:
    """The last of ``places`` (in order) before ``at``, or -1."""
    i = bisect.bisect_left(places, at)
    return places[i - 1] if i else -1


def _kv_cell(base: int, line: str, m: re.Match[str], end: int, angles: tuple[list[int], list[int]]) -> Cell:
    """``end``: where the pair ends (``_kv_pairs``): a quoted value ends inside it, before its quote. ``angles``: where
    the line's ``<`` and ``>`` are (``_angles``)."""
    group = 3 if m.group(3) is not None else 2
    # An attribute of markup: quoted, inside a tag (``<`` and a name before it, no ``>`` between), not after one.
    markup = False
    if group == 3 and angles[0]:
        tag = _last_before(angles[0], m.start())
        markup = tag > _last_before(angles[1], m.start()) and line[tag + 1 : tag + 2].isalpha()
    return Cell(base + m.start(group), base + (m.end(group) if group == 3 else end), m.group(1), markup)


# --- a key your field rules name, in any form ------------------------------------------------------------------------

_KEY_CHAR = rb"[\w.\-]"  # a character of a key, of the text's UTF-8 read byte by byte (RE2's Latin-1)
_KEY_STAR = rb"(?:[\w.\-]|[\x80-\xff])*"  # a rule's `*` inside a key: a letter of any alphabet too
_BARE_VALUE = re.compile(r"[^\s&,;\"'<>()\[\]{}]+")  # a value not in quotes, as a pair's (``_KV``)
# A value not in quotes after a key whose quotes are escaped (JSON written inside a string): up to the backslash of an
# escape too (``{\"pin\":580274\n``).
_BARE_ESCAPED = re.compile(r"[^\s&,;\"'<>()\[\]{}\\]+")
_IN_QUOTES = {q: re.compile(rf"(?:[^{q}\\\n]++|\\.)*+") for q in ("'", '"')}  # up to the quote that closes it
_COMMENT = re.compile(r"[ \t]#")  # a YAML value's comment
_BLOCK = re.compile(r"[|>][+-]?[1-9]?[+-]?[ \t\r]*")  # what begins a YAML block (``pin: |``): its value is below
_PREFIX = re.compile(r"[bBrRuUfF]{1,2}(?=[\"'])")  # a string's prefix (``b"..."``, ``rb'...'``, ``f"..."``)
# Where a value read from a line's start inside a JSON string ends (``_heads_line``): at a quote, the backslashes that
# escape it left out, or at an escape of a line break or a tab, its letter blanked out (``escapes.blanked``) or not;
# the backslashes written as two each before it are the value's.
_STRING_END = re.compile(r'(?<!\\)((?:\\\\)*)(?:\\?"|\\[nrt ])')
# The blanks around a sign and after a YAML key's colon, a no-break space too (``pin\u00a0=``, ``PIN\u202f:``).
_BLANKS = (" ", "\t", "\u00a0", "\u202f")
# A line of JSON, as a document written undecoded holds it (``_Lines.json``): after its blanks, ``{"``, ``["`` or
# ``[{``, a member's key (``"stdout":``), or a string alone on its line (as jq writes one, its comma after it).
_JSON_STRING = r'"(?:[^"\\\n]++|\\.)*+"'
_JSON_LINE = re.compile(r'[ \t]*(?:\{[ \t]*"|\[[ \t]*["{]|' + _JSON_STRING + r"[ \t]*(?::|,?[ \t]*\r?\Z))")
# What JSON never writes: a backslash written alone before a character it escapes none of (``\U``, ``\7``). A line that
# holds one is no line of JSON. A space after it is an escape's letter blanked out (``escapes.blanked``).
_NOT_JSON_ESCAPE = re.compile(r'(?<!\\)(?:\\\\)*+\\[^"\\/bfnrtu ]')
# The escapes of JSON's a value on a line of JSON stops at (``_before_escape``): those whose character ends a value not
# in quotes once read (a line break, a tab, a form feed, a quote), or an escape's letter blanked out. The others are the
# value's: a slash (``\/``, as PHP writes one), a backspace, a character written as ``\u`` and four hex digits (as
# Python writes a letter past ASCII). The value goes on after each once read: stopped there, its tail left in clear.
_JSON_ESCAPES = '"nrtf '
_BLANK_BYTES = rb"(?:[ \t]|\xc2\xa0|\xe2\x80\xaf)*"
# A tag that closes one of XML (``</pin>``), its name in group 1.
_CLOSING_TAG = re.compile(r"</([^\s<>/]+)[ \t]*>")
# What a line may hold before a YAML key: its indentation, a list's ``- `` (markdown's ``* ``, ``+ ``, ``1. ``, ``1) ``
# too), and the number a read tool gives the line (``files._NUMBERED``).
_LINE_HEAD = re.compile(r"(?:[ \t]*\d+(?:\t|→|\| ))?[ \t]*(?:(?:[-*+]|\d+[.)])[ \t]+)?")
_HEAD_CHARS = frozenset(" \t-*+.)0123456789→|")
_NOT_HEADING, _HEADS_LINE, _HEADS_STRING = range(3)  # where a key stands (``_heads_line``)
# The bytes of UTF-8 that continue a character, the others begin one: a byte's place to a character's (``_Chars``).
_CONTINUING = bytes(range(0x80, 0xC0))


_PAIR, _DASHED, _TAG = range(3)  # the forms ``_keys_pattern`` finds a key in, by the group that holds it


def _keys_pattern(names: Sequence[str]) -> bytes:
    """One pattern for the keys of all ``names``: a key the text writes (in small letters) whose whole or last part a
    name could match (``*``: any characters of a key), followed by what begins a value written after it. Its first
    group is a key followed by ``=`` or ``:`` (after the quote and the bracket that close it, the quote escaped or not,
    markdown's bold, and blanks): ``pin=``, ``PIN='``, ``pin = ``, ``pin: ``, ``os.environ["PIN"] =``, ``{\\"pin\\": ``,
    ``**PIN**:``; its second, a key with a dash before it, followed by a blank: ``--pin 580274``; its third, the name of
    a tag of XML that opens it, after its namespace's prefix: ``<pin>``, ``<cfg:pin type="code">``. It finds more than
    the rules name, never less (``_NamedKeys.cells`` asks the rules)."""
    alternatives = sorted({b"".join(_KEY_STAR if c == "*" else re2.escape(_utf8(c)) for c in n.lower()) for n in names})
    key = _KEY_CHAR + rb"*(?:" + b"|".join(alternatives) + b")"
    return (
        rb"(" + key + rb")(?:\\*[\"'])?\]?(?:\*\*)?" + _BLANK_BYTES + rb"[=:]"
        rb"|(-" + key + rb")[ \t]"
        rb"|<((?:" + _KEY_CHAR + rb"+:)?" + key + rb")[ \t/>]"
    )


def _compiled_keys(names: Sequence[str]) -> list[Any]:
    """``_keys_pattern`` compiled: one pattern, or for rules too many for one (thousands of long names), the fewest
    that hold them, each of half the names of the one too large."""
    try:
        return [re2.compile(_keys_pattern(names), quiet_options(encoding=re2.Options.Encoding.LATIN1))]
    except re2.error:
        if len(names) == 1:
            raise
        half = len(names) // 2
        return _compiled_keys(names[:half]) + _compiled_keys(names[half:])


class _Chars:
    """The place of a character of ``text`` from the place of a byte of its UTF-8 (``_utf8``), asked in order: the bytes
    between two places are counted once, a character for each byte that begins one."""

    def __init__(self, data: bytes, length: int) -> None:
        self.data = data
        self.same = len(data) == length  # all ASCII: a byte is a character
        self.byte = self.char = 0

    def at(self, byte: int) -> int:
        if self.same:
            return byte
        if byte < self.byte:  # asked out of order: counted again from the start
            self.byte = self.char = 0
        self.char += len(self.data[self.byte : byte].translate(None, _CONTINUING))
        self.byte = byte
        return self.char


class _NamedKeys:
    """The keys your field rules name (a rule that masks its field's values: ``mask: false`` names none), found in a
    text in one pass whatever the number of rules, with the value written after each, in each form one is written in:

    - a pair, its value in quotes or not: ``pin=580274``, ``PIN='580274'``, ``pin="580274"``, blanks around its ``=``
      (``pin = 580274``, a no-break space too), and ``==``, ``===``, ``:=``, ``=>``; a string with a prefix, the
      string the value (``PIN = b"580274"``, ``f'580274'``);
    - an option: ``--pin=580274``, ``-pin=580274``, ``-Dpin=580274`` (Java's), ``--pin 580274``;
    - a key in quotes, in brackets or not: ``os.environ["PIN"] = "580274"``, ``config['pin'] = '580274'``,
      ``{'pin': '580274'}``, ``'pin' => '580274'``;
    - a YAML key at its line's start (after its indentation, a list's ``- `` or markdown's bullet, a read tool's line
      number, markdown's bold): ``pin: 580274``, ``PIN:580274``, ``* PIN: 580274``, ``**PIN:** 580274``, its value to
      the line's end or its comment; a line's start inside a JSON string read as written too (``_heads_line``);
    - JSON written inside a string, its quotes escaped once or more: ``{\\"pin\\": \\"580274\\"}``,
      ``{\\"pin\\":580274}``, ``{\\\\\\"pin\\\\\\": ...}``; a value in quotes escaped so is read the same after
      any key a rule names (``pin=\\"580274\\"``);
    - a tag of XML, on one line: ``<pin>580274</pin>``, ``<cfg:pin type="code">580274</cfg:pin>``, its value up to the
      tag that closes it, or without one on its line the word written right after it (``<pin>580274``);
    - and so ``export PIN=``, ``$env:PIN=``, ``$pin = ``, ``self.pin = ``, a URL's query, an attribute, a path
      (``printer.pin=``, named by its last part as a rule names a field).

    A pair alone on its line is read so, which a pair no rule names never is (a sentence holding an ``=`` is no data).
    The value is the rule's statement whatever it looks like (``pin: int``): only what says nothing (``None``, ``true``,
    as any field's: ``FieldDetector._value``) stays in clear. A key no rule names is read in none of these forms. Read
    in none either: a YAML block (``pin: |``, its value on the lines below, its marker no value), a colon inside a line
    (``Enter the pin: 580274``), a key and its ``=`` on two lines, a key after a ``/`` (``/pin:580274``,
    ``/srv/pin=580274``), a tag whose value is on lines of its own, ``!=``, a string in three quotes
    (``PIN = \"\"\"580274\"\"\"``), a value in brackets (``pin=(580274)``)."""

    def __init__(self, names: Sequence[str]) -> None:
        self.patterns = _compiled_keys(list(names))

    def cells(self, text: str, masks: Callable[[str], bool], regions: Sequence[str]) -> list[Cell]:
        """The values in ``text`` of the keys whose values a rule masks (``masks``), each read once (a key inside a
        value read is not looked at). In time in proportion to the text, whatever its length: RE2 looks for every name
        at once, in the text in small letters (``İ`` alone is two in small letters: it stands as ``i``), and each key it
        finds is read where it stands."""
        lowered = text.replace("\u0130", "i").lower()
        data = _utf8(lowered)
        found: list[tuple[int, int, int]] = []
        for pattern in self.patterns:
            for m in pattern.finditer(data):
                form = _PAIR if m.start(1) >= 0 else _DASHED if m.start(2) >= 0 else _TAG
                found.append((m.start(form + 1), m.end(form + 1), form))
        if len(self.patterns) > 1:
            found.sort()
        chars = _Chars(data, len(text))
        lines = _Lines(text)
        out: list[Cell] = []
        after = 0
        for start, end, form in found:
            key_start = chars.at(start)
            if key_start < after:
                continue
            key_end = chars.at(end)
            if form == _TAG:
                cell = _tag_value(text, key_start, key_end, masks, lines)
            else:
                cell = _named_value(text, key_start, key_end, form == _DASHED, masks, regions, lines)
            if cell is not None:
                out.append(cell)
                after = cell.end
        return out


def _named_value(
    text: str,
    start: int,
    end: int,
    dashed: bool,
    masks: Callable[[str], bool],
    regions: Sequence[str],
    lines: _Lines,
) -> Cell | None:
    """The value written after the key ``text[start:end]`` (``_NamedKeys``), if a rule masks the key's values and the
    value is written in a form read here; ``dashed``: the key has a dash before it, and a blank after it."""
    before = text[start - 1] if start else "\n"
    if before == "/":
        return None  # a part of a path (``/srv/pin=``), as a pair's key is never read after one (``_KV``)
    escapes = _escapes(text, start - 1) if before in ("'", '"') else 0
    if escapes and not text.startswith("\\" * escapes + before, end):
        escapes = 0  # its quote escaped before it, not after it
    quoted = before in ("'", '"') and text.startswith(before, end + escapes)
    token = text[start:end]
    key = token if quoted else token.lstrip("-")
    dashes = len(token) - len(key)
    java = False
    if not key:
        return None
    if not masks(key):
        if dashes == 1 and key.startswith("D") and len(key) > 1 and masks(key[1:]):
            key, java = key[1:], True  # -Dpin=580274
        elif not dashes and not quoted and key[0] in "nrt" and _escapes(text, start) % 2 and masks(key[1:]):
            # The letter of an escape before it, a line break or a tab written in a JSON string (``\\npin=``).
            start, key = start + 1, key[1:]
        else:
            return None
    bold = start >= 2 and not quoted and text.startswith("**", start - 2)  # markdown's ``**PIN:**``
    at = end
    if quoted:
        at += escapes + 1
        if text.startswith("]", at):
            at += 1
    elif bold and text.startswith("**", at):
        at += 2  # **PIN**: 580274
    sign = _blanks(text, at)
    char = text[sign : sign + 1]
    yaml = _NOT_HEADING
    if char == "=":
        begins = sign + 1
        while begins < sign + 3 and text.startswith("=", begins):
            begins += 1  # == and ===: a comparison reads its value
        if begins == sign + 1 and text.startswith(">", begins):
            begins += 1  # =>
    elif char == ":":
        begins = sign + 1
        if text.startswith("=", begins):
            begins += 1  # :=
        elif not quoted:
            # A key not in quotes before a colon is YAML's, alone at its line's start (a line written inside a JSON
            # string too), its colon followed by a blank or not (``PIN:580274``): a colon in a line
            # (``def check(pin: int)``, a sentence) reads nothing.
            yaml = _heads_line(text, start - 2 if bold else start)
            if dashes or yaml == _NOT_HEADING:
                return None
            if bold and text.startswith("**", begins):
                begins += 2  # **PIN:** 580274
    elif dashed and not java and sign > at and char not in ("", "-", "\r", "\n"):
        begins = sign  # --pin 580274: the next word, if it is no option
    else:
        return None
    value = _blanks(text, begins)
    first = text[value : value + 1]
    if first in ("", "\r", "\n"):
        return None
    if yaml and value == begins and first == "\\" and _escape_letter(text, value) in ("n", "r", "t", " "):
        return None  # ``pin:\n``: a line break (or a tab) written as an escape right after the colon, no value
    if (prefix := _PREFIX.match(text, value)) is not None:
        value = prefix.end()  # a string with a prefix (``b"580274"``): the string is the value, its prefix as written
    lead = value
    while text.startswith("\\", lead):
        lead += 1
    level, opens = lead - value, text[lead : lead + 1]
    if opens in ("'", '"'):
        inside = lead + 1
        if level:  # in quotes escaped (``\\"580274\\"``): up to the quote escaped as they are
            return Cell(inside, _escaped_end(text, inside, opens, level, lines.end(inside)), key, alone=True)
        closes = _IN_QUOTES[opens].match(text, inside)
        stop = closes.end() if closes is not None else inside  # never closed: to the line's end
        return Cell(inside, stop, key, alone=True)
    if yaml:
        stop = lines.end(value)
        if yaml == _HEADS_STRING and (closes := _STRING_END.search(text, value, stop)) is not None:
            # A line of a JSON string: to the string's end or its next line.
            stop = closes.start() if closes.group(0).endswith('"') else closes.end(1)
        comment = _COMMENT.search(text, value, stop)
        stop = comment.start() if comment is not None else stop
        if _BLOCK.fullmatch(text, value, stop):
            return None  # a YAML block: its value is on the lines below, not read
        return Cell(value, stop, key, alone=True)
    bare = (_BARE_ESCAPED if escapes else _BARE_VALUE).match(text, value)
    if bare is None:
        return None
    stop = bare.end()
    if not escapes and not quoted and lines.json(value):
        # A pair written inside a string on a line of JSON: a backslash written alone begins an escape, and the value
        # stops at one that ends it once read (``\\n``, ``\\"``), as the string's reading ends it; at one it goes on
        # after (``\\/``), and at two backslashes (``C:\\\\temp``), it does not. After a key in quotes, JSON's bare
        # value holds no backslash: YAML's (``"pin": C:\\temp``).
        stop = _before_escape(text, value, stop)
        if stop <= value:
            return None
    phone = phone_end(text, value, regions, limit=stop)  # a phone number's groups, as a pair's (``_kv_pairs``)
    return Cell(value, phone if phone is not None and phone > stop else stop, key, alone=True)


def _escapes(text: str, at: int, start: int = 0) -> int:
    """How many backslashes are written right before ``at``, from ``start`` on."""
    begins = at
    while begins > start and text[begins - 1] == "\\":
        begins -= 1
    return at - begins


def _escaped_end(text: str, inside: int, quote: str, level: int, stop: int) -> int:
    """Where a value in quotes escaped ``level`` times, from ``inside``, ends: before the quote that closes it and its
    ``level`` backslashes (``\\"`` in JSON written in a string, ``\\\\\\"`` in one written in a string twice). A quote
    closes it when the run of backslashes before it is ``level`` long, give or take a multiple of ``2 * (level + 1)``:
    the others are the value's own, escaped as it is (in JSON written in a string, ``\\\\\\"`` is a quote of the value's
    own). Never closed: to ``stop``, its line's end."""
    period = 2 * (level + 1)
    at = inside
    while (closes := text.find(quote, at, stop)) >= 0:
        if _escapes(text, closes, inside) % period == level:
            return closes - level
        at = closes + 1
    return stop


class _Lines:
    """The line of ``text`` the keys found in it (``_NamedKeys.cells``, in order) stand on: where it ends, the ``>``
    after a place on it, the tags that close one of XML on it (``</pin>``), each looked through once whatever the number
    of keys on the line, so that a text of one line of megabytes is read in time in proportion to it."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.start = self.stop = -1
        self.after = self.angle = -1  # the last ``>`` looked for: from ``after``, at ``angle`` (-1: none on the line)
        self.closing: dict[str, list[int]] | None = None
        self.json_line: bool | None = None

    def end(self, at: int) -> int:
        """Where the line ``at`` is on ends."""
        if not self.start <= at <= self.stop:
            stop = self.text.find("\n", at)
            self.start, self.stop = at, len(self.text) if stop < 0 else stop
            self.after = self.angle = -1
            self.closing = self.json_line = None
        return self.stop

    def json(self, at: int) -> bool:
        """Whether the line ``at`` is on is JSON's, as a document written undecoded holds it: it begins as JSON does
        (``_JSON_LINE``), and holds no backslash JSON never writes (``_NOT_JSON_ESCAPE``). A log line's prefix
        (``[INFO]``, ``[2026-12-17 10:00:01]``) and a CSV row (``"note","..."``) are no line of JSON."""
        stop = self.end(at)
        if self.json_line is None:
            begins = self.text.rfind("\n", 0, at) + 1
            self.json_line = (
                _JSON_LINE.match(self.text, begins, stop) is not None
                and _NOT_JSON_ESCAPE.search(self.text, begins, stop) is None
            )
        return self.json_line

    def angle_after(self, at: int) -> int:
        """Where the first ``>`` from ``at`` on its line is, or -1."""
        stop = self.end(at)
        if self.after < 0 or at < self.after or (self.angle >= 0 and self.angle < at):
            self.after, self.angle = at, self.text.find(">", at, stop)
        return self.angle

    def closing_after(self, name: str, at: int) -> int:
        """Where the first tag that closes ``name`` (in small letters) from ``at`` on its line begins, or -1."""
        stop = self.end(at)
        if self.closing is None:
            self.closing = {}
            for m in _CLOSING_TAG.finditer(self.text, self.start, stop):
                self.closing.setdefault(m.group(1).lower(), []).append(m.start())
        places = self.closing.get(name, [])
        i = bisect.bisect_left(places, at)
        return places[i] if i < len(places) else -1


def _tag_value(text: str, start: int, end: int, masks: Callable[[str], bool], lines: _Lines) -> Cell | None:
    """The value of the tag of XML whose name is ``text[start:end]`` (``_NamedKeys``), if a rule masks the values of
    its name (after its namespace's prefix): up to the tag that closes it on its line, the blanks around it left, or
    without one, the word written right after it (``<pin>580274``, a line cut short). A tag that holds nothing
    (``<pin/>``, ``<pin></pin>``), its value on lines of its own, or a word after a blank (``unlock <pin> [--force]``,
    a placeholder) reads nothing."""
    name = text[start:end]
    key = name.rpartition(":")[2]
    if not key or not masks(key):
        return None
    opens = lines.angle_after(end)
    if opens < 0 or text[opens - 1] == "/":
        return None  # never closed on its line, or a tag that holds nothing
    value = opens + 1
    closes = lines.closing_after(name.lower(), value)
    if closes >= 0:
        begins, ends = _blanks(text, value), closes
        while ends > begins and text[ends - 1] in " \t":
            ends -= 1
        return Cell(begins, ends, key, alone=True) if ends > begins else None
    bare = _BARE_VALUE.match(text, value)
    return Cell(value, bare.end(), key, alone=True) if bare is not None else None


def _blanks(text: str, at: int) -> int:
    """Where the blanks (spaces, tabs, no-break spaces) from ``at`` end."""
    while text.startswith(_BLANKS, at):
        at += 1
    return at


def _before_escape(text: str, start: int, stop: int) -> int:
    """Where the first escape between ``start`` and ``stop`` that ends a value once read begins (the last backslash of a
    run of odd length, before one of ``_JSON_ESCAPES``: ``\\n``, ``\\t``, ``\\"``), or ``stop``. Backslashes written as
    two are the value's, and so is an escape the value goes on after once read (``\\/``)."""
    at = text.find("\\", start, stop)
    while at >= 0:
        run = at
        while run < stop and text[run] == "\\":
            run += 1
        if (run - at) % 2 and (escaped := text[run : run + 1]) and escaped in _JSON_ESCAPES:
            return run - 1
        at = text.find("\\", run, stop)
    return stop


def _escape_letter(text: str, at: int) -> str:
    """The character a run of backslashes from ``at`` escapes, if the run is of odd length, or ``""``."""
    run = at
    while text.startswith("\\", run):
        run += 1
    return text[run : run + 1] if (run - at) % 2 else ""


def _heads_line(text: str, start: int) -> int:
    """Whether a key that begins at ``start`` heads its line, only its indentation, a list's ``- `` (or markdown's
    bullet) or a read tool's number of the line before it (``_LINE_HEAD``): ``_HEADS_LINE`` at a line's start;
    ``_HEADS_STRING`` at the start of a line written inside a JSON string, the text read as written: after the quote
    that opens a string (after a key's colon, a list's bracket or a comma: ``{"stdout": "pin: 580274"}``), or after
    a line break written as an escape (``\\n``, ``\\r``, or its letter blanked out: ``escapes.blanked``)."""
    head = start
    while head and text[head - 1] in _HEAD_CHARS:
        head -= 1
    if _LINE_HEAD.fullmatch(text, head, start) is None:
        return _NOT_HEADING
    if head == 0 or text[head - 1] == "\n":
        return _HEADS_LINE
    last = text[head - 1]
    if last == "\\" and _escapes(text, head) % 2:
        return _HEADS_STRING  # an escape whose letter is blanked out
    if last in "nr" and _escapes(text, head - 1) % 2:
        return _HEADS_STRING
    if last == '"':
        at = head - 1 - _escapes(text, head - 1)
        while at and text[at - 1] in " \t":
            at -= 1
        if at and text[at - 1] in ":[,":
            return _HEADS_STRING
    return _NOT_HEADING


@dataclass(frozen=True, slots=True)
class _Named:
    """The keys your field rules name (``keys``), and whether the rule a key falls under masks its values
    (``masks``)."""

    keys: _NamedKeys
    masks: Callable[[str], bool]

    def cells(self, text: str, regions: Sequence[str]) -> list[Cell]:
        return self.keys.cells(text, self.masks, regions)


def cells(text: str, regions: Sequence[str] = DEFAULT_PHONE_REGIONS, named: _Named | None = None) -> list[Cell]:
    """Every value of a structure found in ``text``, with the name of its field. ``regions``: those of the phone numbers
    a ``key=value`` value takes in whole (``phone_regions``). ``named``: the keys your field rules name, whose values
    are read in each form one is written in after a key (``_NamedKeys``), in a text of any length: above
    ``_MAX_TEXT`` they are all that is looked for."""
    if not text:
        return []
    if len(text) > _MAX_TEXT:
        return named.cells(text, regions) if named is not None else []
    lines = _lines(text)
    out: list[Cell] = []
    used: set[int] = set()
    if "-+-" in text:
        found, rows = _pipe_tables(lines, _PSQL_RULE, outer=False)
        out += found
        used |= rows
    if "|" in text and "---" in text:
        found, rows = _pipe_tables(
            [(b, line) if i not in used else (b, "") for i, (b, line) in enumerate(lines)], _MD_RULE, outer=True
        )
        out += found
        used |= rows
    if "│" in text or "┃" in text or "║" in text:
        found, rows = _box_tables(text, lines, used)
        out += found
        used |= rows
    if "," in text or "\t" in text or ";" in text:
        out += _delimited(lines, used)
    if "<t" in text.lower():
        out += _html(text)
    if 'cell "' in text:
        out += _snapshot(lines)
    # On every line, a table's rows too: a cell can hold key=value pairs or JSON (psql's jsonb, a string console.table
    # prints), whose secret names say what they hold where the cell's column says nothing (the masking merges both).
    out += _key_values(lines, regions)
    if named is not None:
        # Each value once: a run's pair and a "key": value fragment a rule names are read above too.
        seen = {(cell.start, cell.end, cell.field) for cell in out}
        out += [cell for cell in named.cells(text, regions) if (cell.start, cell.end, cell.field) not in seen]
    return out


def whole_lines(text: str) -> list[Cell]:
    """Each line of ``text`` with something on it, whole, without the blanks around it: what is masked as data of a
    text longer than ``_MAX_TEXT``, whose structures are not read."""
    found: list[Cell] = []
    for base, line in _lines(text):
        start, end = len(line) - len(line.lstrip()), len(line.rstrip())
        if end > start:
            found.append(Cell(base + start, base + end, "line"))
    return found


# --- the detector --------------------------------------------------------------------------------


def _utf8(text: str) -> bytes:
    """``text`` as RE2 reads it here: in UTF-8, a half of a character (a lone surrogate) passed through as it is,
    where a strict encoding would fail on it (Python's re read such a text)."""
    return text.encode("utf-8", "surrogatepass")


def _secretish(text: str) -> bool:
    """Whether ``text`` holds a word of a name that says secret (``_SECRETISH``), none of which holds a half of a
    character."""
    return _SECRETISH.search(_utf8(text)) is not None


def last_part(field: str) -> str:
    """A field's last part, by which a rule names it too (``FieldDetector._rule``): after its last dot, without
    ``[]``."""
    return field.rsplit(".", 1)[-1].replace("[]", "")


_last = last_part


def _an_email_rule(rule: FieldRule) -> bool:
    """Whether ``rule`` masks its values typed EMAIL, whose address brings its domain along (``Masker._repeats``)."""
    return rule.mask and (rule.type or "FIELD").upper() == "EMAIL"


def may_share_a_field(a: str, b: str) -> bool:
    """Whether a field may be named by both rules ``a`` and ``b``: a rule names a field by its whole name or by its last
    part (``last_part``), without case (``FieldDetector._rule``). Never false where they may share one. One with a
    star may (``*.y`` meets any name of a last part ``y``); two without one share a field where they are the same name,
    or one is the other's last part (`items[].email` and `email`): each names a field by one of the field's whole name
    and its last part, and the field may be the one of them that is a whole name."""
    a, b = a.lower(), b.lower()
    if "*" in a or "*" in b:
        return True
    return a == b or b == last_part(a) or a == last_part(b)


def sharing_a_field(names: Iterable[str]) -> Callable[[str], bool]:
    """Whether a rule may share a field with one of the rules ``names`` (``may_share_a_field`` with each), in time
    independent of how many they are: the names and their last parts are read once."""
    whole = {name.lower() for name in names}
    lasts = {last_part(name) for name in whole}
    star = any("*" in name for name in whole)

    def shares(rule: str) -> bool:
        name = rule.lower()
        return bool(whole) and (star or "*" in name or name in whole or last_part(name) in whole or name in lasts)

    return shares


def shown_rule(rule: str, field: str, shown: str) -> str:
    """The rule a value of ``field`` was found by, naming the field as it is sent (``shown``: its keys masked where they
    are values) where it names it, as ``FieldDetector`` names it: what an exchange shows and keeps of a value left
    holds no key in clear that left masked. The field is found by its own name all the same."""
    if shown == field:
        return rule
    if rule == f"strict:{field}":
        return f"strict:{shown}" if len(shown) <= _NAMED else "strict"
    last, sent = _last(field), _last(shown)
    if last != sent and rule == f"field-secret:{last}":
        return f"field-secret:{sent}" if len(sent) <= _NAMED else f"field-secret:{_key_kind(last) or 'secret'}"
    return rule


def _literal_secret(value: str, kind: str, status: bool = False) -> bool:
    """Whether ``value``, under a field whose name says it holds a secret of ``kind``, is one. Not a placeholder, a
    status word, nor, under a name that says what a check found (``status``: ``auth_status``, ``token_error``), a
    value of the shape of a status."""
    value = value.strip()
    if _NOTHING.match(value) or _PLACEHOLDER.match(value) or _STATUS.match(value):
        return False
    if status and _status_shaped(value):
        return False
    return len(value) >= (3 if kind == "password" else 6)


def _pattern(name: str) -> Any:
    """A field rule's name as a pattern: `*` matches any characters, everything else is itself (a JSON
    path's `[]` too, which fnmatch read as a set of characters), and case does not matter.

    RE2 reads it, in time in proportion to the field however many stars it has: Python's re tried each way of sharing
    the field out among them first, and a rule of a dozen stars (a repository's latet.yaml may set one) held the
    interpreter for good on a long field. It reads the UTF-8 of the name and of a field (``_utf8``), each byte as itself
    (Latin-1): a character's bytes begin where no other character's are inside, so the stars between the name's
    characters take whole characters of the field, a half of one (a lone surrogate) too, as Python's re read them."""
    return re2.compile(_name_pattern(name), quiet_options(encoding=re2.Options.Encoding.LATIN1, dot_nl=True))


def _name_pattern(name: str) -> bytes:
    return b"".join(b".*" if c == "*" else re2.escape(_utf8(c)) for c in name.lower())


class _FirstRule:
    """Field rules of one layer, in order (``FieldDetector._rule``), and the first whose name matches a field's name or
    its last part: found by matching one pattern of half of them, then of a half of that half, matches in proportion
    to the logarithm of their number where each rule was matched in turn. A key of each of two hundred thousand lines,
    a text above 2,000,000 characters holds (``_NamedKeys``), was matched against each of a repository's two hundred
    rules: minutes. A half whose names are too many for one pattern is looked into by its own halves."""

    def __init__(self, rules: Sequence[tuple[Any, FieldRule]]) -> None:
        self.rule = rules[0] if len(rules) == 1 else None
        half = len(rules) // 2
        self.halves = (_FirstRule(rules[:half]), _FirstRule(rules[half:])) if self.rule is None else None
        self.any = _any_of([rule.name for _, rule in rules]) if self.rule is None else None

    def first(self, name: bytes, last: bytes) -> FieldRule | None:
        if self.rule is not None:
            regex, rule = self.rule
            return rule if regex.fullmatch(name) is not None or regex.fullmatch(last) is not None else None
        if self.halves is None or (
            self.any is not None and self.any.fullmatch(name) is None and self.any.fullmatch(last) is None
        ):
            return None
        found = self.halves[0].first(name, last)
        return found if found is not None else self.halves[1].first(name, last)


def _any_of(names: Sequence[str]) -> Any:
    """A pattern that matches what any of the rules ``names`` matches (``_pattern``), or None where they are too many
    for one."""
    pattern = b"|".join(b"(?:" + _name_pattern(name) + b")" for name in names)
    try:
        return re2.compile(pattern, quiet_options(encoding=re2.Options.Encoding.LATIN1, dot_nl=True))
    except re2.error:
        return None


def strict_covers(
    tool: str | None,
    tools: Sequence[str] = (),
    path: str | None = None,
    files: Sequence[str] = (),
    hosts: Sequence[str] = (),
) -> bool:
    """Strict data mode covers the output of ``tool``, which came from ``path`` (the file a read tool read, the address
    a web tool fetched) when known: a file a read tool returns when a rule of ``files`` (`data_files`) names it, and a
    tool's search or listing never; a web tool's result when its address's host matches one of ``hosts``
    (`data_hosts`); else, with ``tools`` (`data_tools`, ``*`` for any characters), only the tools it names, and without
    it any but the web tools. An edit of a file a rule of ``files`` names is covered as a read of it is, whatever
    ``tools`` names. The dashboard asks it of a recorded output too, so that what it says strict data mode would mask
    is what it masks."""
    return _covered(tool, tools, named_source(tool, path, files, hosts))


def _covered(tool: str | None, tools: Sequence[str], named: bool) -> bool:
    """``strict_covers``, knowing whether the output of ``tool`` came from a file or an address a rule names."""
    name = (tool or "").lower()
    if name in FILE_TOOLS:
        return named
    if named:  # a web tool's page from a host a rule names, an edit of a file a rule names
        return True
    if tools:
        return bool(name) and any(fnmatch.fnmatchcase(name, pattern.lower()) for pattern in tools)
    return name not in WEB_TOOLS


def named_source(tool: str | None, source: str | None, files: Sequence[str], hosts: Sequence[str]) -> bool:
    """The output of ``tool`` came from a file or a web address a rule names: a file a read tool returned, or an edit
    tool changed, whose path a rule of ``files`` (`data_files`) names, or a web tool's result from a host one of
    ``hosts`` (`data_hosts`) names. Such an output is data with strict data mode on or off: naming it is asking for
    it."""
    name = (tool or "").lower()
    if not source:
        return False
    if name in READ_TOOLS or name in EDIT_TOOLS:
        return file_named(source, files)
    return name in WEB_TOOLS and bool(hosts) and host_named(source, hosts)


def file_named(path: str, patterns: Sequence[str]) -> bool:
    """A rule of ``patterns`` (`data_files`) names the file at ``path``: a rule without a slash names a file by its name
    (``*.json``, ``.env*``), one with a slash by the end of its path (``exports/**``, ``**/*.csv``), ``*`` for any
    characters, in any case. A markdown file only by a rule that names markdown (``*.md``): an agent's instructions
    and documents are markdown, and a rule for every file (``*``) does not make them data.

    A rule with a slash names the path when it names the path whole, or what follows one of its slashes: what ``*/``
    and the rule name, ``*`` taking whatever comes before that slash. Two matches for each rule, each in time in
    proportion to the path (fnmatch's patterns take each run between two stars once): the end of the path after each
    of its slashes, joined again for each rule, cost the square of a path of thousands of folders."""
    parts = [part for part in path.replace("\\", "/").lower().split("/") if part]
    if not parts:
        return False
    whole = "/".join(parts)
    markdown = parts[-1].endswith(_MARKDOWN)
    for pattern in patterns:
        rule = pattern.replace("\\", "/").lower().strip().strip("/")
        if not rule or (markdown and not rule.endswith(_MARKDOWN)):
            continue
        if "/" not in rule:
            if fnmatch.fnmatchcase(parts[-1], rule):
                return True
        elif fnmatch.fnmatchcase(whole, rule) or fnmatch.fnmatchcase(whole, f"*/{rule}"):
            return True
    return False


def host_named(address: str, patterns: Sequence[str]) -> bool:
    """A rule of ``patterns`` (`data_hosts`, ``*`` for any characters, in any case) names the host of the web address
    ``address`` (its port aside). A host with a final dot (``example.com.``, written from the root of the names) is the
    same host without it, in an address as in a rule; and a rule for every subdomain (``*.salesforce.com``) names the
    domain itself too (``salesforce.com``): protection first."""
    try:
        host = urllib.parse.urlsplit(address).hostname
    except ValueError:
        return False
    host = (host or "").rstrip(".")
    if not host:
        return False
    for pattern in patterns:
        rule = pattern.strip().lower().rstrip(".")
        below = rule.lstrip("*")  # ``.salesforce.com`` for ``*.salesforce.com``
        if fnmatch.fnmatchcase(host, rule) or (below.startswith(".") and fnmatch.fnmatchcase(host, below[1:])):
            return True
    return False


def masks_as_strict(strict: bool, files: Sequence[str], hosts: Sequence[str], rules: Iterable[FieldRule]) -> bool:
    """Whether rules mask values by the field they sit in, as strict data mode does (class ``STRUCT``: the values whose
    marks as given back the last step of masking looks for, ``LastStep.step_open``; design section 4, P3): the mode on,
    a file or a web address a rule names (data whether the mode is on or off), or a field rule whose values are masked,
    neither kept in clear (`mask: false`) nor a secret's (never given back)."""
    return strict or bool(files) or bool(hosts) or any(rule.mask and not rule.secret for rule in rules)


def _takes(mark: tuple[int, bool], layer: int, its_mark: tuple[int, bool], its_layer: int) -> bool:
    """Whether a layer's first rule for a field as strict as ``mark`` applies over another layer's as strict as
    ``its_mark`` (``FieldDetector._rule``): it is stricter, or as strict and of a layer before the other's."""
    return mark > its_mark or (mark == its_mark and layer < its_layer)


class _Sources:
    """A layer's rules whose addresses bring their domain along (``FieldDetector.taking``): those without a star by
    their name, each with how strict it is and whether it is typed EMAIL, and how strict they are by their last part;
    and how strict those with a star are, and all of them (a few values each: ``_rank``, as many rules as there are)."""

    def __init__(self) -> None:
        self.named: dict[str, set[tuple[tuple[int, bool], bool]]] = {}
        self.lasts: dict[str, set[tuple[int, bool]]] = {}  # by their last part, where it is not the name
        self.stars: set[tuple[int, bool]] = set()
        self.every: set[tuple[int, bool]] = set()

    def add(self, name: str, mark: tuple[int, bool], email: bool) -> None:
        self.every.add(mark)
        if "*" in name:
            self.stars.add(mark)
            return
        self.named.setdefault(name, set()).add((mark, email))
        if (last := last_part(name)) != name:
            self.lasts.setdefault(last, set()).add(mark)

    def met(self, name: str) -> list[tuple[tuple[int, bool], bool]]:
        """Those without a star that share a field with a rule named ``name`` (without one): the same name, or one is
        the other's last part (``may_share_a_field``); each with how strict it is and whether a value the rule named
        ``name`` finds reads as one typed EMAIL: where it is typed EMAIL and names every field that rule does (the same
        name, or its name is that rule's last part: `contact` for `user.contact`). One whose last part is ``name``
        (`user.contact` for `contact`) names fewer: `ticket.contact` holds none of its addresses."""
        last = last_part(name)
        met = [*self.named.get(name, ()), *((mark, False) for mark in self.lasts.get(name, ()))]
        return [*met, *self.named.get(last, ())] if last != name else met


class FieldDetector:
    """Values by the field they sit in: secret names, your field rules and strict data mode."""

    id = "fields"
    mandatory = True

    def __init__(
        self,
        rules: Sequence[FieldRule] = (),
        strict: bool = False,
        tools: Sequence[str] = (),
        files: Sequence[str] = (),
        hosts: Sequence[str] = (),
        policies: Mapping[str, Policy] | None = None,
        phone_regions: Sequence[str] = DEFAULT_PHONE_REGIONS,
        company: Sequence[FieldRule] = (),
    ) -> None:
        """``policies``: each type's policy where the rules apply, which says how strict a rule is (``_rank``).
        ``phone_regions``: those of the phone numbers an unquoted ``key=value`` value takes in whole. ``company``: your
        company's field rules that mask, in order (Latet Enterprise: ``Config.company_fields``), which never apply here
        but say which fields it types EMAIL (``_weighed``)."""
        self.phone_regions = tuple(phone_regions)
        self.rules = [(_pattern(r.name), r) for r in rules]
        self.layered = any(r._layer for r in rules)
        # Each layer's rules, in order: the first that matches a field in each (``_rule``).
        layers = sorted({r._layer for r in rules})
        self.firsts = [(layer, _FirstRule([(p, r) for p, r in self.rules if r._layer == layer])) for layer in layers]
        self.company = _FirstRule([(_pattern(r.name), r) for r in company]) if company else None
        masking = [r.name for r in rules if r.mask]
        self.keys = _NamedKeys(masking) if masking else None
        self.policies = dict(policies or {})
        self.strict = strict
        self.tools = [t.lower() for t in tools]
        self.files = list(files)
        self.hosts = list(hosts)

    def _rule(self, field: str) -> FieldRule | None:
        """The rule a field's values follow: the first that matches it, of yours; and in a project whose rules come from
        layers that may only add protection (a repository file: ``FieldRule._layer``), the stricter of the first that
        matches in each layer, yours when as strict (Ruling 098-R2), so that no layer loosens another's rule for the
        field, whatever their order."""
        return self._weighed(field, email=False)[0]

    def _weighed(self, field: str, email: bool = True) -> tuple[FieldRule | None, bool]:
        """The rule a field's values follow (``_rule``), and with ``email`` whether, that rule masking by another type
        than EMAIL, a rule types the field EMAIL that is the first for it of a layer or of your company's
        (``company``): one that may name other fields too (a star, a broader name: `cont*`, `contact` for
        `user.contact`) took this one from a rule typed EMAIL, and the addresses it finds here bring their domains along
        as a value typed EMAIL's do (``Span.email_field``). Each layer's first rule found once for both (``_read``)."""
        if not self.rules:
            return None, False
        name, last = _utf8(field.lower()), _utf8(_last(field).lower())
        if not self.layered:
            rule = self.firsts[0][1].first(name, last)
            firsts = [] if rule is None else [rule]
        else:
            firsts = [rule for _, layer in self.firsts if (rule := layer.first(name, last)) is not None]
            # By layer, yours first: max keeps the first of the strictest.
            rule = max(firsts, key=self._rank, default=None)
        if not email or rule is None or not rule.mask or _an_email_rule(rule):
            return rule, False
        if any(_an_email_rule(first) for first in firsts):
            return rule, True
        return rule, self.company is not None and (theirs := self.company.first(name, last)) is not None and (
            _an_email_rule(theirs)
        )

    def taking(self, addressed: Iterable[str] = ()) -> tuple[frozenset[str], frozenset[str]]:
        """The ids of the rules (``field:<name>``) that may take a field from a rule of another layer whose address
        brings its domain along (``_rule``): of another type, ranked above it, or as high and of a layer before its.
        A field typed EMAIL brings its address's domain along, masked wherever else it appears (``Masker._repeats``),
        and so does a rule of yours that may name a field your company types EMAIL (``addressed``, their names:
        ``Config.addressed_fields``); a field of another type does not: a repository file's stricter rule of the field
        took it from yours, or yours from the file's, and the domain went out in clear, where no layer loosens
        another's rule. An address such a rule finds brings its domain along too, the rule keeping its type, its policy
        and its fake: first those that name no field but those a rule typed EMAIL names (the same name, or its name is
        their last part: `contact` for `user.contact`), whose values read as a value typed EMAIL does
        (``Masker.typed``); then those that may take one only from a rule of ``addressed``, through a star (`*email*`,
        `c*`), or by a name that is the last part of the rule typed EMAIL's (`contact` for `user.contact`), whose values
        read as an address of ``addressed`` does (``Masker.addressed``): they may name fields that are never addresses
        (`notes` beside `*email*`, `ticket.contact`), whose `origin@main` is no address. Never left out where the two
        may share a field: where they share none, an address the rule finds brings its domain along all the same
        (more masking only). Each rule is looked up among the other layers' by its name and its last part, and weighed
        against those with a star by how strict they are: a repository file's rules are not weighed against each
        other, nor each of yours against each of its. Asked once, of a masker's detector (``build_masker``)."""
        if not self.layered:
            return frozenset(), frozenset()
        names = {name.lower() for name in addressed}
        layers: dict[int, _Sources] = {}
        for _, rule in self.rules:
            email = _an_email_rule(rule)
            if email or (rule.mask and rule.name.lower() in names):
                layers.setdefault(rule._layer, _Sources()).add(rule.name.lower(), self._rank(rule), email)
        if not layers:
            return frozenset(), frozenset()
        typed: set[str] = set()
        others: set[str] = set()
        for _, rule in self.rules:
            ref = f"field:{rule.name}"
            if not rule.mask or _an_email_rule(rule) or ref in typed:
                continue
            mark, layer, name = self._rank(rule), rule._layer, rule.name.lower()
            for its_layer, its in layers.items():
                if its_layer == layer:
                    continue
                if "*" in name:  # through a star only
                    if any(_takes(mark, layer, its_mark, its_layer) for its_mark in its.every):
                        others.add(ref)
                    continue
                if any(_takes(mark, layer, its_mark, its_layer) for its_mark in its.stars):
                    others.add(ref)
                for its_mark, email in its.met(name):
                    if _takes(mark, layer, its_mark, its_layer):
                        (typed if email else others).add(ref)
        return frozenset(typed), frozenset(others - typed)

    def _rank(self, rule: FieldRule) -> tuple[int, bool]:
        """How strict a rule is: its values in clear (`mask: false`, or of a type let through), masked, or redacted,
        as its type's policy says; then a secret's (one in clear stops the request) over another's."""
        if not rule.mask:
            return 0, rule.secret
        policy = self.policies.get((rule.type or "FIELD").upper(), Policy.MASK)
        return {Policy.ALLOW: 0, Policy.MASK: 1, Policy.REDACT: 2}[Policy(policy)], rule.secret

    def strict_for(self, ctx: DetectContext) -> bool:
        """This text is masked as data: in strict data mode, a tool's output, not a file it read nor a web page unless
        a rule names them (`data_files`, `data_hosts`; a web tool also when `data_tools` names it); with the mode off,
        a file or a web page a rule names all the same."""
        return self._covers(ctx)[0]

    def _covers(self, ctx: DetectContext) -> tuple[bool, bool]:
        """Whether this text is masked as data (``strict_for``), and whether as the file a rule of `data_files` names
        (a read of it, an edit's lines of it). Asked of its tool and its source once in a document whose values are
        masked one by one (``document.once``): each value asked it again, and a rule of up to two hundred, from a
        repository's file, was read again for each."""
        if ctx.kind != SlotKind.TOOL_RESULT:
            return False, False
        return document.once((self, "covers", ctx.tool, ctx.source), lambda: self._read_covers(ctx.tool, ctx.source))

    def _read_covers(self, tool: str | None, source: str | None) -> tuple[bool, bool]:
        named = named_source(tool, source, self.files, self.hosts)
        strict = _covered(tool, self.tools, named) if self.strict else named
        name = (tool or "").lower()
        return strict, named and (name in READ_TOOLS or name in EDIT_TOOLS)

    def masks_as_strict(self) -> bool:
        """Whether its rules mask values as strict data mode does (the module's ``masks_as_strict``)."""
        return masks_as_strict(self.strict, self.files, self.hosts, (rule for _, rule in self.rules))

    def clear_fields(self, text: str, field: str | None) -> list[tuple[int, int]]:
        """Where ``text`` holds a value a rule of yours keeps in clear (`mask: false`): the whole text where its field
        (``field``, a JSON value's) is one, else the cells of its structures whose field is (``cells``). What the last
        step of masking never reads (``LastStep.given_back``). None where no rule keeps a field in clear."""
        if not any(not rule.mask for _, rule in self.rules):
            return []
        if field is not None:
            rule = self._rule(field)
            if rule is not None:
                return [] if rule.mask else [(0, len(text))]
        out = []
        for cell in cells(text, self.phone_regions):
            rule = self._rule(cell.field)
            if rule is not None and not rule.mask:
                out.append((cell.start, cell.end))
        return out

    def numbers_for(self, ctx: DetectContext) -> bool:
        """The numbers of a JSON document can be masked here: strict data mode, or field rules."""
        return bool(self.rules) or self.strict_for(ctx)

    def apart(self, text: str) -> bool:
        """Whether ``text`` is read with the lines around it, so that joined to other texts (``Masker.joined``) its
        values could be read otherwise: an HTML table's rows and cells, whose header and whose row's end may stand in
        other lines (a row left open takes the next text's header into it), and an accessibility snapshot's cells, which
        the column headers of the lines before them name. Each such text is read alone; then no text joined holds them,
        and no table of either kind is looked for (``cells``)."""
        return "<t" in text.lower() or 'cell "' in text

    def detect(self, text: str, ctx: DetectContext) -> Iterator[Span]:
        strict, as_file = self._covers(ctx)
        known: dict[str, _Field] = {}  # what each field's name says, read once for every value of the field here
        if ctx.field is not None:
            yield from self._leaf(text, ctx.field, strict, known)
            return
        if as_file and ctx.source:
            yield from self._file(text, ctx.source, known, (ctx.tool or "").lower() in EDIT_TOOLS)
            return
        if not strict and not self.rules and not _secretish(text):
            return  # no structure here can hold a secret name: nothing to look for
        if ctx.joined and not strict and not self.rules:
            # Texts of their own joined by a blank line, which no table runs through (and none of HTML, nor a
            # snapshot's: ``apart``): each line's pairs, read where the line names a secret, as each text alone is read.
            found = _key_values([(at, line) for at, line in _lines(text) if _secretish(line)], self.phone_regions)
        else:
            found = cells(text, self.phone_regions, self._names(known))
        if strict and len(text) > _MAX_TEXT:
            found = found + whole_lines(text)
        for cell in found:
            yield from self._value(text, cell.start, cell.end, cell.field, strict, known, cell.markup)

    def _names(self, known: dict[str, _Field]) -> _Named | None:
        """The keys your field rules name (``_NamedKeys``), each asked whether the rule it falls under masks its values,
        as the rule matches any field (``*``, any case, a path by its last part, the stricter of the layers' rules:
        ``_rule``): a rule that keeps its field in clear (``mask: false``) gives its key nothing to mask, and does not
        name it. None without such a rule. Each key is read once in a text (``known``), as its values are
        (``_about``)."""
        if self.keys is None:
            return None

        def masks(key: str) -> bool:
            rule = self._about(key, known).rule
            return rule is not None and rule.mask

        return _Named(self.keys, masks)

    def _file(self, text: str, path: str, known: dict[str, _Field], edited: bool = False) -> Iterator[Span]:
        """A file a rule of `data_files` names, as a read tool returned it, or an edit tool its lines (``edited``, after
        the line that says which file it changed): its values found by its format, without the numbers of its lines,
        each where it is in ``text``."""
        from latet.engine.detectors.files import file_cells, numbered_view  # it reads tables with this module's own

        view = numbered_view(text, header=edited)
        found = [
            span
            for cell in file_cells(view.text, path, view.first)
            for span in self._value(view.text, cell.start, cell.end, cell.field, True, known)
        ]
        # Secret names and your field rules, as in a text no rule names: a markdown file's prose, a form a reader passes
        # over (the masking merges what both find).
        if self.rules or _secretish(view.text):
            found += [
                span
                for cell in cells(view.text, self.phone_regions, self._names(known))
                for span in self._value(view.text, cell.start, cell.end, cell.field, False, known, cell.markup)
            ]
        for span in found:
            # Each line of a value apart: a cell across lines must not take the line numbers between them.
            start = span.start
            while start < span.end:
                stop = view.text.find("\n", start, span.end)
                stop = span.end if stop < 0 else stop
                if stop > start:
                    yield replace(span, start=view.original(start), end=view.original(stop - 1) + 1)
                start = stop + 1

    def _about(self, field: str, known: dict[str, _Field]) -> _Field:
        """What ``field``'s name says, read once in a text: a table's thousand rows carried a long column name each,
        and reading it again for each held the detector for seconds (for a day at its two million characters). And
        once in a document whose values are masked one by one with their paths (``document.once``)."""
        about = known.get(field)
        if about is None:
            about = known[field] = document.once((self, field), lambda: self._read(field))
        return about

    def _read(self, field: str) -> _Field:
        last = _last(field)
        kind = _key_kind(last)
        # A value's rule names its field, as long as a rule could name it (the dashboard proposes a column by it): a
        # longer one, which no rule can name, is named by its kind, and costs each value no more than a field's name.
        secret = f"field-secret:{last}" if len(last) <= _NAMED else f"field-secret:{kind or 'secret'}"
        strict = f"strict:{field}" if len(field) <= _NAMED else "strict"
        rule, email = self._weighed(field)
        return _Field(rule, kind, secret, strict, _status_name(last), email)

    def _leaf(self, text: str, field: str, strict: bool, known: dict[str, _Field]) -> Iterator[Span]:
        """A decoded JSON value and the path of its key.

        The value is masked whole when a field rule or a secret name says so, or in strict mode when
        it is one line. A longer text (a command's output, a note) is read for structures instead; past
        ``_MAX_TEXT``, strict mode masks each of its lines whole.

        A line whose only structures are pairs alone that a field rule names (``Cell.alone``) is masked whole in strict
        mode all the same, each pair's value by its rule inside it: read for its rule, a pair alone is no reason to
        leave the rest of the line in clear, which strict data mode masked before such a pair was read.
        """
        about = self._about(field, known)
        if about.rule is not None or about.kind is not None:
            yield from self._value(text, 0, len(text), field, strict, known)
            return
        found = cells(text, self.phone_regions, self._names(known)) if strict or self.rules or _secretish(text) else []
        for cell in found:
            yield from self._value(text, cell.start, cell.end, cell.field, strict, known, cell.markup)
        if strict and "\n" not in text.strip() and all(cell.alone for cell in found):
            yield from self._value(text, 0, len(text), field, strict, known)
        elif strict and len(text) > _MAX_TEXT:
            for line in whole_lines(text):
                yield from self._value(text, line.start, line.end, field, strict, known)

    def _value(
        self, text: str, start: int, end: int, field: str, strict: bool, known: dict[str, _Field], markup: bool = False
    ) -> Iterator[Span]:
        start, end = _strip_space(text, start, end)
        if end <= start:
            return
        value = text[start:end]
        about = self._about(field, known)
        rule = about.rule
        if rule is not None and rule.mask:
            if rule.secret and _REDACTED.match(value):
                # Latet's own marker, in place of a value too long for a vault to keep (``[REDACTED:FIELD]``): taken for
                # a secret of yours left in clear, it stopped the request that carries it and every later one of its
                # conversation. Nothing else is skipped: whatever else a value of yours looks like, it is yours.
                return
            if (rule.secret or len(value) >= _SHORTEST) and not _NOTHING.match(value):
                eclass = EntityClass.SECRET if rule.secret else EntityClass.STRUCT
                etype = (rule.type or "FIELD").upper()
                yield Span(start, end, etype, eclass, f"field:{rule.name}", email_field=about.email)
            return
        kind = about.kind
        if kind is not None and _literal_secret(value, kind, about.status):  # a field in clear still keeps its secrets
            parts = connection_secrets(value, start, about.secret) if kind == "connection" else None
            if parts is None:
                etype = "PASSWORD" if kind == "password" else "ASSIGNED_SECRET"
                yield Span(start, end, etype, EntityClass.SECRET, about.secret)
                return
            yield from parts  # a connection string: its credentials, and strict mode masks the rest below
        if (
            strict
            and rule is None
            and len(value) >= _SHORTEST
            and not _NOTHING.match(value)
            and not _INTERPOLATION.match(value)
            and not (markup and field.lower() in _MARKUP_FIELDS and "url(" not in value.lower())
        ):
            yield Span(start, end, "DATA", EntityClass.STRUCT, about.strict)


@dataclass(frozen=True, slots=True)
class _Field:
    """What a field's name says: the rule of yours it falls under, the kind of secret its name says it holds, and the
    names of the rules that find its values."""

    rule: FieldRule | None
    kind: str | None
    secret: str  # a secret found by the field's name
    strict: str  # a value strict data mode masks
    status: bool = (
        False  # its last word says what a check found about a secret (`auth_status`): see ``_literal_secret``
    )
    # Its rule is of another type, and a rule that did not apply types it EMAIL (``FieldDetector._weighed``).
    email: bool = False


def _strip_space(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end
