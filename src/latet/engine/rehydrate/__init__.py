"""Restoring originals in model output, streaming-safe: a fake's exact forms, and its loose forms (its letters and
digits regrouped by the model, ``engine.loose``), written back in the model's layout. A pattern two entities claim with
different replacements is refused: left as written, and reported where the caller asks (``restore_checked``)."""

from __future__ import annotations

import json
import re
import string
import urllib.parse
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace

from latet.engine.escapes import TAIL, cased, ends_with_escape, readings, written_forms
from latet.engine.loose import SEPARATORS_MOST, SPAN_TIMES, is_separator, loose_key
from latet.engine.surrogates.data.names import ordinary
from latet.engine.surrogates.layout import fill_like
from latet.engine.vault import Entity, fake_restored_whole, restored_whole, written_in_escapes


@dataclass(frozen=True, slots=True)
class Restore:
    pattern: str
    replacement: str
    entity_id: str
    word: bool  # needs word boundaries on both sides
    # A loose pattern: ``pattern`` is a fake's loose key (``loose.loose_key``), matched with one or two separators
    # between two of its letters and digits, in either case, and the run found written back as ``replacement`` in the
    # run's layout (``fill_like``): its ``replacement`` holds the value's letters and digits only, as many as its key
    # has, one for one. ``word`` is not read for it: a loose match has rules of its own, and one glued to a longer run
    # (``_glued_left``, ``_glued_right``) is left as written and reported, as a refused pattern is (Ruling R15).
    loose: bool = False
    # Claimed by two entities with different replacements, or with and without word boundaries: matched as any pattern
    # (no shorter one inside a match of it is restored), and left as written (design §1, "One pass, conflicts refused").
    refused: bool = False
    # A part of a person's fake, restored alone (`Rizzo` of `Luca Rizzo`, or `L. Rizzo` with its initial,
    # ``_part_forms``): each match put back is counted (``Restored.parts``, the checked unmask's ``restored_parts``).
    part: bool = False
    # Of a loose pattern: values a run of it may hold as written (a conversation's, whose letters and digits its key
    # holds: ``Engine.restores``), each found as it is written, case kept. A run that holds one is left as written and
    # reported, as a checked unmask leaves a run that holds a value the vault knows (Ruling R18; plan 2's Task 9a, the
    # fellow's I1): every reader of the restores (a stream, a static restore, the recorder's ``Annotator``) so decides.
    known: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Refusal:
    """A match left as written, its pattern refused, its loose run glued to a longer one or refused by ``admit_loose``:
    where it is in the output, and the entity of its restore (the first that claimed the pattern)."""

    start: int
    end: int
    entity_id: str


@dataclass(frozen=True, slots=True)
class Restored:
    """A text restored (``restore_checked``): the ids of the entities restored, in order (``ids``), those restored by a
    loose match (``loose_ids``), where each replacement is in ``text`` (``spans``), and the matches left as written
    (``refused``); and where each replacement's run was in the text given (``sources``, one for each of ``spans``),
    the text being as given everywhere else: what lets a reader of the text given read the restored one again only
    around the replacements (``loose.windows_after``, ``guard.words_after``); and how many replacements put back a
    part of a person's fake alone (``parts``, ``Restore.part``)."""

    text: str
    ids: list[str]
    loose_ids: list[str]
    spans: list[tuple[int, int]]
    refused: list[Refusal]
    sources: list[tuple[int, int]] = field(default_factory=list)
    parts: int = 0


# The characters a JSON string writes escaped (``json.dumps`` with ``ensure_ascii=False``): the quote, the backslash and
# the controls. A text without one is written as it is.
_JSON_ESCAPED = re.compile(r'["\\\x00-\x1f]')


def _json_inner(value: str) -> str:
    if _JSON_ESCAPED.search(value) is None:
        return value
    return json.dumps(value, ensure_ascii=False)[1:-1]


def _claimed(kept: Restore, again: Restore) -> Restore:
    """The restore of a pattern given as ``kept`` first and as ``again`` next: the first, refused where the two put back
    different text or need different word boundaries (a loose pattern needs none). A refused one stays refused."""
    same_bounds = kept.loose or again.word == kept.word
    if kept.refused or (again.replacement == kept.replacement and same_bounds and not again.refused):
        return kept
    return replace(kept, refused=True)


