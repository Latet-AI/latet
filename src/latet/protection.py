"""Which changes to the settings lower protection.

A change that adds protection applies at once, whoever makes it. One that lowers it waits for you:
asked at your own terminal, approved in the dashboard otherwise (an agent's command, a hand-edited
config.yaml). Each reason names what is lowered, never a value: they reach the agent that asked.
"""

from __future__ import annotations

import bisect
import functools
import json
import secrets
import unicodedata
from collections.abc import Callable, Collection, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

from latet.config import (
    POLICY_STRICTNESS,
    PROFILE_STRICTNESS,
    REVIEW_MODES,
    Config,
    FieldRule,
    IdentityConfig,
    LiveReview,
    LlmReview,
    Policy,
    Profile,
    ProjectSettings,
    TermConfig,
    UnknownMembers,
)
from latet.vision.policy import IMAGES_RANK, image_policy

_PROFILES = PROFILE_STRICTNESS
_POLICIES = POLICY_STRICTNESS
_POLICY_NAMES = frozenset(policy.value for policy in Policy)


def _item(item: Any) -> Hashable:
    """An item of a list as two lists are compared: itself, or for a mapping (a field rule as dumped) its pairs in
    order, or its canonical JSON when they hold a list, so that a list is compared with another by hashing, in time
    linear in their length (a shared list of tens of thousands of terms is weighed at every re-application of every
    space)."""
    try:
        hash(item)
    except TypeError:
        pass
    else:
        return item
    if isinstance(item, dict):
        pairs = tuple(sorted(item.items()))
        try:
            hash(pairs)
        except TypeError:
            pass
        else:
            return pairs
    return json.dumps(item, sort_keys=True, default=str)


def _added(old: Iterable[Any], new: Iterable[Any]) -> int:
    old, new = list(old), list(new)
    try:
        before = set(old)
        return sum(1 for x in new if x not in before)
    except TypeError:  # a mapping among them (field rules, as dumped): each by its canonical JSON
        keyed = {_item(x) for x in old}
        return sum(1 for x in new if _item(x) not in keyed)


def _removed(old: Iterable[Any], new: Iterable[Any]) -> int:
    return _added(new, old)


def _hosts(identity: IdentityConfig) -> list[str]:
    """Every host name an identity masks, wherever it is written (``hostname``, ``hostnames``), each once: one moved
    from a field to the other is no detail dropped."""
    return list(dict.fromkeys(h for h in (identity.hostname, *identity.hostnames) if h))


def _user_names(identity: IdentityConfig) -> list[str]:
    """Every user name an identity masks, wherever it is written (the older ``username``, ``usernames``), each once:
    one moved from a field to the other is no detail dropped, and one dropped from either is."""
    return list(dict.fromkeys(n for n in (identity.username, *identity.usernames) if n))


def _values(n: int) -> str:
    return f"{n} value{'s' if n != 1 else ''}"


def _composed(value: str) -> str:
    """A term's value as the terms detector matches it in its own case: composed and decomposed alike (``_forms``). An
    ASCII value is its own composed form, read as it is."""
    return value if value.isascii() else unicodedata.normalize("NFC", value)


def _terms_lowered(old: list[TermConfig], new: list[TermConfig]) -> tuple[int, int]:
    """How many of ``old``'s terms ``new`` no longer matches at all, and how many values of them it still matches in
    fewer forms: a way one of them was matched (in any case or its own, inside words or as whole words alone) that no
    entry of ``new`` matching its value matches, ``case_sensitive`` or ``whole_word`` turned on. An entry of ``new``
    matches a value when it holds it, or holds it in another case and matches any case: in lower case as RE2 folds case,
    one character for another (a sharp s is not ``ss`` there). A value is matched as every entry of it says, together,
    and is weighed so, in time linear in the lists (a shared list of tens of thousands of terms is weighed at every
    re-application of every space). An old entry whose very entry ``new`` holds (its value composed, both flags) is
    matched in every form it was, with no lowering of its value: a folder's list the same as before (each folder is
    weighed so at the projects' cap) costs one look-up an entry, and the entries in any case are gathered only for an
    old entry that has no such twin."""
    ways: dict[str, set[tuple[bool, bool]]] = {}
    keys = [_composed(term.value) for term in new]
    for key, term in zip(keys, new, strict=True):
        ways.setdefault(key, set()).add((term.case_sensitive, term.whole_word))
    # The entries that match any case, by their value in lower case: whole words or not (gathered at the first need).
    folded: dict[str, set[bool]] | None = None
    removed = 0
    narrowed: set[str] = set()
    for term in old:
        key = _composed(term.value)
        now = ways.get(key, set())
        if (term.case_sensitive, term.whole_word) in now:
            continue  # its very entry: matched as before in every form
        if folded is None:
            folded = {}
            for twin, entry in zip(keys, new, strict=True):
                if not entry.case_sensitive:
                    folded.setdefault(twin.lower(), set()).add(entry.whole_word)
        any_case = folded.get(key.lower(), set())
        if not now and not any_case:
            removed += 1
        elif not any(
            (not case or term.case_sensitive) and (not whole or term.whole_word) for case, whole in now
        ) and not any(not whole or term.whole_word for whole in any_case):
            narrowed.add(term.value)
    return removed, len(narrowed)


def found_type(item: TermConfig | FieldRule) -> str:
    """The type the engine finds the values of a term or a field rule as, which their policy is looked up by: a term's
    type upper-cased (``TermsDetector``), a field rule's too, ``FIELD`` when it has none (``FieldDetector``)."""
    if isinstance(item, TermConfig):
        return item.type.upper()
    return (item.type or "FIELD").upper()


def _term_key(term: TermConfig) -> tuple[str, str]:
    """A term by its value and the type it is found as: two entries of one key are one term, matched as both say."""
    return term.value, found_type(term)


def _terms_in_clear(old: list[TermConfig], new: list[TermConfig], through: Collection[str]) -> int:
    """How many terms of ``new``, by value and type, leave what they find in clear (their type in ``through``, let
    through) where ``old`` did not: a term added or given such a type, or matching more forms than every entry of
    ``old`` with its value and its type (its case no longer its own, inside longer words too). A term's span outranks
    the detectors' (an IBAN found as personal data), which it leaves in clear with itself. One ``old`` holds already as
    it is lowers nothing of its own: in clear there, or masked by a policy that ``new`` sets to allow, which is said as
    that policy. In time linear in the lists."""
    if not through:
        return 0
    ways: dict[tuple[str, str], set[tuple[bool, bool]]] = {}
    for term in old:
        ways.setdefault(_term_key(term), set()).add((term.case_sensitive, term.whole_word))
    found: set[tuple[str, str]] = set()
    for term in new:
        key = _term_key(term)
        if key[1] not in through or key in found:
            continue
        if not any(
            (not case or term.case_sensitive) and (not whole or term.whole_word) for case, whole in ways.get(key, ())
        ):
            found.add(key)
    return len(found)


def _effective_pii(config: Config) -> set[str]:
    from latet.engine.detectors.pii import effective_pii

    if config.profile == Profile.SECRETS:
        return set()
    return set(effective_pii(config.pii, config.id_regions, every_region=config.profile == Profile.MAX))


def private_ips(config: Config) -> bool:
    """Whether ``config`` masks private IP addresses: as it says, else as its profile does (max)."""
    return config.include_private_ips if config.include_private_ips is not None else config.profile == Profile.MAX


def _first_fields(rules: list[FieldRule]) -> dict[str, FieldRule]:
    """Each field name's first rule, the one in use for it (the first rule that matches a field wins; names are matched
    without case)."""
    out: dict[str, FieldRule] = {}
    for rule in rules:
        out.setdefault(rule.name.lower(), rule)
    return out


def _masks_as_much(
    rule: FieldRule, now: FieldRule | None, before: Mapping[str, Policy], after: Mapping[str, Policy]
) -> bool:
    """Whether ``now``, the rule in use for ``rule``'s field after a change, masks it as much as ``rule`` did before:
    masked, a secret if it was one, of its type or of one whose policy in force (``before``, ``after``: as ``_policies``
    lays them) is as strict. Its type's own policy loosened is said as that policy. One typed EMAIL is kept only by one
    typed EMAIL, whatever their policies: the address brings its domain along, masked wherever else it appears
    (``Masker._repeats``), which no other type does."""
    if now is None or not now.mask or (rule.secret and not now.secret):
        return False
    if found_type(now) == found_type(rule):
        return True
    if found_type(rule) == "EMAIL":
        return False
    return _POLICIES[after.get(found_type(now), Policy.MASK)] >= _POLICIES[before.get(found_type(rule), Policy.MASK)]


def _by_policies(rule: FieldRule, now: FieldRule) -> bool:
    """Whether ``_masks_as_much`` weighs ``now`` against ``rule`` by their types' policies alone, so that all such
    pairs of two types lower alike: where the policies are not the top's (a folder's own), the pair may lower there
    and not at the top. Any other lowers wherever it lowers at the top, or nowhere."""
    return (
        now.mask
        and (now.secret or not rule.secret)
        and found_type(now) != found_type(rule)
        and found_type(rule) != "EMAIL"
    )


# The bounds of one weighing of a change of field rules (``_field_changes``), past any of which the change is said as
# a rule changed, which only asks for an approval. Each counts its own kind of step:
# - the pairs formed (``FIELD_PAIRS_WEIGHED``), each weighed: a rule that masks with each rule placed before it now,
#   after it before or new, that may match one field with it. A list of 300 rules with a star turned around would form
#   44,850; one of 2,000 formed two million and took about two seconds.
# - the rules scanned for those pairs (``FIELD_SCANS_WEIGHED``), about 150 to 300 ns each: a rule that masks against
#   each rule placed before it now, after it before or new, whether they pair or not. 41 rules added above 2,000, or
#   500 put back in order from a random one, scan 82,000 and 60,935 and are weighed; 448 or more masking rules turned
#   around are said, after 18 to 29 ms.
# - the places shifted to keep the rules met in the order of the list before (``FIELD_SHIFTS_WEIGHED``,
#   ``list.insert``), about a nanosecond each: every rule placed before rules it was after shifts them, a rule kept in
#   clear too, which is shifted and never scanned. Up to 6,325 rules kept in clear turned around are weighed, in about
#   15 ms; 60,000 took 1.2 s, and are said after about 25 ms.
# - in a project of layers, the steps taken to pair a layer's secret and EMAIL rules with the rules of the others
#   that may now take a field from them (``_crossed``, counted apart against ``FIELD_SCANS_WEIGHED``): one for each
#   rule or end of a name looked at, rule found by the ends of a name and rule a name may take a field from, and
#   ``_SHARES_UNITS`` for each match of two names, times the weight of the one with a star (one more for each four of
#   its parts, and for each four characters between two of its stars), about 40 to 200 ns a step. 199 rules with a
#   star turned around above a file of 50 secret rules with a star and 50 EMAIL rules take 79,202 steps, in about
#   12 ms (above a file of 128 or more such rules they are said; 201 or more are said at the top). Before them each of
#   the file's rules is read once, in time linear in the file, which holds at most about 3,330 rules
#   (``project_file.MAX_YAML_EVENTS``): the worst, 3,330 EMAIL rules `m0*` to `m3329*`, which share a field with every
#   name of yours, are said after about 40 ms a repository (0.8 s for 20), 12 ms of them to read the names and lay the
#   rules; 1,000 EMAIL rules of 200 characters with 100 stars each, after about 10 ms (0.74 s when a match of two
#   names counted one step); 100 rules `*<part>*`, each part of about 100 characters made for ``str.find``'s worst
#   case, against 240 names of yours of 200 characters, after about 6 ms (130 ms, weighed in full, when the
#   characters between two stars weighed nothing; 0.19.2's final review).
# One weighing stays within these bounds, but a change may be weighed many times: the top's rules once, and again once
# for each folder whose own entry changes and each kind of folder entry whose top settings change (``_projects``), each
# repository whose entry or top settings change (``_repositories``) or whose file holds a secret or an EMAIL rule
# where the top's field rules change and the top does not say it (``_crossed``), each layer of a project that shares
# a name with another (``_fields_lowered``: with your rules and a repository file's, three) and, under an Enterprise
# floor, each changed folder's scope (``floor.fresh_reasons``). 900 masking rules turned around above 50 folders whose
# own entries change are said after about 1.9 s (0.65 s in 0.19.1).
FIELD_PAIRS_WEIGHED = 20_000
FIELD_SCANS_WEIGHED = 100_000
FIELD_SHIFTS_WEIGHED = 20_000_000
# Why a change of field rules waits for approval, at the top or in a project: a rule that masked taken out, put out of
# use or masking less, or past the bounds above.
CHANGED_FIELDS = "field rules: changed or removed"


