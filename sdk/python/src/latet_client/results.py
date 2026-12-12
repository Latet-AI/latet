"""What a call answers, one result for each text sent. ``scan`` says where the values are, ``mask`` the text with fakes
in their place (and where they are in it), ``unmask`` the text with the real values back (and where a fake may still
be in it); ``forget`` how many values it took out of the vault, and how many the vault did not hold. Positions are
Unicode code points, which is what a Python string indexes by."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

__all__ = ["Finding", "ForgetResult", "MaskResult", "ScanResult", "UnmaskResult", "Unrestored"]


@dataclass(frozen=True, slots=True)
class Finding:
    """A value found in a text, or a fake put in its place: its ``type`` (``EMAIL``, ``IBAN``...), its
    ``entity_class`` (``pii``, ``secret``... the JSON's ``class``) and where it is, ``text[start:end]``."""

    type: str
    entity_class: str
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class ScanResult:
    """Where the server's rules find values in a text: nothing is kept, no fake is made. ``counts`` is how many of each
    type."""

    findings: list[Finding]
    counts: dict[str, int]


@dataclass(frozen=True, slots=True)
class MaskResult:
    """A text masked: ``text`` has the fakes of the API key's vault in place of its values, ``replacements`` says where
    (in ``text``), ``counts`` how many of each type. When the local reviewer or the server's guard stopped the text,
    ``text`` is ``None`` and ``blocked`` says why. ``degraded`` names what ran weaker on the call (a detector that did
    not read a text, a review that did not end), the same on every result of one call; empty when nothing did."""

    text: str | None
    replacements: list[Finding] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    blocked: str | None = None
    degraded: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Unrestored:
    """A place of an unmasked text where a fake of the API key's vault may still be, ``text[start:end]`` of the text
    answered: the ``type`` and ``entity_class`` (the JSON's ``class``, as in :class:`Finding`) of the value it may stand
    for, both empty where none is known, and one ``reason``: ``ambiguous`` (a fake written in another layout, which
    may be another value's or no fake at all, or a form two values claim), ``name-part`` (a word of a person's fake),
    ``digits`` (the last digits of a fake ``shown`` holds), ``number`` (a number ``shown`` holds as a value of strict
    data mode, rounded or cut: `9,975` for `9974.76`), ``accents`` (a word of a fake ``shown`` holds, with other
    accents or none), ``translated`` (a city ``shown`` holds, by its name in another language) or ``not-checked`` (the
    text, or its ``shown``, could not be read whole: the place spans the whole text). Never the text there."""

    type: str
    entity_class: str
    start: int
    end: int
    reason: str


@dataclass(frozen=True, slots=True)
class UnmaskResult:
    """A text with every fake of the API key's vault in it replaced by its value; ``restored`` is how many values.
    ``unrestored`` is where a fake may still be in ``text``: empty when the whole text was checked and none was found,
    ``None`` when the server did not check (a server before Latet 0.18.0). ``shown_mismatch`` is true when the text
    holds a fake that its ``shown`` did not: the text was then checked as without ``shown``. ``restored_parts`` is how
    many times a part of a person's fake came back alone (a first name, a surname, an initial with its surname), each
    place counted: `Dear Ada` and `thanks, Ada` are two, for one value in ``restored``; so it is not a count of values.
    ``None`` where the server does not say (it did not check, or is before Latet 0.18.0)."""

    text: str
    restored: int
    unrestored: list[Unrestored] | None = None
    shown_mismatch: bool = False
    restored_parts: int | None = None


@dataclass(frozen=True, slots=True)
class ForgetResult:
    """Values taken out of the API key's vault: ``forgotten`` is how many it held (gone, with their fakes), ``unknown``
    how many it did not hold, each value counted once."""

    forgotten: int
    unknown: int


class Malformed(ValueError):
    """An answer that is not the applications API's (a proxy's page, another service). The client never shows it: it
    raises a ``LatetError`` in words of its own."""


def _object(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise Malformed
    return value


def _text(value: Any) -> str:
    if not isinstance(value, str):
        raise Malformed
    return value


def _number(value: Any) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise Malformed
    return value


def _counts(value: Any) -> dict[str, int]:
    return {_text(name): _number(count) for name, count in _object(value).items()}


def _objects(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise Malformed
    return [_object(item) for item in value]


def _where(found: dict[str, Any]) -> tuple[str, str, int, int]:
    """A place's fields as a value's place has them (``Finding``'s, which ``Unrestored`` begins with)."""
    return _text(found.get("type")), _text(found.get("class")), _number(found.get("start")), _number(found.get("end"))


def _places(value: Any) -> list[Finding]:
    return [Finding(*_where(found)) for found in _objects(value)]


def _items(body: Any, count: int) -> list[dict[str, Any]]:
    items = _object(body).get("results")
    if not isinstance(items, list) or len(items) != count:
        raise Malformed
    return [_object(item) for item in items]


def scan_results(body: Any, count: int) -> list[ScanResult]:
    """The ``count`` results of a ``scan`` answer; ``Malformed`` when it is not one."""
    return [ScanResult(_places(item.get("findings")), _counts(item.get("counts"))) for item in _items(body, count)]


def mask_results(body: Any, count: int) -> list[MaskResult]:
    """The ``count`` results of a ``mask`` answer, each with the call's ``degraded``; ``Malformed`` if it is not one."""
    items = _items(body, count)
    degraded = _object(body).get("degraded", [])
    if not isinstance(degraded, list):
        raise Malformed
    weaker = tuple(_text(name) for name in degraded)
    results = []
    for item in items:
        if "blocked" in item:
            results.append(MaskResult(None, blocked=_text(item["blocked"]), degraded=weaker))
        else:
            text, places, counts = (
                _text(item.get("text")),
                _places(item.get("replacements")),
                _counts(item.get("counts")),
            )
            results.append(MaskResult(text, places, counts, degraded=weaker))
    return results


def _unrestored(value: Any) -> list[Unrestored]:
    return [Unrestored(*_where(found), _text(found.get("reason"))) for found in _objects(value)]


def unmask_results(body: Any, count: int) -> list[UnmaskResult]:
    """The ``count`` results of an ``unmask`` answer; ``Malformed`` when it is not one. An answer without
    ``unrestored`` or ``restored_parts`` (an unmask not checked, a server before Latet 0.18.0) gives ``None`` for it;
    ``shown_mismatch`` is there only when true."""
    results = []
    for item in _items(body, count):
        unrestored = _unrestored(item["unrestored"]) if "unrestored" in item else None
        parts = _number(item["restored_parts"]) if "restored_parts" in item else None
        mismatch = item.get("shown_mismatch", False)
        if not isinstance(mismatch, bool):
            raise Malformed
        text, restored = _text(item.get("text")), _number(item.get("restored"))
        results.append(UnmaskResult(text, restored, unrestored, mismatch, parts))
    return results


def forget_results(body: Any, count: int) -> list[ForgetResult]:
    """The one result of a ``forget`` answer, whatever how many values it carried (``count``); ``Malformed`` when it
    is not one."""
    found = _object(body)
    forgotten, unknown = _number(found.get("forgotten")), _number(found.get("unknown"))
    if forgotten < 0 or unknown < 0:
        raise Malformed
    return [ForgetResult(forgotten, unknown)]