def restores_for(
    entities: Iterable[Entity], json_mode: bool = False, parts: bool = True, *, whole_vault: bool = False
) -> list[Restore]:
    """Every textual form a surrogate may take in model output, with its matching original form. ``parts``: a person's
    name restored by its parts too (``Rinaldi`` alone, of ``Laura Rinaldi``), as a conversation shown the name restores
    it, other than a part that is an ordinary word (``names.ORDINARY_WORDS``: `Gentile` of `Luca Gentile`), restored
    only inside the whole fake, where it once became a real surname in "Gentile cliente"; and its last name after its
    first one's initial (`L. Rizzo` to `M. Rossi`, ``_part_forms``), each a part (``Restore.part``); off where the fakes
    of a whole vault are restored, in which one part alone may be an ordinary word or another person's
    (``Engine.unmask``), and a name of one word is restored in the form it was given alone: in upper or lower case it
    may be an ordinary word too (`anna`), which would become a real name (Ruling T4a). ``whole_vault``: the fakes of a
    whole vault are restored (``Engine.unmask``), and a short one (``vault.short_fake``, 0.10.0's of a short
    secret) only where it stands as a whole word (``vault.fake_restored_whole``); a conversation's restore puts it back
    inside a word too, as 0.10.0 did.

    A pattern is one restore. An entity's first form of it is its claim (one never refuses its own pattern), and a
    pattern two entities claim with different replacements, or with and without word boundaries, is refused (the
    first claim, ``refused``): two persons whose fakes share the first name `Paolo` leave `Paolo` alone as the model
    wrote it, where it once became the first one's (design §1, "One pass, conflicts refused")."""
    out: dict[str, Restore] = {}
    others: dict[str, set[str]] = {}  # the entities after the first that claimed a pattern, by the pattern
    entities = list(entities)  # read twice

    def add(pattern: str, replacement: str, e: Entity, word: bool, part: bool) -> None:
        if not pattern or pattern == replacement:
            return
        kept = out.get(pattern)
        if kept is None:
            out[pattern] = Restore(pattern, replacement, e.id, word, False, False, part)
            return
        if kept.entity_id == e.id or kept.refused:
            return  # its first form of the pattern stands; a refused one stays refused, whoever claims it next
        claimed = others.setdefault(pattern, set())
        if e.id not in claimed:
            claimed.add(e.id)
            # ``_claimed``'s rule, no restore made for the claim: none here is loose nor given refused.
            if replacement != kept.replacement or word != kept.word:
                out[pattern] = replace(kept, refused=True)

    def add_all(forms: list[tuple[str, str]], e: Entity, word: bool, part: bool = False) -> None:
        for s_form, o_form in forms:
            if json_mode:
                add(_json_inner(s_form), _json_inner(o_form), e, word, part)
            else:
                add(s_form, o_form, e, word, part)

    def add_parts(sur: str, orig: str, e: Entity, cased_too: bool, word: bool) -> None:
        """A person's parts after its whole forms (``_part_forms``), where they are restored: a fake of words."""
        if parts and cased_too and e.etype == "PERSON" and " " in sur:
            add_all(_part_forms(sur, orig), e, word, part=True)

    for e in entities:
        # A fake of a word, in its cases too, only where it stands as a whole word; in a whole vault's restore, a short
        # secret's (0.10.0's, which an id or a number can hold by chance) so too, as it is written.
        cased_too, word = restored_whole(e.etype, e.eclass), fake_restored_whole(e, whole_vault)
        add_all(_forms(e.etype, e.surrogate, e.original, cased_too, parts), e, word)
        add_parts(e.surrogate, e.original, e, cased_too, word)
    # A value kept as written in escapes (`Mario%20Rossi`): the other forms a model may write its fake in, each for the
    # value exactly as written; and its fake as it reads (`Nicola Greco` for `Nicola%20Greco`, which the vault keeps
    # apart from every other value and fake), in every form a fake takes, for the value as it reads (`Mario Rossi`), as
    # 0.9.8 gave a name back (Ruling 099-R2). After every value's own forms, which they never take the place of.
    for e in entities:
        words = written_in_escapes(e)
        if words is None:
            continue  # found as it is written, or written as it reads
        cased_too, word = restored_whole(e.etype, e.eclass), fake_restored_whole(e, whole_vault)
        add_all([(form, e.original) for form in written_forms(e.original, e.surrogate, words=words)], e, word)
        read = readings(e.original, e.surrogate, words=words)
        if read is not None and read[0] != e.surrogate:
            add_all(_forms(e.etype, *read, cased_too, parts), e, word)
            add_parts(*read, e, cased_too, word)
    return list(out.values())