def _field_changes(old: list[FieldRule], new: list[FieldRule]) -> list[tuple[FieldRule, FieldRule | None]] | None:
    """Each rule a change of field rules from ``old`` to ``new`` may put in use, for a field, in place of a rule of
    ``old`` that masks and was in use for it; None where they are more than ``FIELD_PAIRS_WEIGHED``, or the rules
    scanned to find them more than ``FIELD_SCANS_WEIGHED``, or the places shifted to keep the rules met in order more
    than ``FIELD_SHIFTS_WEIGHED``, a change to say.

    The engine applies the first rule whose name matches a field's whole name or its last part (``FieldDetector._rule``:
    after the last dot, without `[]`; `*` for any characters, without case). So the first rule of each name in ``old``
    is paired with the first of its name in ``new`` (None where there is none), which matches every field it does, and
    with each rule ``new`` places before that one, new or moved ahead of it, that may match one field with it: any,
    where either name has a star; else one whose name is its last part, or whose last part is its name, the only ways
    two names without a star match one field. A rule ``new`` places before it that ``old`` placed before it too, or one
    of a name ``old`` placed before it, is in use for none of its fields, where one of that name came first. So a
    change masks every field as much as before where each pair does (``_masks_as_much``), whatever the rules' names;
    one that adds rules after the others, or moves rules that cannot match one field, pairs no others. In time linear
    in the lists, but for the rules each rule passed: scanned where it masks, and shifted."""
    if old == new:
        return []
    from latet.engine.detectors.fields import _last as last_part

    places: dict[str, int] = {}
    for at, rule in enumerate(old):
        places.setdefault(rule.name.lower(), at)
    out: list[tuple[FieldRule, FieldRule | None]] = []
    passed: list[int] = []  # the places in ``old`` of the first rules of ``new`` met so far, in order (new ones: last)
    ahead: list[tuple[FieldRule, str]] = []  # those rules, each with its name in lower case
    names: set[str] = set()
    weighed = scanned = shifted = 0  # the pairs formed, the rules scanned for them, the places ``insert`` shifted
    for rule in new:
        name = rule.name.lower()
        if name in names:  # one of its name comes before it, which matches every field it does
            continue
        names.add(name)
        at = places.get(name)
        if at is not None and (was := old[at]).mask:
            out.append((was, rule))
            if passed and passed[-1] > at:  # some placed before it now, after it in ``old`` or new
                i = bisect.bisect_right(passed, at)
                scanned += len(passed) - i
                if scanned > FIELD_SCANS_WEIGHED:
                    return None
                star, last = "*" in name, last_part(name)
                found = [
                    (was, other)
                    for other, its_name in ahead[i:]
                    if star or "*" in its_name or its_name == last or last_part(its_name) == name
                ]
                weighed += len(found)
                if weighed > FIELD_PAIRS_WEIGHED:
                    return None
                out += found
        where = len(old) if at is None else at
        if passed and where < passed[-1]:
            i = bisect.bisect_right(passed, where)
            shifted += len(passed) - i  # the places after it
            if shifted > FIELD_SHIFTS_WEIGHED:
                return None
            passed.insert(i, where)
            ahead.insert(i, (rule, name))
        else:  # in the order of ``old``
            passed.append(where)
            ahead.append((rule, name))
    out += [(rule, None) for name, rule in _first_fields(old).items() if rule.mask and name not in names]
    return out


def _fields_lowered(
    old: list[FieldRule], new: list[FieldRule], before: Mapping[str, Policy], after: Mapping[str, Policy]
) -> bool:
    """Whether a change of field rules from ``old`` to ``new`` may put in use, for a field, a rule that masks it less
    than the one in use before (``_field_changes``, each pair weighed by ``_masks_as_much`` under the policies in force
    ``before`` and ``after``; past the pairs weighed, said).

    In a project whose rules come from layers (``FieldRule._layer``: yours, a repository file's, which may only add
    protection) the engine applies the stricter of the first rule that matches a field in each layer, yours when as
    strict (``FieldDetector._rule``), so each layer's rules are weighed apart too. Weighed as one list alone (as
    ``effective_config`` lays them: your settings' for the folder, the file's, your global ones), a rule hid every rule
    of its name after it, of the other layer too: your `iban` (IBAN) moved under `*` went from redacted to masked
    unsaid in a repository whose file redacts IBAN and holds `iban` (T4). A layer's first rule only raises another's,
    so where each layer's masks a field as much the field is too, but for a secret or an EMAIL rule put out of use by
    a rule of another layer as strict by its policy (the engine ranks a rule by its policy first, a secret only next,
    an EMAIL rule as any other: ``FieldDetector._rank``). A rule of the file that keeps a field as strict as yours
    did is not looked at: a change said that lowers nothing there, an approval more. A secret or an EMAIL rule of one
    layer put out of use by a rule of another, as strict by its policy, is weighed last (``_crossed``).

    Weighed apart only where rules of two layers hold one name (without case), on either side. Where none do, a rule
    is the first of its name in the one list as in its layer (the first rule of a name is told by the name alone: a
    star in one only pairs it with the names it may match), its layer's others keep their order around it, and a name
    its layer did not hold the one list did not hold either: so the one list pairs it with every rule its layer does,
    and only adds rules of other layers. Each rule its layer places before it now, after it before or new, the one
    list places so too: a layer's weighing forms no more pairs, scans no more rules and shifts no more places than the
    one list's, and goes past no bound the one list's does not. So a change is weighed once (``FIELD_PAIRS_WEIGHED``,
    ``FIELD_SCANS_WEIGHED``, ``FIELD_SHIFTS_WEIGHED``), and once more for each layer only where they share a name."""

    def lowers(pairs: list[tuple[FieldRule, FieldRule | None]] | None) -> bool:
        return pairs is None or any(not _masks_as_much(rule, now, before, after) for rule, now in pairs)

    if lowers(_field_changes(old, new)):
        return True
    rules = [(rule, _layer_of(rule)) for rule in (*old, *new)]
    if not rules or all(layer == rules[0][1] for _, layer in rules):
        return False
    held: dict[str, int] = {}  # each name's layer: its first rule's
    if not all(held.setdefault(rule.name.lower(), layer) == layer for rule, layer in rules) and any(
        lowers(_field_changes([r for r in old if _layer_of(r) == layer], [r for r in new if _layer_of(r) == layer]))
        for layer in sorted({layer for _, layer in rules})
    ):
        return True
    return _crossed(rules[: len(old)], rules[len(old) :], before, after)


def holds_its_kind(rule: FieldRule) -> bool:
    """Whether ``rule`` masks as a secret or as EMAIL, which only a rule of its kind keeps (``_masks_as_much``)."""
    return rule.mask and (rule.secret or found_type(rule) == "EMAIL")


# The characters of the parts between a name's stars that weigh one more unit of a match of it (``_Name.weight``).
_MIDDLE_CHARS = 4


class _Name(NamedTuple):
    """A field rule's name read once, to be matched against others (``_shares``): in lower case; its last part, as the
    engine reads a field's (``fields._last``); with a star, the parts around its stars (None without one), what follows
    its last star, the segment of that after its last dot (None without a dot) and whether a bracket is in it; and the
    units of ``FIELD_SCANS_WEIGHED`` one match of it costs: one, one more for each four of its parts, which a match may
    each look for in the other name, and one more for each four characters of the parts between two of its stars, or
    fewer (``_MIDDLE_CHARS``): ``str.find`` looks for those in a name of up to 200 characters, in time that grows with
    their length and the other's (a part of 100 characters, made for its worst case, took about 5.5 µs a match where one
    unit was counted)."""

    text: str
    last: str
    parts: tuple[str, ...] | None
    end: str
    end_segment: str | None
    end_brackets: bool
    weight: int


def _read_name(name: str, last_part: Callable[[str], str]) -> _Name:
    """``name`` read once (``_Name``), ``last_part`` the engine's (``fields._last``)."""
    text = name.lower()
    if "*" not in text:
        return _Name(text, last_part(text), None, "", None, False, 1)
    parts = tuple(text.split("*"))
    end = parts[-1]
    segment = end.rsplit(".", 1)[1] if "." in end else None
    middle = len(text) - len(parts[0]) - len(end) - (len(parts) - 1)  # what ``_globbed`` looks for with ``str.find``
    weight = 1 + len(parts) // 4 + (middle + _MIDDLE_CHARS - 1) // _MIDDLE_CHARS
    return _Name(text, last_part(text), parts, end, segment, "[" in end or "]" in end, weight)


def _globbed(pattern: _Name, text: str) -> bool:
    """Whether a field rule's name, read (``_Name``), matches ``text`` whole, in lower case, as the engine matches a
    field (``fields._pattern``): `*` for any characters, everything else itself. The parts between its stars are found
    in order, the first at the start and the last at the end, each as early as it can be."""
    parts = pattern.parts
    if parts is None:
        return pattern.text == text
    first, end = parts[0], parts[-1]
    if len(text) < len(first) + len(end) or not text.startswith(first) or not text.endswith(end):
        return False
    at, stop = len(first), len(text) - len(end)
    for part in parts[1:-1]:
        found = text.find(part, at, stop)
        if found < 0:
            return False
        at = found + len(part)
    return True


def _shares(a: _Name, b: _Name) -> bool:
    """Whether two field rules' names, read (``_Name``), may match one field, each matching a field by its whole name
    or by its last part (``FieldDetector._rule``). Neither with a star: one is the other, or its last part, as
    ``_field_changes`` pairs them. Both with one: always. One with a star: where it matches the field the other names,
    whole or by its last part; and where the other holds no dot, so that it is the last part of fields of any name
    (`x.notes`, `x.no[]tes`), where what follows its last star may end such a field: it ends the other, or holds a dot
    and the other after its last one (with a bracket on either side, always). In the units of ``_Name.weight``: one of
    each, but one."""
    if a.text == b.text:
        return True
    if (a.parts is None) == (b.parts is None):
        return a.parts is not None or a.text == b.last or a.last == b.text
    star, named = (a, b) if a.parts is not None else (b, a)
    if _globbed(star, named.text) or (named.last != named.text and _globbed(star, named.last)):
        return True
    if "." in named.text:  # it names one field, its own name: no last part holds a dot
        return False
    if star.end_brackets or "[" in named.text or "]" in named.text:
        return True
    return star.end_segment == named.text if star.end_segment is not None else named.text.endswith(star.end)


def _glob(pattern: str, text: str) -> bool:
    """``_globbed`` of a name not read yet: whether a field rule's name ``pattern`` matches ``text`` whole, both in
    lower case, as the engine matches a field."""
    from latet.engine.detectors.fields import _last

    return _globbed(_read_name(pattern, _last), text)


