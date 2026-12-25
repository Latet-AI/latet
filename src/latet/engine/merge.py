"""Turn overlapping detections into disjoint spans, so no value is ever replaced partially."""

from __future__ import annotations

import bisect
from collections.abc import Iterable

from latet.engine.escapes import breaks, decoded
from latet.engine.types import EntityClass, Span


def _specific(span: Span) -> bool:
    """Whether a rule made for one kind of value found it: a provider's token (``gitleaks:github-pat``) or one of
    Latet's own (``latet-credentials:``). The general ones, which find any value, are gitleaks' generic key rule, the
    pair of a secret's name (``assignment:``) and a repeat of what was found."""
    return span.rule.startswith(("gitleaks:", "latet-credentials:")) and span.rule != "gitleaks:generic-api-key"


def _rank(span: Span) -> tuple[int, int, float, bool, bool]:
    # Alike otherwise, a rule made for the value names the result over the general ones (a token of GitHub after a
    # name is a GITHUB_PAT, as written alone, not a GENERIC_API_KEY), and a value found as it is written over one found
    # where escapes read as what they stand for: a value of a structure stays as written in it.
    return (int(span.eclass), span.length, span.score, _specific(span), span.value is None)


def merge_spans(spans: Iterable[Span], text: str | None = None) -> list[Span]:
    """Group spans whose ranges overlap and emit one span per group, covering all of it.

    Within a group the strongest finding (entity class, then length, then score) names the result;
    the result always covers the union of the group, so every detected character stays masked.

    With ``text``, a value of a structure (STRUCT) holding findings of their own, like a note with a
    phone number in it, is cut around them first: the phone number keeps its type, and the rest of
    the note is masked as the note. And a group that holds a value written in escapes (``Span.value``) reads
    as its escapes read, where its ends are not inside one.
    """
    if text is not None:
        spans = _carve(list(spans), text)
    return _merged(spans, text)


def _merged(spans: Iterable[Span], text: str | None) -> list[Span]:
    ordered = sorted(spans, key=lambda s: (s.start, -s.end))
    merged: list[Span] = []
    group: list[Span] = []
    group_end = -1
    for span in ordered:
        if group and span.start < group_end:
            group.append(span)
            group_end = max(group_end, span.end)
            continue
        if group:
            merged.append(_collapse(group, text))
        group = [span]
        group_end = span.end
    if group:
        merged.append(_collapse(group, text))
    return merged


def _carve(spans: list[Span], text: str) -> list[Span]:
    structs = [s for s in spans if s.eclass == EntityClass.STRUCT]
    if not structs:
        return spans
    # A line break or a tab that JSON text writes as an escape stays as written: a value's pieces go
    # around it as around a space, so the model still reads valid JSON and each piece is restored.
    gaps = breaks(text)
    if len(structs) == len(spans) and not gaps:
        return spans
    gap_ends = [end for _, end in gaps]
    others = _merged((s for s in spans if s.eclass != EntityClass.STRUCT), text)
    ends = [o.end for o in others]  # disjoint and in order: their ends are in order too
    out = list(others)
    for s in structs:
        cursor = s.start
        i = bisect.bisect_right(ends, s.start)
        while i < len(others) and others[i].start < s.end:
            out += _piece(s, cursor, others[i].start, text, gaps, gap_ends)
            cursor = max(cursor, others[i].end)
            i += 1
        out += _piece(s, cursor, s.end, text, gaps, gap_ends)
    return out


def _joined(holes: Iterable[Span]) -> list[tuple[int, int]]:
    """Where ``holes`` are, those that overlap joined: disjoint and in order, so their ends are in order too."""
    out: list[tuple[int, int]] = []
    for start, end in sorted((hole.start, hole.end) for hole in holes):
        if out and start < out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out


def meeting(spans: Iterable[Span], holes: Iterable[Span]) -> list[Span]:
    """The spans of ``spans`` that overlap one of ``holes``, in time linear in both (but for sorting)."""
    cuts = _joined(holes)
    ends = [end for _, end in cuts]
    out = []
    for span in spans:
        i = bisect.bisect_right(ends, span.start)
        if i < len(cuts) and cuts[i][0] < span.end:
            out.append(span)
    return out


def carve_around(spans: list[Span], holes: list[Span], text: str) -> list[Span]:
    """``spans`` cut around ``holes``: the pieces of each outside them, as a value of a structure is cut around what is
    found in it (``_piece``: without the whitespace at their ends, around a line break JSON text writes as an
    escape). Each span weighed against the holes it may meet alone: a long text holds thousands of each."""
    gaps = breaks(text)
    gap_ends = [end for _, end in gaps]
    cuts = _joined(holes)
    ends = [end for _, end in cuts]
    out: list[Span] = []
    for span in spans:
        cursor = span.start
        i = bisect.bisect_right(ends, span.start)
        while i < len(cuts) and cuts[i][0] < span.end:
            out += _piece(span, cursor, max(cursor, cuts[i][0]), text, gaps, gap_ends)
            cursor = max(cursor, cuts[i][1])
            i += 1
        out += _piece(span, cursor, max(cursor, span.end), text, gaps, gap_ends)
    return out


def _piece(
    struct: Span, start: int, end: int, text: str, gaps: list[tuple[int, int]], gap_ends: list[int]
) -> list[Span]:
    """``text[start:end]`` of a value of a structure, without the whitespace at its ends, in pieces around
    ``gaps`` (in order, with their ends in ``gap_ends``)."""
    stretches: list[tuple[int, int]] = []
    i = bisect.bisect_right(gap_ends, start)
    while i < len(gaps) and gaps[i][0] < end:
        stretches.append((start, max(start, gaps[i][0])))
        start = max(start, gaps[i][1])
        i += 1
    stretches.append((start, end))
    out = []
    for a, b in stretches:
        while a < b and text[a].isspace():
            a += 1
        while b > a and text[b - 1].isspace():
            b -= 1
        if b > a and any(c.isalnum() for c in text[a:b]):
            out.append(
                Span(a, b, struct.etype, struct.eclass, struct.rule, struct.score, email_field=struct.email_field)
            )
    return out


def _collapse(group: list[Span], text: str | None) -> Span:
    if len(group) == 1:
        return group[0]
    start = min(s.start for s in group)
    end = max(s.end for s in group)
    best = max(group, key=_rank)
    if best.start == start and best.end == end:
        return best
    value = None
    if text is not None and any(s.value is not None for s in group) and (reading := decoded(text)) is not None:
        # Values written in escapes among them: the whole reads as its escapes read (its ends are where escapes begin
        # and end, or as written).
        value = reading.read(start, end)
        value = None if value == text[start:end] else value
    return Span(start, end, best.etype, best.eclass, best.rule, best.score, value, best.email_field)