def merged(*lists: Iterable[Restore]) -> list[Restore]:
    """The restores of ``lists`` as one, a pattern one restore, by the rule ``restores_for`` keeps within a list: the
    first claim of a pattern stands, an entity's first form of it being its claim, and another entity's claim with
    another replacement or other word boundaries refuses it (``_claimed``), as a claim given refused does. Exact and
    loose patterns apart, a loose one by its key (``loose_key``), as the tries hold them (``Engine.unmask_checked``: the
    whole vault's, the parts of the persons shown and the loose keys of a text)."""
    out: dict[tuple[bool, str], Restore] = {}
    others: dict[tuple[bool, str], set[str]] = {}  # the entities after the first that claimed a pattern
    for restores in lists:
        for r in restores:
            at = (r.loose, loose_key(r.pattern) if r.loose else r.pattern)
            kept = out.get(at)
            if kept is None:
                out[at] = r
                continue
            claimed = others.setdefault(at, set())
            if r.refused or (r.entity_id != kept.entity_id and r.entity_id not in claimed):
                claimed.add(r.entity_id)
                out[at] = _claimed(kept, r)
    return list(out.values())


def _forms(etype: str, sur: str, orig: str, word: bool, parts: bool = True) -> list[tuple[str, str]]:
    """The forms a fake ``sur`` may take in model output, each with the form of ``orig`` it stands for. Capitals and
    small letters leave escapes as they are written (``escapes.cased``). ``parts`` as ``restores_for``'s: off, a
    person's name of one word is not restored in capitals or small letters. Nor is it, ``parts`` on, where it is an
    ordinary word (`Serena`: `una giornata serena`), as a part that is one is not (``_part_forms``, design revision
    item 13): the guard reports it in scope. Its parts are ``_part_forms``'s."""
    forms = [(sur, orig)]
    if etype in ("EMAIL", "DOMAIN", "HOSTNAME"):
        forms += [(cased(sur, False), cased(orig, False)), (cased(sur, True), cased(orig, True))]
    if etype in ("EMAIL", "URL_PASSWORD", "PASSWORD"):
        forms.append((urllib.parse.quote(sur, safe=""), urllib.parse.quote(orig, safe="")))
    if word and (etype != "PERSON" or " " in sur or (parts and not ordinary(sur))):
        forms += [(cased(sur, True), cased(orig, True)), (cased(sur, False), cased(orig, False))]
    return forms


def _part_forms(sur: str, orig: str) -> list[tuple[str, str]]:
    """The parts of a person's fake of two names or more ``sur`` a model may write alone, each with the part of
    ``orig`` it stands for (``_parts``): those of 3 letters or more that are no ordinary word (``names.ORDINARY_WORDS``:
    `Gentile`, `Green`, restored inside the whole fake only, alone being the word); and the fake's last name after its
    first one's initial and a dot (`L. Rizzo` of `Luca Rizzo`), for the value's (`M. Rossi` of `Mario Rossi`), where
    that last name is such a part and the value has two names or more (design revision item 20). A title before a
    part (`Mr.`, `Sig.`, `M.` for Monsieur before a fake whose initial is another) is no part of the fake: it stays as
    written, the part after it restored alone. No other letter is guessed (`Luke` for `Luca`)."""
    fake, value = sur.split(), orig.split()
    forms = [(s_part, o_part) for s_part, o_part in _parts(fake, value) if len(s_part) >= 3 and not ordinary(s_part)]
    last = fake[-1]
    initial = len(fake) > 1 and len(value) > 1 and fake[0][0].isalpha() and value[0][0].isalpha()
    if initial and len(last) >= 3 and not ordinary(last):
        forms.append((f"{fake[0][0]}. {last}", f"{value[0][0]}. {value[-1]}"))
    return forms