def _may_share(a: str, b: str) -> bool:
    """``_shares`` of two names not read yet: whether two field rules' names, in lower case, may match one field."""
    from latet.engine.detectors.fields import _last

    return _shares(_read_name(a, _last), _read_name(b, _last))


# The steps of ``FIELD_SCANS_WEIGHED`` one match of two names costs (``_shares``), times the weight of the one with a
# star: about 0.5 to 0.8 µs for names such as `*email*` against `customer_email`, up to about 1.6 µs against a name of
# 200 characters, and up to 5.5 µs for a part of 100 characters made for ``str.find``'s worst case; weighted so, at most
# about 200 ns a step.
_SHARES_UNITS = 4
# The steps of ``FIELD_SCANS_WEIGHED`` a rule that may lose a field costs (``_layer_crosses``' ``taken``): its rank
# weighed, and the rules passed looked at, even where none was passed.
_TAKEN_UNITS = 1


class _Held(NamedTuple):
    """A secret or an EMAIL rule a layer may hold in use for a field (``_crossed``)."""

    layer: int
    rule: FieldRule
    floor: tuple[int, bool]  # the least rank of the rule of its layer that masks the field as much
    name: _Name
    had: tuple[int, bool]  # its rank before
    kind: tuple[str, bool]  # its type and whether it is a secret, which alone ``_masks_as_much`` weighs it by


class _OverBudget(Exception):
    """Past ``FIELD_SCANS_WEIGHED`` steps in one weighing of ``_crossed`` (``_Budget``): a change to say."""


@dataclass(slots=True)
class _Budget:
    """The steps one weighing of ``_crossed`` took: one for each rule or end of a name looked at, and
    ``_SHARES_UNITS`` for each match of two names (``_shares``), times the weight of the one with a star
    (``_Name.weight``)."""

    scanned: int = 0

    def spend(self, steps: int) -> None:
        """``steps`` more taken: past ``FIELD_SCANS_WEIGHED``, ``_OverBudget``."""
        self.scanned += steps
        if self.scanned > FIELD_SCANS_WEIGHED:
            raise _OverBudget


def _rank(rule: FieldRule, policies: Mapping[str, Policy]) -> tuple[int, bool]:  # ``FieldDetector._rank``
    return (_POLICIES[policies.get(found_type(rule), Policy.MASK)] if rule.mask else 0), rule.secret


def _over(mark: tuple[int, bool], other: tuple[int, bool], layer: int, its_layer: int) -> bool:
    """Whether the engine applies a rule of ``layer`` ranked ``mark`` over one of ``its_layer`` ranked ``other``."""
    return mark >= other if layer < its_layer else mark > other


@dataclass(slots=True)
class _HeldIndex:
    """The secret and EMAIL rules of each layer that may be in use for a field before (``_Held``), by their names:
    with a star, as named, by their last part where it is not their name; those with a star also by what follows
    their last star, by the segment of that after its last dot, and with a bracket in it, what a name without a star
    may share a field with (``_shares``). With the policies in force ``before`` and ``after`` the change, under
    which they are weighed (``_crossed``)."""

    before: Mapping[str, Policy]
    after: Mapping[str, Policy]
    stars: list[_Held]
    named: dict[str, list[_Held]]
    lasts: dict[str, list[_Held]]
    by_end: dict[str, list[_Held]]
    by_segment: dict[str, list[_Held]]
    bracketed: list[_Held]
    kinds: dict[tuple[str, bool], FieldRule]  # one rule of each of their kinds
    every: list[_Held]
    stars_weight: int

    @classmethod
    def build(
        cls,
        places: dict[int, dict[str, tuple[int, FieldRule]]],
        ends: dict[int, int],
        before: Mapping[str, Policy],
        after: Mapping[str, Policy],
    ) -> _HeldIndex:
        """The index of the rules held in each layer: in ``places`` (its first rule of each name before, and its
        place), up to its first rule of stars alone (``ends``)."""
        from latet.engine.detectors.fields import _last as last_part

        def least(rule: FieldRule) -> tuple[int, bool]:
            etype = found_type(rule)
            return min(_POLICIES[before.get(etype, Policy.MASK)], _POLICIES[after.get(etype, Policy.MASK)]), rule.secret

        stars: list[_Held] = []
        named: dict[str, list[_Held]] = {}
        lasts: dict[str, list[_Held]] = {}
        by_end: dict[str, list[_Held]] = {}
        by_segment: dict[str, list[_Held]] = {}
        bracketed: list[_Held] = []
        kinds: dict[tuple[str, bool], FieldRule] = {}  # one rule of each of their kinds
        for layer, firsts in places.items():
            end = ends.get(layer, len(firsts))
            for name, (place, rule) in firsts.items():
                if place <= end and holds_its_kind(rule):
                    kind = found_type(rule), rule.secret
                    kinds.setdefault(kind, rule)
                    entry = _Held(layer, rule, least(rule), _read_name(name, last_part), _rank(rule, before), kind)
                    if entry.name.parts is not None:
                        stars.append(entry)
                        by_end.setdefault(entry.name.end, []).append(entry)
                        if entry.name.end_segment is not None:
                            by_segment.setdefault(entry.name.end_segment, []).append(entry)
                        if entry.name.end_brackets:
                            bracketed.append(entry)
                    else:
                        named.setdefault(name, []).append(entry)
                        if entry.name.last != name:
                            lasts.setdefault(entry.name.last, []).append(entry)
        every = [*stars, *(entry for entries in named.values() for entry in entries)]
        stars_weight = sum(entry.name.weight for entry in stars)
        return cls(before, after, stars, named, lasts, by_end, by_segment, bracketed, kinds, every, stars_weight)

    def stars_for(self, me: _Name) -> list[_Held]:
        """The rules with a star that a name without one may share a field with: those that may match it or its last
        part whole, which then end it; and, where it holds no dot, those whose end test it meets (``_shares``)."""
        stars, by_end, by_segment, bracketed = self.stars, self.by_end, self.by_segment, self.bracketed
        if "." not in me.text and ("[" in me.text or "]" in me.text):
            return stars
        found: dict[int, _Held] = {}
        for text in {me.text, me.last}:
            for cut in range(len(text) + 1):
                for entry in by_end.get(text[cut:], ()):
                    found[id(entry)] = entry
        if "." not in me.text:
            for entry in (*by_segment.get(me.text, ()), *bracketed):
                found[id(entry)] = entry
        return list(found.values())


@dataclass(slots=True)
class _NamesBefore:
    """A layer's names before, in order (``order``, each with its place and first rule in ``firsts``), read at the
    first need, under the policies ``before``: each read (``_Name``), the places of those with a star, those of the
    others by their last part, and the rank before of the rule at each."""

    order: list[str]
    firsts: dict[str, tuple[int, FieldRule]]
    before: Mapping[str, Policy]
    read_at: list[_Name] = field(default_factory=list)
    stars_at: list[int] = field(default_factory=list)
    ends_at: dict[str, list[int]] = field(default_factory=dict)
    ranks_at: list[tuple[int, bool]] = field(default_factory=list)

    def passed(
        self, me: _Name, name: str, star: bool, prefix: int, at: int, met: list[bool], budget: _Budget
    ) -> list[int]:
        """The places of the rules a rule named ``name`` (read ``me``, ``star`` where its name has one) passed: between
        the first of its layer not met so far (``prefix``) and its own place before (``at``), not met so far, that may
        share a field with it (with a star, those with one at once)."""
        order, firsts, before = self.order, self.firsts, self.before
        read_at, stars_at, ends_at, ranks_at = self.read_at, self.stars_at, self.ends_at, self.ranks_at
        if not ranks_at:
            from latet.engine.detectors.fields import _last as last_part

            budget.spend(len(order))
            for place, before_it in enumerate(order):
                read = _read_name(before_it, last_part)
                read_at.append(read)
                if read.parts is not None:
                    stars_at.append(place)
                else:
                    ends_at.setdefault(read.last, []).append(place)
                ranks_at.append(_rank(firsts[before_it][1], before))
        first_star, last_star = bisect.bisect_left(stars_at, prefix), bisect.bisect_left(stars_at, at)
        if star:  # any name may share a field with it; one with a star at once
            near: Sequence[int] = range(prefix, at)
            plain = len(near) - (last_star - first_star)
            budget.spend(len(near) + _SHARES_UNITS * plain * me.weight)
        else:  # one with a star, its last part, or one that ends with it
            ending, its_last = ends_at.get(name, ()), firsts.get(me.last)
            near_stars = stars_at[first_star:last_star]
            near = [
                *near_stars,
                *(place for place in ending if prefix <= place < at),
                *((its_last[0],) if its_last is not None and prefix <= its_last[0] < at else ()),
            ]
            budget.spend(
                len(ending)
                + _SHARES_UNITS * (sum(read_at[place].weight for place in near_stars) + len(near) - len(near_stars))
            )
        return [
            place
            for place in near
            if not met[place] and ((star and read_at[place].parts is not None) or _shares(read_at[place], me))
        ]


def _layer_crosses(
    layer: int,
    rules: list[FieldRule],
    firsts: dict[str, tuple[int, FieldRule]],
    index: _HeldIndex,
    raised: set[str],
    lowered: dict[tuple[str, bool, bool], set[tuple[str, bool]]],
    budget: _Budget,
) -> bool:
    """Whether a rule of ``layer``, its ``rules`` now in their order, may take a field from a secret or an EMAIL rule
    another layer held in use for it (``_crossed``): each rule that may be in use for a field where it was not (new,
    changed or of a type whose policy is ``raised``, or moved ahead of rules of its layer before it) is matched with
    the rules held (``index``) and, where it passed rules of its layer, with those (``_NamesBefore.passed``).
    ``firsts``: the layer's first rule of each name before, and its place. ``lowered``: the kinds of the rules held
    each kind of rule masks less than, as found in every layer."""
    from latet.engine.detectors.fields import _last as last_part

    before, after = index.before, index.after
    every, stars, named, lasts, stars_weight = index.every, index.stars, index.named, index.lasts, index.stars_weight
    order = list(firsts)  # the layer's names before, in order
    met = [False] * len(order)  # met so far, in the order of ``rules``
    prefix = 0  # how many of the names before, from the first, are all met so far
    names: set[str] = set()
    # The names with a star met so far: one that matches a name whole matches all its fields.
    ahead: list[_Name] = []
    ahead_weight = 0
    names_before = _NamesBefore(order, firsts, before)
    read_at, ranks_at = names_before.read_at, names_before.ranks_at  # filled at the first need
    for rule in rules:
        name = rule.name.lower()
        if name in names:  # one of its name comes before it, which matches every field it does
            continue
        names.add(name)
        held, at = None, -1  # the first rule of its name before, and its place
        if (was := firsts.get(name)) is not None:
            at, held = was
            met[at] = True
            while prefix < len(met) and met[prefix]:
                prefix += 1
        moved = prefix <= at  # a rule before it before is after it now, or gone
        fresh = (  # new or changed in its layer, or ranked higher
            held is None
            or (held is not rule and (held.type, held.mask, held.secret) != (rule.type, rule.mask, rule.secret))
            or (rule.mask and found_type(rule) in raised)
        )
        me = _read_name(name, last_part) if fresh or moved or "*" in name else None
        # The kinds of the secret and EMAIL rules it masks less than, the only ones it may lower a field from
        # (``_masks_as_much`` weighs it by its own kind alone).
        lowering: set[tuple[str, bool]] = set()
        if fresh or moved:
            own_kind = found_type(rule), rule.mask, rule.secret
            if (known := lowered.get(own_kind)) is None:
                budget.spend(len(index.kinds))
                known = {
                    kind for kind, sample in index.kinds.items() if not _masks_as_much(sample, rule, before, after)
                }
                lowered[own_kind] = known
            lowering = known
        if me is not None and lowering:
            star = me.parts is not None
            # Matched here, not in a call for each rule: one made 6,000 rules kept in clear turned around 6 % slower.
            if star:  # two with a star match at once
                pairs = every
                budget.spend(_SHARES_UNITS * (len(stars) + (len(every) - len(stars)) * me.weight))
            else:
                looked_up = len(me.text) + len(me.last)  # the ends of its name looked up in the index
                if _SHARES_UNITS * stars_weight <= looked_up:  # few: matched at once
                    with_star = stars
                else:
                    budget.spend(looked_up)
                    with_star = index.stars_for(me)
                    budget.spend(len(with_star))  # each found in the index, once
                pairs = [
                    *with_star,
                    *named.get(name, ()),
                    *(named.get(me.last, ()) if me.last != name else ()),
                    *lasts.get(name, ()),
                ]
                budget.spend(
                    _SHARES_UNITS * (sum(entry.name.weight for entry in with_star) + len(pairs) - len(with_star))
                )
            mark = _rank(rule, after)
            taken = [
                entry
                for entry in pairs
                if entry.kind in lowering
                and entry.layer != layer
                and (mark >= entry.floor if layer < entry.layer else mark > entry.floor)
                and _shares(entry.name, me)
            ]
            if taken and not star:
                budget.spend(_SHARES_UNITS * ahead_weight)
                if any(_globbed(ahead_of_it, name) for ahead_of_it in ahead):  # in use for no field
                    taken = []
            if taken and held is None:
                return True
            # Each rule it may take a field from is weighed below, the rules it passed apart.
            budget.spend(_TAKEN_UNITS * len(taken))
            own = _rank(held, before) if taken and held is not None else (0, False)
            passed: list[int] | None = None  # the places of the rules it passed that may share a field with it
            for entry in taken:
                # Where it took a field from the entry's rule, the rule of its layer in use there before did not
                # outrank it: its own rule before, or one it passed (before it before, after it now or gone).
                if not _over(own, entry.had, layer, entry.layer):
                    return True
                if not moved:
                    continue
                if passed is None:
                    passed = names_before.passed(me, name, star, prefix, at, met, budget)
                if not passed:  # none passed: its own rule before was in use there, weighed above
                    continue
                budget.spend(len(passed))
                unranked = [place for place in passed if not _over(ranks_at[place], entry.had, layer, entry.layer)]
                budget.spend(
                    _SHARES_UNITS
                    * (sum(read_at[place].weight for place in unranked) + len(unranked) * (entry.name.weight - 1))
                )
                if any(_shares(read_at[place], entry.name) for place in unranked):
                    return True
        if me is not None and me.parts is not None:
            if not name.strip("*"):  # it matches every field: no rule of its layer after it is in use
                break
            ahead.append(me)
            ahead_weight += me.weight
    return False


def _crossed(
    old: Sequence[tuple[FieldRule, int]],
    new: Sequence[tuple[FieldRule, int]],
    before: Mapping[str, Policy],
    after: Mapping[str, Policy],
) -> bool:
    """Whether a change of a project's field rules from ``old`` to ``new`` (each rule with its layer, every layer
    weighed apart already: ``_fields_lowered``) may put out of use, for a field, a secret or an EMAIL rule of one layer
    with a rule of another that the engine ranks as strict, and that masks it less (``_masks_as_much``): the file types
    `customer.*` EMAIL and you add `*notes` (CUSTOMER), which the engine applies to `customer.notes`, as strict by its
    policy and yours; a rule of yours that kept `*.email` in clear made a secret, which now outranks the file's `email`
    (EMAIL). True past ``FIELD_SCANS_WEIGHED`` steps: a change to say.

    Weighed apart, each layer's first rule that matches a field after a change masks it as much as the one before, or
    the change is said: a secret where it was one, typed EMAIL where it was, of a policy as strict or of its own type
    (whose policy loosened is said as that policy). The engine applies the strictest of the layers' first rules for a
    field, the nearest layer's of those as strict, yours first (``FieldDetector._rule``, ``_rank``: by policy, then a
    secret's). So a rule of another layer that took a field from a layer's rule ranks at least as high as the least
    that rule's own layer may now put there (its type's policy before or after, the lower, and a secret where it was
    one), higher where its layer comes after. Ranked so, it masks as much but where it is no secret in place of one,
    or of another type in place of one typed EMAIL: only a layer's secret and EMAIL rules are paired here, the first
    of their name before and not after a rule of stars alone (`*`, which matches every field: no other is in use for
    a field), each with the first rules of their names of the other layers now that may share a field with it
    (``_shares``) and may take one from it where their layer's rule in use there before did not outrank it: where
    one is new, or was itself, changed since or of a type whose policy is raised (ranked higher); or where it passed a
    rule of its layer that was before it, after it now or gone, of a name that may share a field with both, that did
    not. A rule of the same rank in use for the fields it was took none it did not take before; one after a rule of
    its layer that matches every field it does (`*`, or `*notes` before `notes`) is in use for none.

    In time linear in the lists, each name read once (``_Name``), but for the steps counted against
    ``FIELD_SCANS_WEIGHED``, for each rule that may be in use for a field where it was not: the kinds of the secret and
    EMAIL rules held, weighed against it, once for each kind of rule; the rules of other layers it is matched with
    (with a star, all; without one, those of its name or last part, and those with a star: all where they cost fewer
    steps than looking up the ends of its name, else those that end may meet, each found counted); those of its layer
    with a star before it; each rule it may take a field from (``_TAKEN_UNITS``); and the rules it passed that may
    share a field with it, once more for each rule it may take a field from. A match of two names counts
    ``_SHARES_UNITS`` steps, times the weight of the one with a star (``_Name.weight``): about 40 to 200 ns a step."""
    if not any(holds_its_kind(rule) for rule, _ in old):
        return False
    places: dict[int, dict[str, tuple[int, FieldRule]]] = {}  # each layer's first rule of each name before, its place
    ends: dict[int, int] = {}  # the place of each layer's first rule of stars alone, which matches every field
    for rule, layer in old:
        firsts = places.setdefault(layer, {})
        name = rule.name.lower()
        if name not in firsts:
            if layer not in ends and not name.strip("*"):
                ends[layer] = len(firsts)
            firsts[name] = (len(firsts), rule)
    index = _HeldIndex.build(places, ends, before, after)
    raised = {
        t for t in {*before, *after} if _POLICIES[after.get(t, Policy.MASK)] > _POLICIES[before.get(t, Policy.MASK)]
    }
    layers: dict[int, list[FieldRule]] = {}
    for rule, layer in new:
        layers.setdefault(layer, []).append(rule)

    lowered: dict[tuple[str, bool, bool], set[tuple[str, bool]]] = {}  # by the kind of the rule that may lower them
    budget = _Budget()
    try:
        for layer, rules in layers.items():
            if all(entry.layer == layer for entry in index.every):
                continue
            if _layer_crosses(layer, rules, places.get(layer, {}), index, raised, lowered, budget):
                return True
    except _OverBudget:
        return True
    return False


def _layer_of(rule: FieldRule) -> int:
    """``rule._layer`` (``projects._of_layer`` sets it), read from the model's own values of its private attributes
    (pydantic's ``__pydantic_private__``): read through the model, its ``__getattr__``, it took about a microsecond a
    rule, 26 ms more to weigh a change of 10,000 rules that lowers nothing."""
    private = rule.__pydantic_private__
    return private.get("_layer", 0) if private else 0


def _held(dumped: dict[str, Any], before: Collection[Hashable]) -> bool:
    """Whether a field rule, as dumped, is held in ``before`` (field rules as ``_item`` keys them): as it is, or as it
    was before it was made a secret. A secret masks as much (``_masks_as_much``): of a type let through, the rule leaves
    in clear nothing more of a type the settings mask (``Masker._merged`` masks where it sits a value of a type masked
    inside a value let through, a secret's as any other); what more it can leave in clear is of types let through (its
    span is not carved around what else is found, ``merge._carve``: an address let through around a term masked stays
    in clear but for the term, where the plain rule's leaves them to merge and the address is masked whole). A
    company's secret field it may name makes it one (the floor's raise, ``ee.policy._Raise._final``)."""
    return _item(dumped) in before or (dumped["secret"] and _item({**dumped, "secret": False}) in before)


GUIDANCE_CHANGED = "the local reviewer: its guidance changed"


def _reviewer(old: LlmReview, new: LlmReview) -> list[str]:
    out: list[str] = []
    if old.enabled and not new.enabled:
        return ["the local reviewer: turned off"]
    if new.guidance != old.guidance:  # free text, which could tell it to report nothing: also while it is off
        out.append(GUIDANCE_CHANGED)
    if not new.enabled:
        return out
    if REVIEW_MODES.index(new.mode()) < REVIEW_MODES.index(old.mode()):
        out.append(f"the local reviewer: reads less (from {old.mode()} to {new.mode()})")
    elif n := _removed(old.inline, new.inline):
        out.append(f"the local reviewer: {n} kind{'s' if n != 1 else ''} of text no longer read before it leaves")
    if old.on_failure == "stop" and new.on_failure == "send":
        out.append("the local reviewer: a request it cannot review is sent anyway")
    if old.background and not new.background and not new.inline:
        out.append("the local reviewer: no longer reads after sending")
    if new.budget_ms is not None and (old.budget_ms is None or new.budget_ms < old.budget_ms):
        out.append("the local reviewer: less time to review")
    if old.block and not new.block:
        out.append("the local reviewer: can no longer stop a request")
    if n := _removed(old.auto_mask, new.auto_mask):
        out.append(f"the local reviewer: {n} categor{'ies' if n != 1 else 'y'} no longer masked by itself")
    if old.images and not new.images:
        out.append("the local reviewer: no longer sees the images")
    if new.remote and (not old.remote or new.url != old.url):
        out.append("the local reviewer: the original texts go to a server on another machine")
    elif new.remote and new.images and not old.images:
        out.append("the local reviewer: the images go to a server on another machine")
    if new.in_clear() and not old.in_clear():
        out.append("the local reviewer: the original texts cross your network unencrypted (http)")
    if new.certificate and new.certificate != old.certificate:
        out.append("the local reviewer: a new certificate is trusted for its server")
    return out


def _live(old: LiveReview, new: LiveReview) -> list[str]:
    if old.enabled and not new.enabled:
        return ["the Live Reviewer: turned off"]
    if not new.enabled:
        return []
    out = []
    if n := _removed(old.kinds, new.kinds):
        out.append(f"the Live Reviewer: {n} kind{'s' if n != 1 else ''} of text no longer wait for you")
    if new.auto_approve_clean and not old.auto_approve_clean:
        out.append("the Live Reviewer: texts with nothing found leave without asking you")
    if new.timeout_s is not None and (old.timeout_s is None or new.timeout_s < old.timeout_s):
        out.append("the Live Reviewer: a shorter wait for your answer")
    return out


# How strict each way of reading a request member no profile names, or a new value, is (``unknown_members``): a move
# up the rank is a tightening, applied at once; a move down is a loosening, which waits for approval.
MODE_RANK: dict[UnknownMembers, int] = {"check": 0, "ask": 1, "refuse": 2}
# A loosening's reason (never a value): to `check`, from `ask` or `refuse` (what `check` lets through, new values and ID
# forms included: design §2, review m-6); from `refuse` to `ask`.
NEW_MEMBERS_CHECKED = "new request members, values, ID forms and cache key forms pass after the check, with no approval"
NEW_MEMBERS_ASKED = (
    "new request members, values, ID forms, cache key forms and models can be approved instead of refused"
)


def stricter(a: UnknownMembers, b: UnknownMembers) -> UnknownMembers:
    """The stricter of two ways of reading a request member no profile names (``MODE_RANK``)."""
    return a if MODE_RANK[a] >= MODE_RANK[b] else b