def _parts(fake: list[str], value: list[str]) -> list[tuple[str, str]]:
    """Each name of a fake person with the name of the value it stands for: one for one, or, where the fake has names
    the value has not (a wider form, ``generators.gen_person``: `Marco Luca Ferri` for `Mario Rossi`, `Marco Ferri`
    for `Mario`), its first for the first and its last for the last, the others for none."""
    if len(fake) == len(value) or not value:
        return list(zip(fake, value, strict=False))
    return [(fake[0], value[0])] + ([(fake[-1], value[-1])] if len(value) > 1 else [])


def _is_word_char(c: str) -> bool:
    return c.isalnum() or c == "_"


def holds(text: str, restore: Restore) -> bool:
    """Whether ``text`` holds ``restore``'s exact pattern anywhere, inside a longer fake too (the domain of an address),
    standing as a whole word where its restore needs that (``Restore.word``): `Fabio` in `Fabio Zorzi`, not in
    `Fabiola` (``Engine.unmask_checked``: a fake held by ``shown``, design revision item 8(a))."""
    pattern = restore.pattern
    at = text.find(pattern)
    while at >= 0:
        end = at + len(pattern)
        if not restore.word or (
            (at == 0 or not _is_word_char(text[at - 1])) and (end == len(text) or not _is_word_char(text[end]))
        ):
            return True
        at = text.find(pattern, at + 1)
    return False


# The characters of a text that are a loose key's (ASCII letters and digits), each with the key's (``loose_key``).
_KEY_CHAR = {c: loose_key(c) for c in string.ascii_letters + string.digits}
_DIGITS = frozenset(string.digits)


_BEFORE = SEPARATORS_MOST + 1  # the characters before a loose match that tell whether it is glued to them


def _glued_left(before: str) -> bool:
    """Whether a loose match is glued to what precedes it, ``before`` (the ``_BEFORE`` characters before it as written,
    fewer at the start of the text): a letter or a digit right before it, or a digit before one or two separators, as
    a match and ``loose.windows`` join two runs (in `12 347 555 1234` or `12 -347 555 1234` the run is part of a longer
    number, not the fake). A line break, three separators or a letter between part them (Ruling R14)."""
    if before and before[-1] in _KEY_CHAR:
        return True
    k = 0  # the separators right before the match
    while k < min(len(before), SEPARATORS_MOST) and is_separator(before[-1 - k]):
        k += 1
    return 0 < k < len(before) and before[-1 - k] in _DIGITS


def _glued_right(buf: str, end: int, final: bool) -> bool | None:
    """Whether a loose match ending at ``buf[end]`` is glued to what follows it, as ``_glued_left`` to what precedes
    it (`347 555 1234 99`, `347 555 1234- 99`); None while the text read so far cannot tell (not ``final``)."""
    n = len(buf)
    k = 0  # the separators right after the match
    while True:
        at = end + k
        if at == n:
            return None if not final else False
        if buf[at] in (_KEY_CHAR if k == 0 else _DIGITS):
            return True
        if k == SEPARATORS_MOST or not is_separator(buf[at]):
            return False
        k += 1


class _Trie:
    """The exact patterns, by their characters. A pattern given twice is one restore (``_claimed``)."""

    __slots__ = ("first", "root")

    def __init__(self, restores: Iterable[Restore]) -> None:
        self.root: dict = {}
        for r in restores:
            if r.loose:
                continue
            node = self.root
            for ch in r.pattern:
                node = node.setdefault(ch, {})
            kept = node.get("")
            node[""] = r if kept is None else _claimed(kept, r)
        self.first = frozenset(self.root)