# The revision of a settings record's format (``Config.settings_revision``) that 0.16.0 writes: a record below it was
# written by a release before 0.16.0, whose `unknown_members` defaulted to `check`.
SETTINGS_REVISION = 1


def move_to_ask(data: dict[str, Any]) -> dict[str, Any] | None:
    """The upgrade to 0.16.0's move of one settings record as it is kept (config.yaml, the settings approved last, a
    server identity's own part or approved snapshot), design §8: one below ``SETTINGS_REVISION`` was written by a
    release before 0.16.0, and since a `check` chosen there and the untouched default cannot be told apart, both move to
    `ask` (the owner's "Si, predefinito"); `refuse` is kept, and so is anything else (a value that is no mode is refused
    where the record is read). Its projects are not touched: a project never sets `check`. The record moved, a copy at
    ``SETTINGS_REVISION``: a tightening, which waits for no approval. None for one at that revision already, whose
    `check` was chosen since and stays. A release before 0.16.0 cannot read `ask`, so `check` or `refuse` is set before
    going back to one; it ignores the revision, a key its settings do not know, and its save drops it: what it saves
    comes back below it, its `refuse` kept and its `check` moved to `ask` again."""
    revision = data.get("settings_revision")
    if type(revision) is int and revision >= SETTINGS_REVISION:
        return None
    moved = dict(data)
    if moved.get("unknown_members", "check") == "check":
        moved["unknown_members"] = "ask"
    moved["settings_revision"] = SETTINGS_REVISION
    return moved


def moves_a_value(data: dict[str, Any]) -> dict[str, Any] | None:
    """``move_to_ask(data)`` where it changes a setting, the record's `unknown_members` (`check`, or none, to `ask`):
    what the upgrade writes where the record is kept. None where it changes none: a record at revision 1, or below it
    on `ask` or `refuse`, reads the same moved or not, and its next save writes it at revision 1 (what Latet saves is
    read moved first), so it is not written over for its revision alone."""
    moved = move_to_ask(data)
    return moved if moved is not None and moved.get("unknown_members") != data.get("unknown_members") else None


def _new_members(old: Config, new: Config) -> list[str]:
    """A request member no request profile names, or a new value, read more loosely than before (``unknown_members``,
    down ``MODE_RANK``): a project may set it too. Settings that do not say it are `ask`, the default since 0.16.0,
    whose upgrade moves settings on `check` there with no approval (``move_to_ask``)."""
    if MODE_RANK[new.unknown_members] >= MODE_RANK[old.unknown_members]:
        return []
    return [NEW_MEMBERS_CHECKED if new.unknown_members == "check" else NEW_MEMBERS_ASKED]


def effective_unknown_members(config: Config, project: ProjectSettings | None) -> UnknownMembers:
    """How a request member no request profile names, or a new value, is read: the stricter (``stricter``) of what the
    settings in use say (a company's floor raises them to its own: ``floor.raised_to``, which stays after its license
    ends) and what the project's own settings say (a repository's latet.yaml, your settings for the folder: they may
    only tighten it, `ask` or `refuse`). Never a request's word: no header, no launch claim."""
    own = project.unknown_members if project is not None else None
    return stricter(config.unknown_members, own) if own is not None else config.unknown_members


def new_members_checked(old: Config, new: Config) -> dict[str, Any] | None:
    """What an approval from ``old`` to ``new`` moves of ``unknown_members`` down ``MODE_RANK`` (`refuse` to `ask`,
    either to `check`), as a server's administration log says it (design §3), never a folder: ``scope`` ``identity``
    when the settings themselves move, else ``project``; ``projects``, how many of their projects an entry's own change
    moves down (its value taken away or lowered, under the new settings), when any does; and ``value``, the loosest way
    the move reaches (the settings' new one, else the projects' loosest). None when it moves nothing so (a move up the
    rank among them)."""
    from latet.projects import norm_path

    reached: list[UnknownMembers] = []
    top = MODE_RANK[new.unknown_members] < MODE_RANK[old.unknown_members]
    if top:
        reached.append(new.unknown_members)
    after = {norm_path(entry.path): entry for entry in new.projects}
    projects = 0
    for entry in old.projects:
        if entry.unknown_members is None:
            continue
        held = stricter(new.unknown_members, entry.unknown_members)  # what the entry kept would hold now
        now = effective_unknown_members(new, after.get(norm_path(entry.path)))
        if MODE_RANK[now] < MODE_RANK[held]:
            projects += 1
            reached.append(now)
    if not reached:
        return None
    scope = "identity" if top else "project"
    value = min(reached, key=MODE_RANK.__getitem__)
    details: dict[str, Any] = {"setting": "unknown_members", "value": value, "scope": scope}
    if projects:
        details["projects"] = projects
    return details


# The rule "hold" given up (``Config.leftovers``, `hold` to `report`): an agent's tool call where a fake may be left
# runs again, reported only.
LEFTOVERS_REPORTED = "tool calls where a fake may be left: no longer held"


def _masking(old: Config, new: Config) -> list[str]:
    """What lowers the masking keys, the ones a project may set too."""
    out: list[str] = []
    if _PROFILES[new.profile] < _PROFILES[old.profile]:
        out.append(f"profile: from {old.profile.value} to {new.profile.value}")
    if n := len(_effective_pii(old) - _effective_pii(new)):
        out.append(f"personal data: {n} type{'s' if n != 1 else ''} no longer detected")
    if n := _removed(old.phone_regions, new.phone_regions):
        out.append(f"phone numbers: {n} countr{'ies' if n != 1 else 'y'} no longer recognised")
    if private_ips(old) and not private_ips(new):
        out.append("private IP addresses: no longer masked")
    if n := _added(old.disabled_secret_rules, new.disabled_secret_rules):
        out.append(f"secret rules: {n} turned off")
    recognizers_before = recognizers_in_force(old.recognizers)
    recognizers_after = recognizers_in_force(new.recognizers)
    policies_before = _policies(old.policies, recognizers_before)
    policies_after = _policies(new.policies, recognizers_after)
    # The types whose values the new settings leave in clear: a term or a field rule of one leaves what it finds so.
    through = {etype for etype, policy in policies_after.items() if policy == Policy.ALLOW}
    # Of a type let through, a term still masks something (an EMAIL one brings its domain along): taken out, or
    # matching fewer forms, it is said as any term.
    removed, narrowed = _terms_lowered(old.terms, new.terms)
    if removed:
        out.append(f"terms: {_values(removed)} no longer masked")
    if narrowed:
        out.append(f"terms: {narrowed} match{'es' if narrowed == 1 else ''} fewer forms")
    if n := _terms_in_clear(old.terms, new.terms, through):
        out.append(f"terms: {n} that leave what they find in clear (policy allow)")
    # A recognizer is free text too: one changed may find less, or none (turned off); one whose type's policy in force
    # lets its finds through leaves them in clear. Matched by what it finds and does, not by its name or its type.
    changed, in_clear = _recognizers_lowered(recognizers_before, recognizers_after, policies_before, policies_after)
    changed_at = len(out)  # where a type's policy loosened that nothing names is said as a recognizer changed, below
    if changed:
        out.append(f"recognizers: {changed} changed or removed")
    if in_clear:
        out.append(f"recognizers: {in_clear} that leave what they find in clear (policy allow)")
    if n := _added(old.allow_values, new.allow_values):
        out.append(f"values never to mask: {n} added")
    if n := _added(old.allow_patterns, new.allow_patterns):
        out.append(f"patterns of values never to mask: {n} added")
    # A type weighed as the policy it ends up with, said by its name when something else finds values of it: one
    # `policies` names on either side (an entry taken away leaves the type to its recognizer's own, `allow` perhaps),
    # one a term or a field rule of either side uses, and one Latet's own detectors give (strict data mode's DATA, the
    # name detector's, the local reviewer's: ``detected_types``), whose values all follow a recognizer's own policy as
    # their type's default (one with `policy: allow` retyped to a term's type, or to DATA, sends those values in
    # clear). Any other type a change loosens is said as a recognizer changed, without a type named, as before 0.9.8:
    # the vault finds remembered values again under the type they were found as (Ruling 098-R4).
    lowered = sorted(
        etype
        for etype in {*policies_before, *policies_after}
        if _POLICIES[policies_after.get(etype, Policy.MASK)] < _POLICIES[policies_before.get(etype, Policy.MASK)]
    )
    if lowered:
        from latet.engine.build import detected_types

        weighed = {*old.policies, *new.policies, *detected_types()}
        weighed |= {found_type(term) for terms in (old.terms, new.terms) for term in terms}
        weighed |= {found_type(rule) for fields in (old.fields, new.fields) for rule in fields}
        unnamed = 0
        for etype in lowered:
            if etype in weighed:
                before, after = policies_before.get(etype, Policy.MASK), policies_after.get(etype, Policy.MASK)
                out.append(f"policy for {etype}: from {before.value} to {after.value}")
            else:
                unnamed += 1
        if unnamed and not changed:
            out.insert(changed_at, f"recognizers: {unnamed} changed or removed")
    if old.ner == "auto" and new.ner == "off":
        out.append("local name detection: turned off")
    # As it applies: the profile's when `data` is not set, so leaving max turns it off too.
    strict_before, strict_after = old.data_mode() == "strict", new.data_mode() == "strict"
    if strict_before and not strict_after:
        out.append("strict data mode: turned off")
    elif strict_after and new.data_tools and (not old.data_tools or _removed(old.data_tools, new.data_tools)):
        out.append("strict data mode: covers fewer tools")
    # A file or a web address named is data with strict data mode on or off: one taken away covers less either way.
    if _removed(old.data_files, new.data_files):
        out.append("strict data mode: covers fewer files")
    if _removed(old.data_hosts, new.data_hosts):
        out.append("strict data mode: covers fewer web addresses")
    # The first rule that matches a field is the one in use: one that masked, taken out, put out of use or masking less,
    # lowers (of a type let through too: it still masks something, as a term), and so does one placed before it, new or
    # moved ahead, that may match one of its fields and masks less (``_field_changes``, too many of them to weigh one by
    # one too); one that kept the field's values in clear, taken out, masks them again. In a project, each layer's rules
    # apart too (``_fields_lowered``).
    if _fields_lowered(old.fields, new.fields, policies_before, policies_after):
        out.append(CHANGED_FIELDS)
    old_fields, new_fields = [f.model_dump() for f in old.fields], [f.model_dump() for f in new.fields]
    kept_before = {_item(f) for f in old_fields}
    if any(not f.mask and _item(dumped) not in kept_before for f, dumped in zip(new.fields, new_fields, strict=True)):
        out.append("field rules: values kept in clear in strict data mode")
    # One that masks, of a type let through: its values, found by their field, outrank what else finds them (a secret's
    # name) and are left in clear. One held already as it is lowers nothing of its own, as a term (``_terms_in_clear``),
    # nor one made a secret since of what the settings mask (``_held``): what more it can leave in clear is of types
    # let through.
    in_clear = {
        _item(dumped)
        for rule, dumped in zip(new.fields, new_fields, strict=True)
        if rule.mask and found_type(rule) in through and not _held(dumped, kept_before)
    }
    if n := len(in_clear):
        out.append(f"field rules: {n} that leave what they find in clear (policy allow)")
    before = old.dump_guard or None
    after = new.dump_guard or None
    if before is not None and (after is None or after > before):
        out.append("dump guard: raised or turned off")
    # What is sent in the end: images: mask with the max profile sends images that max alone would not.
    images_before, images_after = image_policy(old).send, image_policy(new).send
    if new.images != old.images and IMAGES_RANK[images_after] < IMAGES_RANK[images_before]:
        out.append(f"images: from {images_before} to {images_after}")
    if old.ocr == "auto" and new.ocr == "off":
        out.append("the text in images: no longer read")
    if old.leftovers == "hold" and new.leftovers == "report":
        out.append(LEFTOVERS_REPORTED)
    return out


@functools.cache
def _sample() -> str:
    """What a build tries a recognizer on (``compile_all``'s corpus): read once."""
    from latet.engine.corpus import benign_sample

    return benign_sample()


# The recognizers kept compiled by their JSON (``_built``): at least both sides of a weighing of a server's identity's
# settings at their caps, its own recognizers with as many an edition may share (``server.shared.OWN_RULES``), so that
# no call compiles them all again; past the cache's size each call compiled every one again (seconds a call).
RECOGNIZERS_COMPILED = 4096


@functools.lru_cache(maxsize=RECOGNIZERS_COMPILED)
def _built(recognizer: str) -> tuple[str, str | None]:
    """A recognizer (its canonical JSON) as a build compiles it (``compile_one``, with the types Latet has and the
    corpus ``compile_all`` is given): its name, and its type when the build keeps it in use (valid, enabled, not too
    broad); None when it does not. Kept by its JSON: a re-application weighs the same recognizers again and again."""
    from latet.engine.build import reserved_types
    from latet.engine.detectors.recognizers import compile_one

    found, status = compile_one(json.loads(recognizer), reserved_types(), _sample())
    return status.name, (found.etype if found is not None else None)


def recognizers_in_force(recognizers: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The recognizers a build of ``recognizers`` keeps, by name, as ``compile_all`` does: the first of each name, a
    broken one's too, and none whose type one before it in use has; a recognizer that does not compile (or is off, or
    too broad) takes no type, so that it never puts one of its type out of use where the build keeps that one. In a
    project the global ones come first: one added there with the name or the type of the project's own puts that one
    out of use, which the project's scope must see (a repository file's is laid apart instead:
    ``projects.effective_config``)."""
    out: dict[str, dict[str, Any]] = {}
    names: set[str] = set()
    types: set[str] = set()
    for recognizer in recognizers:
        if not isinstance(recognizer, dict):
            continue
        name, etype = _built(json.dumps(recognizer, sort_keys=True, default=str))
        if name in names:
            continue
        names.add(name)
        if etype is not None:
            if etype in types:
                continue
            types.add(etype)
        out[name] = recognizer
    return out


def _as_found(recognizer: dict[str, Any], policies: Mapping[str, Policy]) -> tuple[Hashable, int] | None:
    """What a recognizer in force finds and does: its definition but for its name, its type and its own policy
    (``_item``), and how strict the policy in force for its type is (``policies``, as ``_policies`` lays them). None for
    one a build does not keep (off, broken, too broad): it finds nothing."""
    etype = recognizer_type(recognizer)
    if etype is None:
        return None
    core = _item({key: value for key, value in recognizer.items() if key not in ("name", "type", "policy")})
    return core, _POLICIES[policies.get(etype, Policy.MASK)]


def _recognizers_lowered(
    before: dict[str, dict[str, Any]],
    after: dict[str, dict[str, Any]],
    policies_before: Mapping[str, Policy],
    policies_after: Mapping[str, Policy],
) -> tuple[int, int]:
    """How many recognizers in force ``before`` (by name, ``recognizers_in_force``) are changed or removed in
    ``after``, and how many of ``after`` leave what they find in clear (policy allow) where none did before. A
    recognizer is matched by what it finds and does (``_as_found``), not by its name or its type: renamed, laid under a
    name and a type of its own in a project (``projects.effective_config``), or given a stricter policy, it is the same
    recognizer; one that finds other values, or whose type's policy in force got looser, is not. One the same by name
    and definition on both sides is left out first (a `policies` entry changed around it is said as that policy). One
    that left what it found in clear masked nothing: taken out, or changed into one of its name that masks what it
    finds, it masks no less (changed into one that leaves other values in clear, it is said). In time linear in the
    lists."""
    allow = _POLICIES[Policy.ALLOW]
    same = {name for name, body in before.items() if after.get(name) == body}
    found_before = [(name, _as_found(body, policies_before)) for name, body in before.items() if name not in same]
    found_after = [_as_found(body, policies_after) for name, body in after.items() if name not in same]
    free: dict[Hashable, list[int]] = {}  # by definition, the policies in force after, the least strict first
    for core, rank in sorted((found for found in found_after if found is not None), key=lambda found: found[1]):
        free.setdefault(core, []).append(rank)
    changed = 0
    for name, found in found_before:
        if found is None:
            continue
        core, rank = found
        ranks = free.get(core, [])
        place = next((i for i, kept in enumerate(ranks) if kept >= rank), None)
        if place is not None:
            del ranks[place]  # matched: the least strict that is as strict, the stricter ones left for others
        elif rank != allow or ((now := after.get(name)) is not None and _leaves_in_clear(now, policies_after)):
            changed += 1
    in_clear = sum(1 for ranks in free.values() for rank in ranks if rank == allow)
    return changed, in_clear


def _leaves_in_clear(recognizer: dict[str, Any], policies: Mapping[str, Policy]) -> bool:
    """Whether ``recognizer``, in force, leaves what it finds in clear: its type's policy in force (``policies``, as
    ``_policies`` lays them) is allow."""
    etype = recognizer_type(recognizer)
    return etype is not None and policies.get(etype, Policy.MASK) == Policy.ALLOW


def keeps_in_clear(recognizer: Any) -> bool:
    """A recognizer whose own policy lets what it finds through (``policies`` cannot see it)."""
    return isinstance(recognizer, dict) and str(recognizer.get("policy") or "").lower() == Policy.ALLOW.value


def recognizer_type(recognizer: Any) -> str | None:
    """The type a build gives ``recognizer`` when it keeps it in use (``_built``); None when it does not."""
    if not isinstance(recognizer, dict):
        return None
    return _built(json.dumps(recognizer, sort_keys=True, default=str))[1]


def _policies(policies: Mapping[str, Policy], in_force: dict[str, dict[str, Any]]) -> dict[str, Policy]:
    """Each type's policy as a build lays them (``build_masker``): a recognizer's own is its type's default, an entry of
    ``policies`` wins; a type in neither is masked. ``in_force``: the recognizers as a build keeps them
    (``recognizers_in_force``)."""
    out: dict[str, Policy] = {}
    for recognizer in in_force.values():
        own = str(recognizer.get("policy") or "").lower()
        if own in _POLICY_NAMES:
            etype = _built(json.dumps(recognizer, sort_keys=True, default=str))[1]
            if etype is not None:
                out[etype] = Policy(own)
    return out | dict(policies)


def policies_in_force(config: Config) -> dict[str, Policy]:
    """Each type's policy in ``config`` as a build lays them (``_policies``): a type in neither its policies nor its
    recognizers' own is masked."""
    return _policies(config.policies, recognizers_in_force(config.recognizers))


def lets_through(config: Config) -> frozenset[str]:
    """The types whose values ``config`` leaves in clear (policy allow), as a build lays the policies: a term or a field
    rule of one leaves what it finds in clear."""
    return let_through_by(config.policies, config.recognizers)


def let_through_by(policies: Mapping[str, Policy], recognizers: list[Any]) -> frozenset[str]:
    """The types ``policies`` and ``recognizers`` leave in clear together (policy allow), as a build lays them: in a
    project, the global ones and the project's own laid over them (``lets_through`` for settings as a whole)."""
    in_force = recognizers_in_force(recognizers)
    return frozenset(etype for etype, policy in _policies(policies, in_force).items() if policy == Policy.ALLOW)


def recognizers_let_through(recognizers: Iterable[Any]) -> frozenset[str]:
    """The types of ``recognizers`` whose own policy lets what they find through, each as a build types it."""
    out: set[str] = set()
    for recognizer in recognizers:
        if isinstance(recognizer, dict) and keeps_in_clear(recognizer):
            etype = _built(json.dumps(recognizer, sort_keys=True, default=str))[1]
            if etype is not None:
                out.add(etype)
    return frozenset(out)


def folders_let_through(folders: Iterable[ProjectSettings]) -> frozenset[str]:
    """The types the own settings of ``folders`` (your settings for a project, a repository's latet.yaml) may let
    through there: their own policies set to allow, and the types of their own recognizers that let what they find
    through. A term or a field rule of one of them, added at the top, leaves what it finds in clear in such a folder."""
    out: set[str] = set()
    for folder in folders:
        out.update(etype for etype, policy in folder.policies.items() if policy == Policy.ALLOW)
        out.update(recognizers_let_through(folder.recognizers))
    return frozenset(out)


class _Changed:
    """The terms and field rules a change of the top adds or changes: a term new by its value, type and options, a field
    rule new as a whole. The only ones of the top's lists that can leave values in clear in a folder whose own settings
    let their type through (``folders_let_through``) and not at the top, where what else a change of the lists lowers (a
    term removed, one matching fewer forms) is said already: weighed in each such folder alone (``in_clear``), without
    the tens of thousands of terms that did not change. A folder's own term is in force there whatever the top holds but
    the very same entry (``effective_config``): one the top no longer holds brings into force no form that was not.
    And the field rules the change may put in use for a field in place of others (``_field_changes``), where only the
    policies of their types say whether they mask less (``_by_policies``): weighed by a folder's own (``pairs``, by
    their two types, which lower alike), which may not be the top's. Too many of them to weigh one by one, the change is
    said at the top. Made in time linear in the lists, once a check."""

    def __init__(self, old: Config, new: Config) -> None:
        had = {(t.value, found_type(t), t.case_sensitive, t.whole_word) for t in old.terms}
        self.terms = [t for t in new.terms if (t.value, found_type(t), t.case_sensitive, t.whole_word) not in had]
        keys = {_term_key(t) for t in self.terms}
        self.before: dict[tuple[str, str], list[TermConfig]] = {}  # the top's entries of those values and types before
        for term in old.terms:
            if (key := _term_key(term)) in keys:
                self.before.setdefault(key, []).append(term)
        self.fields: list[tuple[FieldRule, dict[str, Any]]] = []  # each with its dump; one made a secret is held
        # A rule and one that may be in use in its place now, by their types.
        self.pairs: dict[tuple[str, str], list[tuple[FieldRule, FieldRule]]] = {}
        if old.fields != new.fields:
            rules = {_item(f.model_dump()) for f in old.fields}
            self.fields = [(f, dumped) for f in new.fields if not _held(dumped := f.model_dump(), rules)]
            for rule, now in _field_changes(old.fields, new.fields) or ():  # None: too many, said at the top
                if now is not None and _by_policies(rule, now):
                    self.pairs.setdefault((found_type(rule), found_type(now)), []).append((rule, now))
        self.types = {found_type(t) for t in self.terms}
        self.types |= {found_type(f) for f, _ in self.fields if f.mask}

    def in_clear(
        self,
        policies_before: Mapping[str, Policy],
        policies_after: Mapping[str, Policy],
        layers: Sequence[ProjectSettings],
        strict: Collection[int] = (),
    ) -> list[str]:
        """What the changed terms and field rules leave in clear or lower in a folder whose types' policies in force
        are ``policies_before`` and ``policies_after`` (``policies_in_force``) and whose own settings are ``layers`` (a
        repository's file, your settings for the folder), as ``_masking`` weighs that folder's lists in full: a term
        whose value and type the folder had before (from the top and from every layer that holds them, as
        ``effective_config`` adds them) in no form it matches, a field rule that masks and that none of its layers holds
        (``_held``), and one of the top's in use in place of another of the top's that masks less there (``pairs``: your
        settings for the folder lay their rules before the top's, and a rule of the name of one of theirs is in use for
        none of its fields; a strict layer's rules are weighed apart from yours, as ``_fields_lowered`` says).
        ``strict``: the places in ``layers`` of the ones that may only add protection (a repository file), whose term
        or field rule of a type let through is set aside there, never in force, as one that keeps its values in clear
        (``projects._layer``)."""
        through = {etype for etype, policy in policies_after.items() if policy == Policy.ALLOW}
        out: list[str] = []
        if terms := [t for t in self.terms if found_type(t) in through]:
            keys = {_term_key(t) for t in terms}
            before = [e for key in keys for e in self.before.get(key, [])]
            for i, layer in enumerate(layers):
                before += [
                    term
                    for term in layer.terms
                    if _term_key(term) in keys and (i not in strict or found_type(term) not in through)
                ]
            if n := _terms_in_clear(before, terms, through):
                out.append(f"terms: {n} that leave what they find in clear (policy allow)")
        if self.pairs:
            names = {f.name.lower() for i, layer in enumerate(layers) if i not in strict for f in layer.fields}
            if any(
                not _masks_as_much(*pairs[0], policies_before, policies_after)
                and any(rule.name.lower() not in names and now.name.lower() not in names for rule, now in pairs)
                for pairs in self.pairs.values()
            ):
                out.append(CHANGED_FIELDS)
        rules = [dumped for rule, dumped in self.fields if rule.mask and found_type(rule) in through]
        held = {
            _item(f.model_dump())
            for i, layer in enumerate(layers)
            for f in layer.fields
            if i not in strict or found_type(f) not in through
        }
        if n := len({_item(dumped) for dumped in rules if not _held(dumped, held)}):
            out.append(f"field rules: {n} that leave what they find in clear (policy allow)")
        return out