class _LooseTrie:
    """The loose patterns, by the characters of their keys (``loose_key``), a key given twice one restore
    (``_claimed``: two fakes with one loose key are refused); ``first``, the characters of a text that may start one, in
    either case; ``longest``, the longest key."""

    __slots__ = ("first", "longest", "root")

    def __init__(self, restores: Iterable[Restore]) -> None:
        self.root: dict = {}
        self.longest = 0
        for r in restores:
            key = loose_key(r.pattern) if r.loose else ""
            if not key:
                continue
            node = self.root
            for ch in key:
                node = node.setdefault(ch, {})
            kept = node.get("")
            node[""] = r if kept is None else _claimed(kept, r)
            self.longest = max(self.longest, len(key))
        self.first = frozenset(c for c, k in _KEY_CHAR.items() if k in self.root)

    def match(self, buf: str, i: int, final: bool, glued: bool) -> tuple[bool, tuple[int, Restore] | None]:
        """The loose match starting at ``buf[i]``, a character of ``first``, ``glued`` or not to what precedes it
        (``_glued_left``): (True, None) while the text read so far cannot tell it (not ``final``), else (False, the
        longest match not glued to what follows it, or None where there is none). Where every match there is glued,
        on the left (all of them) or on the right, the longest is given refused (Ruling R15): it is part of a longer
        run, left as written and reported, as a refused pattern is. Between two characters of a key, one or two
        separators (``SEPARATORS_MOST``, ``is_separator``: never a line break) are skipped, never before its first or
        after its last. A match spans at most ``SPAN_TIMES`` times its key, and a walk no more than the longest key's:
        with two separators at most, a key of n characters spans 3n - 2 at most, and with the two separators read past
        it (whether a digit follows, ``_glued_right``), a stream holds back no more than 3n while a path is open."""
        n = len(buf)
        node = self.root[_KEY_CHAR[buf[i]]]
        j, depth = i + 1, 1  # past the key's characters matched, and how many
        ends: list[tuple[int, Restore]] = []
        while True:
            if "" in node and j - i <= SPAN_TIMES * depth:
                ends.append((j, node[""]))
            if len(node) == (1 if "" in node else 0):
                break  # no longer key goes on from here
            s = j  # past the separators after the last character matched
            while s < n and s - j < SEPARATORS_MOST and is_separator(buf[s]):
                s += 1
            if s == n:
                if not final:
                    return True, None  # what comes next may go on with a longer key
                break
            k = _KEY_CHAR.get(buf[s])
            if k is None or k not in node or s + 1 - i > SPAN_TIMES * self.longest:
                break
            node, j, depth = node[k], s + 1, depth + 1
        if not ends:
            return False, None
        if not glued:
            for end, restore in reversed(ends):
                right = _glued_right(buf, end, final)
                if right is None:
                    return True, None  # the last one only: those before it have more of the walk after them
                if not right:
                    return False, (end, restore)
        end, restore = ends[-1]
        return False, (end, replace(restore, refused=True))


@dataclass(frozen=True, slots=True, eq=False)
class Tries:
    """The tries of one list of restores (``restores``, the very list they were made of), made once for every restore
    that reads it (plan 2's Task 10d): a conversation's, made where its request is prepared, off the event loop
    (``Engine.ready_restores``), read by each restore of its answer on the loop. Never changed once made, and read for
    that list alone (``of_list``): a list made since, equal or not, has tries of its own."""

    restores: Sequence[Restore]
    trie: _Trie
    loose: _LooseTrie
    starts: frozenset[str]  # the characters a match may start with

    @classmethod
    def of(cls, restores: Sequence[Restore], like: Tries | None = None) -> Tries:
        """The tries of ``restores``; the loose trie of ``like`` where its loose restores are those of ``restores``,
        the same objects in the same order (a conversation's two modes share them: ``Engine.restores``)."""
        trie = _Trie(restores)
        loose = like.loose if like is not None and _same_loose(like.restores, restores) else _LooseTrie(restores)
        return cls(restores, trie, loose, trie.first | loose.first)

    def of_list(self, restores: Iterable[Restore]) -> bool:
        """Whether these are the tries of ``restores``: made of that very list."""
        return self.restores is restores


def _same_loose(one: Iterable[Restore], other: Iterable[Restore]) -> bool:
    """Whether the loose restores of ``one`` and ``other`` are the same objects, in the same order."""
    mine, theirs = [r for r in one if r.loose], [r for r in other if r.loose]
    return len(mine) == len(theirs) and all(a is b for a, b in zip(mine, theirs, strict=True))


class StreamRehydrator:
    """Restores surrogates in a stream of text chunks, holding back only a possible partial match.

    Invariant: ``"".join(feed(c) for c in chunks) + flush()`` equals the static restore of the
    concatenated chunks, for every way of splitting the text.

    At one place the longer match in the text wins, the exact one on a tie. A match of a refused pattern, a loose one
    glued to a longer run (``_LooseTrie.match``), one whose run holds a value of its pattern's (``Restore.known``), or
    one that ``admit_loose`` refuses (asked once, of the run as written), is left as written and recorded in
    ``refused``; an exact one inside a word, where its restore needs word boundaries, is no match and recorded nowhere,
    as ordinary words hold fakes' names. The others are put back (a loose
    one in the run's layout, ``fill_like``) and recorded in ``restored``, a loose one in ``loose_ids`` too, each
    replacement's place in the output in ``spans``. While a loose path is open, it holds back no more than
    ``SPAN_TIMES`` times the longest loose key. ``tries``: those made of ``restores`` ahead (``Tries``), read where
    they are of that very list, else its own made.
    """

    def __init__(
        self,
        restores: Iterable[Restore],
        *,
        _admit: Callable[[str], None] | None = None,
        admit_loose: Callable[[str], bool] | None = None,
        tries: Tries | None = None,
    ) -> None:
        if tries is None or not tries.of_list(restores):
            tries = Tries.of(list(restores))  # read twice
        self._trie = tries.trie
        self._loose = tries.loose
        self._starts = tries.starts  # the characters a match may start with
        self._admit = _admit
        self._admit_loose = admit_loose
        self._buf = ""
        self._prev = ""  # last character already emitted, for left word boundaries
        self._read = ""  # the end of the text read so far, as written: an escape there ends a word
        self._size = 0  # characters emitted so far: where the next one is in the output
        self.restored: list[str] = []  # entity ids restored, in order
        self.loose_ids: list[str] = []  # those restored by a loose match
        self.spans: list[tuple[int, int]] = []  # where each replacement is in the output
        self.sources: list[tuple[int, int]] = []  # and where its run was in the text fed
        self.refused: list[Refusal] = []  # the matches left as written
        self.matched: list[Restore] = []  # the restore of each replacement, one for each of ``spans``
        # What each replacement wrote, one for each of ``spans``: whether a phone or a card went back as digits alone
        # (``rewrite.RestoreContext.given``, which marks those as given back). Never printed.
        self.written: list[str] = []
        self.parts = 0  # the replacements of a part of a person's fake alone (``Restore.part``)
        self._fed = 0  # characters of the text fed taken from the buffer so far: where ``buf[0]`` is in it

    def feed(self, chunk: str) -> str:
        self._buf += chunk
        return self._drain(final=False)

    def flush(self) -> str:
        return self._drain(final=True)

    def _drain(self, final: bool) -> str:
        buf = self._buf
        n = len(buf)
        out: list[str] = []
        shift = self._size  # where ``buf[i]`` is in the output, less ``i``: the replacements before it moved it
        i = 0
        starts, loose_first, root = self._starts, self._loose.first, self._trie.root
        admit = self._admit
        while i < n:
            ch = buf[i]
            # A character that starts an exact pattern alone, none of which goes on with the character after it (one
            # read already), starts no match: the walk ``_exact`` would make ends there, with nothing to hold back.
            if ch in starts and (ch in loose_first or "" in (node := root[ch]) or i + 1 == n or buf[i + 1] in node):
                hold, match, loose = self._match(buf, i, final, out)
                if hold:
                    break
                if match is not None:
                    end, restore = match
                    piece = self._put(buf[i:end], restore, loose, i + shift, self._fed + i)
                    out.append(piece)
                    shift += len(piece) - (end - i)
                    i = end
                    continue
            if admit is not None:
                admit(ch)
            out.append(ch)
            i += 1
        self._buf = buf[i:]
        self._fed += i
        self._read = (self._read + buf[max(0, i - TAIL) : i])[-TAIL:]
        self._size = i + shift
        emitted = "".join(out)
        if emitted:
            self._prev = emitted[-1]
        return emitted

    def _match(self, buf: str, i: int, final: bool, out: list[str]) -> tuple[bool, tuple[int, Restore] | None, bool]:
        """The match starting at ``buf[i]``: the longer of the exact and the loose one there in the text, the exact one
        on a tie, and whether it is the loose one. (True, None, False) while the text read so far cannot tell it."""
        ch = buf[i]
        hold, match = self._exact(buf, i, final, out) if ch in self._trie.first else (False, None)
        if hold:
            return True, None, False
        if ch in self._loose.first:
            glued = _glued_left(buf[i - _BEFORE : i] if i >= _BEFORE else (self._read + buf[:i])[-_BEFORE:])
            hold, found = self._loose.match(buf, i, final, glued)
            if hold:
                return True, None, False
            if found is not None and (match is None or found[0] > match[0]):
                return False, found, True
        return False, match, False

    def _put(self, run: str, restore: Restore, loose: bool, at: int, source: int) -> str:
        """What a match of ``restore`` on ``run`` (``at`` its place in the output, ``source`` in the text fed) is
        written as, recorded: the run as written where its pattern is refused (a loose run glued to a longer one too,
        ``_LooseTrie.match``), where a loose run holds a value of its pattern's (``Restore.known``) or ``admit_loose``
        refuses it, else its replacement, a loose one in the run's layout."""
        refused = restore.refused or (
            loose
            and (
                any(value in run for value in restore.known)
                or (self._admit_loose is not None and not self._admit_loose(run))
            )
        )
        piece = run if refused else fill_like(run, restore.replacement) if loose else restore.replacement
        if self._admit is not None:
            self._admit(piece)
        if refused:
            self.refused.append(Refusal(at, at + len(piece), restore.entity_id))
        else:
            self.restored.append(restore.entity_id)
            if loose:
                self.loose_ids.append(restore.entity_id)
            self.spans.append((at, at + len(piece)))
            self.sources.append((source, source + len(run)))
            self.matched.append(restore)
            self.written.append(piece)
            self.parts += restore.part
        return piece

    def _exact(self, buf: str, i: int, final: bool, out: list[str]) -> tuple[bool, tuple[int, Restore] | None]:
        """The exact match starting at ``buf[i]``: the longest pattern there, where it stands within word boundaries if
        its restore needs them. (True, None) while the text read so far cannot tell it (not ``final``), else (False,
        the match or None). ``out``: what this drain emitted before it."""
        n = len(buf)
        node = self._trie.root
        j = i
        best: tuple[int, Restore] | None = None
        while j < n and buf[j] in node:
            node = node[buf[j]]
            j += 1
            if "" in node:
                best = (j, node[""])
        if j == n and len(node) > (1 if "" in node else 0) and not final:
            return True, None  # the text so far is a prefix of a longer pattern
        if best is None:
            return False, None
        end, restore = best
        if end == n and restore.word and not final:
            return True, None  # cannot know yet whether a word character follows
        prev = out[-1][-1:] if out else self._prev
        left_ok = not restore.word or not prev or not _is_word_char(prev)
        left_ok = left_ok or ends_with_escape(self._read + buf[max(0, i - TAIL) : i])
        right_ok = not restore.word or end == n or not _is_word_char(buf[end])
        return False, best if left_ok and right_ok else None