def lowered_in_project(old: Config, new: Config) -> list[str]:
    """What the rules of a project, ``new``, lower against ``old`` (the same global settings around both): its masking,
    how it reads new request members, its local reviewer and its Live Reviewer, which is all a project sets. One reason
    each, never a value."""
    return (
        _masking(old, new)
        + _new_members(old, new)
        + _reviewer(old.llm_review, new.llm_review)
        + _live(old.live_review, new.live_review)
    )


# The lists a project's own settings only add to: inside a project each holds the global items and the project's (its
# field rules first), so that what a change of the global ones lowers there, it lowers at the top as much, where it is
# said. A folder whose entry is the same on both sides is weighed without them (``_context``). The field rules are the
# exception: a folder's own rules and policies meet yours there (``_Changed.pairs``, ``_crossed``), so a change of them
# is weighed in each folder too, and reads the repositories remembered (``weighs_repositories``).
_ADDED_TO = ("terms", "allow_values", "allow_patterns", "disabled_secret_rules", "phone_regions", "fields")


def _context(config: Config) -> Config:
    """What of ``config`` a project's entry is laid over and a change of it can lower there beyond what it lowers at
    the top: ``config`` without the lists an entry only adds to (``_ADDED_TO``), its projects and its destinations. A
    setting the global settings write as their own profile has it changes nothing at the top, and overrides there what
    a project's stricter profile gives where it is not set (private addresses, strict data mode and its tools, the
    types of personal data, the images); the Live Reviewer a project turns on takes the global settings' kinds and
    waits; a global recognizer of the name or the type of a project's own puts that one out of use."""
    return config.model_copy(update={key: [] for key in (*_ADDED_TO, "projects", "upstreams")})


def _by_folders(said: list[tuple[str, str]]) -> list[str]:
    """``(folder, reason)`` pairs as they are said: a reason of one folder as ``project <folder>: <reason>``, one of
    several once, its folders named up to three and then counted (``projects a, b and 198 more: <reason>``), in the
    order each reason first came. Two hundred folders with two settings lowered make two reasons, never four hundred."""
    folders: dict[str, list[str]] = {}
    for name, reason in said:
        names = folders.setdefault(reason, [])
        if name not in names:
            names.append(name)
    out = []
    for reason, names in folders.items():
        if len(names) == 1:
            out.append(f"project {names[0]}: {reason}")
        elif len(names) <= 3:
            out.append(f"projects {', '.join(names[:-1])} and {names[-1]}: {reason}")
        else:
            out.append(f"projects {', '.join(names[:2])} and {len(names) - 2} more: {reason}")
    return out


def _own_lowering(new: Config, repo: Any, was: Any, now: Any) -> list[str]:
    """What an entry's own change lowers, weighed under the new settings alone: said for its folder even when the top
    lowers the same, in the same words (the folder's own lowering is hers to approve too)."""
    from latet.projects import effective_config

    before, _ = effective_config(new, repo, was)
    after, _ = effective_config(new, repo, now)
    return lowered_in_project(before, after)


def _shape(entry: Any) -> str:
    """What an entry sets that a change of its context can lower: all of it but its folder and the lists it only adds
    to. Entries of one shape are weighed once."""
    return json.dumps(entry.model_dump(mode="json", exclude={"path", *_ADDED_TO}), sort_keys=True)


def _projects(old: Config, new: Config, top: Collection[str] = ()) -> list[str]:
    """What the change lowers in each project of your settings, weighed as it applies there: the project's rules under
    the old settings against its rules under the new ones, each laid over its own side's global settings, so that a
    change of the global settings that lowers protection only in a project whose own settings are stricter (a stricter
    profile, the Live Reviewer turned on there) is weighed where it lands. A folder whose entry is the same on both
    sides is weighed only when its context changed (``_context``), once for every entry of one shape, without the lists
    it only adds to; and, where its own settings let a type through (``folders_let_through``), for the terms and field
    rules the top changed of such a type alone (``_Changed``), which leave what they find in clear there, and where
    they set policies or recognizers, for the top's field rules put in use in place of others that may mask less by
    the policies there (``_Changed.pairs``). A reason ``top`` gives already, the global settings' own, is not said
    again for each folder, but one the folder's own entry gives too (``_own_lowering``). Folders that share a reason
    say it once (``_by_folders``)."""
    from latet.projects import effective_config, norm_path

    said: list[tuple[str, str]] = []
    before = {norm_path(e.path): e for e in old.projects}
    after = {norm_path(e.path): e for e in new.projects}
    contexts: tuple[Config, Config] | None = None
    shapes: dict[str, list[str]] = {}  # what a change of the context lowers in an entry of a shape
    in_force: dict[str, tuple[dict[str, Policy], dict[str, Policy]]] = {}  # an entry of a shape's policies, both sides
    changed: _Changed | None = None  # what the top changed of its terms and field rules, made once if needed
    fields_changed = old.fields != new.fields
    for path in sorted({*before, *after}):
        was, now = before.get(path), after.get(path)
        name = Path(path.rstrip("/\\")).name or path
        if (was is None or was.enabled) and now is not None and not now.enabled:
            said.append((name, "Latet turned off"))
            continue
        own: Collection[str] = ()
        if was == now and now is not None:
            if contexts is None:
                contexts = (_context(old), _context(new))
            reasons: list[str] = []
            shape: str | None = None
            if contexts[0] != contexts[1]:
                shape = _shape(now)
                if shape not in shapes:
                    old_here, _ = effective_config(contexts[0], None, now)
                    new_here, _ = effective_config(contexts[1], None, now)
                    shapes[shape] = lowered_in_project(old_here, new_here)
                reasons = list(shapes[shape])
            lets = folders_let_through([now])
            if lets or (fields_changed and (now.policies or now.recognizers)):  # its policies may not be the top's
                changed = changed if changed is not None else _Changed(old, new)
                if lets & changed.types or changed.pairs:
                    shape = shape if shape is not None else _shape(now)
                    if shape not in in_force:
                        here = policies_in_force(effective_config(contexts[1], None, now)[0])
                        had = here
                        if changed.pairs and contexts[0] != contexts[1]:
                            had = policies_in_force(effective_config(contexts[0], None, now)[0])
                        in_force[shape] = had, here
                    reasons += changed.in_clear(*in_force[shape], [now])
        else:
            old_here, _ = effective_config(old, None, was)
            new_here, _ = effective_config(new, None, now)
            reasons = lowered_in_project(old_here, new_here)
            if top and any(reason in top for reason in reasons):
                own = set(_own_lowering(new, None, was, now))
        said += [(name, reason) for reason in reasons if reason not in top or reason in own]
    return _by_folders(said)


def _repositories(
    old: Config, new: Config, repositories: Collection[tuple[str, ProjectSettings]], top: Collection[str]
) -> list[str]:
    """What the change lowers in each project whose repository has a latet.yaml of its own (a computer's: a server
    reads none), weighed as a project of your settings is: its rules under the old settings against its rules under
    the new ones, the file and your settings for its folder laid over each side's own. A repository's stricter profile
    is defeated so by a line written at the top as the global profile has it (``include_private_ips: false``). Weighed
    only where your settings for the folder or what the file is laid over changed; and, where the file or your settings
    for the folder let a type through (``folders_let_through``), for the terms and field rules the top changed of such
    a type alone (``_Changed``), and where they set policies or recognizers, for the top's field rules put in use in
    place of others that may mask less by the policies there (``_Changed.pairs``); where the file holds a secret or an
    EMAIL rule, for a rule of the top put in use in its place (``_crossed``), unless the top says its field rules'
    change already."""
    from latet.projects import YOURS_LAYER, effective_config, personal_for

    said: list[tuple[str, str]] = []
    contexts: tuple[Config, Config] | None = None
    changed: _Changed | None = None  # what the top changed of its terms and field rules, made once if needed
    fields_changed = old.fields != new.fields
    for root, repo in repositories:
        was, now = personal_for(old.projects, root), personal_for(new.projects, root)
        name = Path(root.replace("\\", "/").rstrip("/")).name or root
        if was == now:
            if contexts is None:
                contexts = (_context(old), _context(new))
            if contexts[0] == contexts[1]:  # the same rules there on both sides, but for the top's lists
                layers = [repo] if now is None else [repo, now]
                lets = folders_let_through(layers)
                reasons = []
                if lets or (fields_changed and any(layer.policies or layer.recognizers for layer in layers)):
                    changed = changed if changed is not None else _Changed(old, new)
                    if lets & changed.types or changed.pairs:
                        here = policies_in_force(effective_config(contexts[1], repo, now)[0])
                        reasons = changed.in_clear(here, here, layers, strict=(0,))
                # A secret or an EMAIL rule of the file put out of use by one of your rules (``_crossed``): the file's
                # rules and your settings for the folder the same on both sides, laid before the top's, as
                # ``effective_config`` lays them.
                if fields_changed and CHANGED_FIELDS not in (*reasons, *top) and any(map(holds_its_kind, repo.fields)):
                    laid, _ = effective_config(contexts[1], repo, now)
                    here = policies_in_force(laid)
                    first = [(rule, _layer_of(rule)) for rule in laid.fields]
                    top_before, top_after = (
                        [(r, YOURS_LAYER) for r in old.fields],
                        [(r, YOURS_LAYER) for r in new.fields],
                    )
                    if _crossed([*first, *top_before], [*first, *top_after], here, here):
                        reasons = [*reasons, CHANGED_FIELDS]
                said += [(name, r) for r in reasons if r not in top]
                continue
        old_here, _ = effective_config(old, repo, was)
        new_here, _ = effective_config(new, repo, now)
        reasons = lowered_in_project(old_here, new_here)
        own: Collection[str] = ()
        if was != now and top and any(reason in top for reason in reasons):
            own = set(_own_lowering(new, repo, was, now))
        said += [(name, r) for r in reasons if r not in top or r in own]
    return _by_folders(said)


# The settings that protect nothing in a project: the port, what the history keeps and for how long. A change of them
# alone lowers nothing in a repository's latet.yaml, and no repository is read for it (R21).
_NOT_PROTECTING = ("port", "history", "retention_days")
# What no repository's latet.yaml can hold, nor is laid over in one (``project_file.REPO_KEYS``): your request
# exceptions are weighed at the top alone, whatever the repositories hold.
_NOT_IN_REPOSITORIES = ("request_exceptions",)