def restore_text(
    text: str,
    restores: Iterable[Restore],
    *,
    _admit: Callable[[str], None] | None = None,
    tries: Tries | None = None,
) -> tuple[str, list[str]]:
    """Static restore of a complete text. Returns the text and the restored entity ids. ``tries``: the tries of
    ``restores`` made ahead (``Tries``), read where they are of that very list."""
    stream = StreamRehydrator(restores, _admit=_admit, tries=tries)
    out = stream.feed(text) + stream.flush()
    return out, stream.restored


def restore_checked(
    text: str,
    restores: Iterable[Restore],
    *,
    admit_loose: Callable[[str], bool] | None = None,
    tries: Tries | None = None,
) -> Restored:
    """Static restore of a complete text, with what ``restore_text`` leaves out: the entities restored by a loose
    match, where each replacement is, the matches left as written (a refused pattern's, a loose run glued to a longer
    one or that ``admit_loose`` refuses) and how many replacements put back a part alone (``Restore.part``).
    ``restore_text(text, restores)`` is its ``text`` and ``ids``. ``tries`` as ``restore_text``'s."""
    stream = StreamRehydrator(restores, admit_loose=admit_loose, tries=tries)
    out = stream.feed(text) + stream.flush()
    return Restored(out, stream.restored, stream.loose_ids, stream.spans, stream.refused, stream.sources, stream.parts)