def weighs_repositories(old: Config, new: Config) -> bool:
    """Whether a change from ``old`` to ``new`` can lower anything in a repository's own latet.yaml beyond what it
    lowers at the top (``_repositories``): only where your settings for folders changed, your field rules, or a setting
    that protects and that the file is laid over (``_context``, without ``_NOT_PROTECTING``). Your field rules are laid
    under every repository's file, whose own rules and policies they meet there (``_Changed.pairs``, ``_crossed``): a
    change of them alone can lower a field there that it lowers nowhere at the top (the final review's C1). One that
    changes none of these (a term added, the port, the history and its retention) is weighed the same whatever the
    repositories hold: none need be read for it, and one that cannot be read now holds it back from nothing."""
    if old.projects != new.projects or old.fields != new.fields:
        return True
    unweighed: dict[str, Any] = dict.fromkeys((*_NOT_PROTECTING, *_NOT_IN_REPOSITORIES))
    return _context(old).model_copy(update=unweighed) != _context(new).model_copy(update=unweighed)


def guidance_changes(old: Config, new: Config) -> list[dict[str, str | None]]:
    """Where the local reviewer's guidance changes (``where``: None for the global one, else the
    project's name), with the text before and after: for the dashboard, never for the reasons."""
    from latet.projects import norm_path

    out: list[dict[str, str | None]] = []
    if old.llm_review.guidance != new.llm_review.guidance:
        out.append({"where": None, "before": old.llm_review.guidance, "after": new.llm_review.guidance})
    before = {norm_path(e.path): e.review_guidance for e in old.projects}
    after = {norm_path(e.path): e.review_guidance for e in new.projects}
    for path in sorted({*before, *after}):
        if before.get(path) != after.get(path):
            name = Path(path.rstrip("/\\")).name or path
            out.append({"where": name, "before": before.get(path), "after": after.get(path)})
    return out


def _destinations(old: Config, new: Config) -> list[str]:
    """A destination moved or gone: an agent pointed at it would send its requests, and its keys,
    elsewhere. Taking one away first and adding it back with another address would do the same."""
    now = {d.name: d.url for d in new.upstreams}
    out = []
    for destination in old.upstreams:
        if destination.name not in now:
            out.append(f"destination {destination.name}: removed")
        elif now[destination.name] != destination.url:
            # An exception names its destination: it follows it to the new address (Minor 9), and the move says so.
            bound = sum(1 for row in new.request_exceptions if row.destination == destination.name and row.approved)
            follows = (
                ""
                if not bound
                else ", and the request exception that names it goes with it"
                if bound == 1
                else f", and the {bound} request exceptions that name it go with it"
            )
            out.append(f"destination {destination.name}: its address changed{follows}")
    return out


def destination_changes(old: Config, new: Config) -> list[dict[str, str | None]]:
    """The destinations moved or gone, with their address before and after (None: gone): for the
    dashboard, which shows where requests would go."""
    now = {d.name: d.url for d in new.upstreams}
    return [
        {"name": d.name, "before": d.url, "after": now.get(d.name)} for d in old.upstreams if now.get(d.name) != d.url
    ]


def _exceptions(old: Config, new: Config) -> list[str]:
    """The request exceptions ``new`` adds, widens, renews or makes permanent (D3, R-108): each a loosening, said by
    its destination alone, never by what it names or its description. One taken away, narrowed, shortened, scoped to a
    project, made no longer permanent or only described applies at once. One whose id, approval time or revision is
    not the one approved is new: Latet's stamps are never caller input."""
    before = {row.id: row for row in old.request_exceptions if row.id is not None}
    return [
        f"a request exception for {row.destination}: {_approved_as(row, how)}"
        for row in new.request_exceptions
        if (how := exception_loosened(before.get(row.id) if row.id is not None else None, row)) is not None
    ]


def _approved_as(row: Any, how: str) -> str:
    """What approving ``row`` approves, as its approval says it (I-2, D3): how it lowers protection, how long it then
    lasts (``permanent``, chosen on purpose, or its days), and that it lets a credential through unread when one of
    its components is a destination's credential (D4); by category alone, never what it names or its description."""
    if how == "made permanent":
        words = how
    elif row.permanent:
        words = f"{how}, permanent"
    else:
        words = f"{how} for {row.days} days"
    if any(component.role == "credential" for component in row.components):
        words += ", lets a credential through unread"
    return words


def exception_view(row: Any) -> dict[str, Any]:
    """An exception as the dashboard shows it to its owner (P2-7): what it names (each component's kind, exact name,
    role and a body member's type), where (its destination and request profile), for whom (``identity``, or ``project``
    with the project folder's name alone), why by category, how long and the owner's own words. Never a request's
    value."""
    from pathlib import PureWindowsPath

    project = PureWindowsPath(row.project).name or row.project if row.project is not None else None
    return {
        "id": row.id,
        "destination": row.destination,
        "profile": row.profile,
        "scope": "project" if row.project is not None else "identity",
        "project": project,
        "reason": row.reason,
        "components": [{"kind": c.kind, "name": c.name, "role": c.role, "type": c.type} for c in row.components],
        "days": row.days,
        "permanent": row.permanent,
        "description": row.description,
        # Who approved it, by its category (owner, person, administration, security, controllers): None while it waits;
        # with security or controllers (Latet Enterprise), the name of the person who did.
        "issuer": row.issuer,
        "approver": row.approver,
    }


def exception_changes(old: Config, new: Config) -> list[dict[str, Any]]:
    """The request exceptions ``new`` adds, widens, renews or makes permanent against ``old`` (the settings approved),
    each as the dashboard shows it (``exception_view``) with how it lowers protection (``how``): what an approval would
    let through, read before it is approved (R-75: one for the whole identity says so)."""
    before = {row.id: row for row in old.request_exceptions if row.id is not None}
    out = []
    for row in new.request_exceptions:
        how = exception_loosened(before.get(row.id) if row.id is not None else None, row)
        if how is not None:
            out.append({**exception_view(row), "how": how})
    return out


def exception_loosened(was: Any, row: Any) -> str | None:
    """How ``row`` lowers protection against ``was``, the approved exception of the same id (None: there is none):
    ``added``, ``widened``, ``made permanent`` or ``renewed``; None when it does not."""
    from latet.projects import norm_path

    if was is None or (_stamps(was) != _stamps(row) and not _earlier(was, row)):
        return "added"
    project_was = norm_path(was.project) if was.project is not None else None
    project_now = norm_path(row.project) if row.project is not None else None
    # A body member's type is part of what it names: the same pointer with another type lets another value through.
    components_was = {(c.kind, c.name, c.type): c.role for c in was.components}
    if (
        (row.destination, row.profile) != (was.destination, was.profile)
        or (project_was is not None and project_now != project_was)
        or any(components_was.get((c.kind, c.name, c.type)) not in (c.role, "credential") for c in row.components)
    ):
        return "widened"
    if row.permanent and not was.permanent:
        return "made permanent"
    if not row.permanent and not was.permanent and (row.expires() or row.granted) > (was.expires() or was.granted):
        return "renewed"
    return None


def _stamps(row: Any) -> tuple[Any, ...]:
    """Latet's stamps on an exception, who approved it among them: one whose stamps are not the ones approved is new."""
    return (row.granted, row.revision, row.body_revision, row.issuer, row.approver, row.approver_id)


def stamp_exceptions(
    base: Config,
    approved: Config,
    now: datetime,
    revision: str,
    issuer: str | None = None,
    approver: tuple[str, str] | None = None,
) -> Config:
    """``approved`` as you approved it: each exception it adds, widens, renews or makes permanent against ``base`` (the
    settings approved before) stamped by Latet, a new id, ``now`` as its approval time (its lifetime runs from then),
    the request profiles' ``revision`` (with body components, its body protocol's revision too, R-100) and who
    approved it (``issuer``, and with a decider of the company's ``approver``, their name and id), whatever stamps it
    carried; every other one as it is."""
    from latet.gateway.body_selectors import revision as body_revision
    from latet.gateway.request_policy import body_protocol

    before = {row.id: row for row in base.request_exceptions if row.id is not None}
    rows = []
    for row in approved.request_exceptions:
        if exception_loosened(before.get(row.id) if row.id is not None else None, row) is not None:
            protocol = body_protocol(row.profile) if any(c.kind == "body" for c in row.components) else None
            row = row.model_copy(
                update={
                    "id": "x" + secrets.token_hex(5),
                    "granted": now,
                    "revision": revision,
                    "body_revision": body_revision(protocol) if protocol is not None else None,
                    "issuer": issuer,
                    "approver": approver[0] if approver is not None else None,
                    "approver_id": approver[1] if approver is not None else None,
                }
            )
        rows.append(row)
    if rows == list(approved.request_exceptions):
        return approved
    return approved.model_copy(update={"request_exceptions": rows})


def _earlier(was: Any, row: Any) -> bool:
    """``row`` the same approval as ``was``, its time moved earlier and nothing else of Latet's changed, who approved it
    included (minors after 0.11, item 8: a relabelled approval waits again): it ends sooner, which applies at once."""
    return (
        was.revision == row.revision
        and was.body_revision == row.body_revision
        and (was.issuer, was.approver, was.approver_id) == (row.issuer, row.approver, row.approver_id)
        and was.granted is not None
        and row.granted is not None
        and (row.granted < was.granted)
    )


def loosened(old: Config, new: Config, repositories: Collection[tuple[str, ProjectSettings]] = ()) -> list[str]:
    """What ``new`` lowers compared with ``old``: one reason each, never a value. Empty: it only adds
    protection, or changes what does not protect (the port, the history). ``repositories``: the folders whose
    repository has a latet.yaml, with what it sets (``Projects.repositories``, a computer's), each weighed as it applies
    there too."""
    out = _masking(old, new) + _new_members(old, new)
    identity_before, identity_after = old.identity, new.identity
    if identity_before.enabled and not identity_after.enabled:
        out.append("this machine's identity: no longer masked")
    elif identity_after.enabled:
        names = (_user_names(identity_before), _user_names(identity_after))
        emails = (identity_before.emails, identity_after.emails)
        dropped = _removed(*names) + _removed(*emails) + _removed(_hosts(identity_before), _hosts(identity_after))
        dropped += bool(identity_before.full_name and identity_before.full_name != identity_after.full_name)
        if dropped:
            out.append(f"this machine's identity: {dropped} detail{'s' if dropped != 1 else ''} no longer masked")
    review_before, review_after = old.auto_mode_review, new.auto_mode_review
    for detail in ("user_name", "paths", "host_name", "git_author"):
        if getattr(review_before, detail) != "allow" and getattr(review_after, detail) == "allow":
            out.append(f"Claude Code's auto mode reviewer: may be sent your {detail.replace('_', ' ')}")
    if new.capture_dir is not None and new.capture_dir != old.capture_dir:
        out.append("raw exchanges: written to a folder (capture_dir)")
    out += _reviewer(old.llm_review, new.llm_review)
    out += _live(old.live_review, new.live_review)
    out += _destinations(old, new)
    out += _exceptions(old, new)
    top = set(out)
    out += _projects(old, new, top)
    if repositories:
        out += [reason for reason in _repositories(old, new, repositories, top) if reason not in out]
    return out


def changed_keys(old: Config, new: Config) -> list[str]:
    """The top-level keys whose values differ: settings alone, never the revision of their record (``move_to_ask``)."""
    a, b = old.model_dump(mode="json"), new.model_dump(mode="json")
    return [key for key in b if key != "settings_revision" and a.get(key) != b.get(key)]