@dataclass(frozen=True, slots=True)
class Found:
    """A surrogate found by :class:`Annotator`: where it is in the text, and where its original lands; and the run as
    the text writes it (``text[start:end]``): a loose match's (``Restore.loose``) is the fake regrouped, where its value
    is laid out (``fill_like(run, restore.replacement)``), an exact one's its pattern."""

    start: int  # in the text searched
    end: int
    restored_start: int  # in the restored text
    restored_end: int
    restore: Restore
    run: str


class Annotator:
    """Static restore that also reports where each surrogate was (for the dashboard).

    Same matching rules as :class:`StreamRehydrator`, a refused pattern left as written and reported nowhere:
    ``annotate(t)[0] == restore_text(t, r)[0]``. Loose patterns too (a conversation's restores hold them, plan 2's Task
    9a): restores that hold one are read by the stream itself, whose rules (separators, glued runs, the values a run may
    hold) they follow so, and each match it put back is found where it took the run from (``StreamRehydrator.sources``);
    those of exact patterns alone by the trie, without the stream's work for each character.
    """

    def __init__(self, restores: Iterable[Restore]) -> None:
        restores = list(restores)  # read twice
        self._restores = restores
        self._loose = any(r.loose for r in restores)
        self._trie = _Trie(restores)

    @property
    def loose(self) -> bool:
        """Whether its restores hold a loose pattern (each text then read by a stream)."""
        return self._loose

    def annotate(self, text: str) -> tuple[str, list[Found]]:
        if self._loose:
            return self._streamed(text)
        root, first = self._trie.root, self._trie.first
        out: list[str] = []
        found: list[Found] = []
        size = 0  # length of the restored text so far
        i = last = 0  # ``text[last:i]`` is copied as is
        n = len(text)
        while i < n:
            if text[i] not in first:
                i += 1
                continue
            node, j, best = root, i, None
            while j < n and text[j] in node:
                node = node[text[j]]
                j += 1
                if "" in node:
                    best = (j, node[""])
            if best is not None:
                end, restore = best
                prev = text[i - 1] if last < i else (out[-1][-1:] if out else "")
                left_ok = not restore.word or not prev or not _is_word_char(prev)
                left_ok = left_ok or ends_with_escape(text[max(0, i - TAIL) : i])
                right_ok = not restore.word or end == n or not _is_word_char(text[end])
                if left_ok and right_ok:
                    if restore.refused:
                        i = end  # left as written, as the stream leaves it
                        continue
                    if last < i:
                        out.append(text[last:i])
                        size += i - last
                    found.append(Found(i, end, size, size + len(restore.replacement), restore, text[i:end]))
                    out.append(restore.replacement)
                    size += len(restore.replacement)
                    i = last = end
                    continue
            i += 1
        out.append(text[last:])
        return "".join(out), found

    def _streamed(self, text: str) -> tuple[str, list[Found]]:
        """``annotate``'s for restores that hold a loose pattern: ``text`` restored by a stream fed it whole, each of
        its replacements found where its run was (``sources``) and where it lands (``spans``)."""
        stream = StreamRehydrator(self._restores)
        restored = stream.feed(text) + stream.flush()
        found = [
            Found(start, end, at, until, restore, text[start:end])
            for (start, end), (at, until), restore in zip(stream.sources, stream.spans, stream.matched, strict=True)
        ]
        return restored, found
