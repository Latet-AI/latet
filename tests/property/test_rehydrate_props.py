import json
from dataclasses import replace
from itertools import pairwise

from hypothesis import given
from hypothesis import strategies as st

from latet.engine.detectors.pii import PiiDetector
from latet.engine.detectors.structural import AssignmentDetector
from latet.engine.loose import SPAN_TIMES, loose_key
from latet.engine.masker import Masker
from latet.engine.rehydrate import Annotator, Restore, StreamRehydrator, restore_checked, restore_text, restores_for
from latet.engine.surrogates.layout import fill_like
from latet.engine.types import EntityClass
from latet.engine.vault import Vault

from ..conftest import ROOT_KEY

filler = st.text(alphabet=st.characters(codec="utf-8", exclude_categories=["Cs"]), max_size=40)
token = st.text(alphabet="ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789", min_size=10, max_size=30)


def _entities(values):
    vault = Vault(ROOT_KEY)
    kinds = ["ASSIGNED_SECRET", "PASSWORD", "PERSON", "EMAIL"]
    out = []
    for i, v in enumerate(values):
        etype = kinds[i % len(kinds)]
        if etype == "EMAIL":
            v = f"{v[:8].lower()}@acme.it"
        if etype == "PERSON":
            v = f"{v[:5].title()} {v[5:10].title()}"
        eclass = EntityClass.SECRET if etype in ("ASSIGNED_SECRET", "PASSWORD") else EntityClass.PII
        out.append(vault.intern(etype, eclass, v))
    return out


@st.composite
def stream_case(draw):
    values = draw(st.lists(token, min_size=1, max_size=5, unique=True))
    entities = _entities(values)
    parts = []
    for _ in range(draw(st.integers(1, 8))):
        parts.append(draw(filler))
        parts.append(draw(st.sampled_from(entities)).surrogate)
    parts.append(draw(filler))
    text = "".join(parts)
    cuts = sorted(draw(st.lists(st.integers(0, len(text)), max_size=12)))
    return entities, text, cuts


def _chunks(text, cuts):
    out, prev = [], 0
    for c in [*cuts, len(text)]:
        out.append(text[prev:c])
        prev = c
    return out


@given(stream_case(), st.booleans())
def test_streaming_equals_static_for_any_split(case, json_mode):
    entities, text, cuts = case
    if json_mode:
        text = json.dumps(text)[1:-1]
    restores = restores_for(entities, json_mode=json_mode)
    static, _ = restore_text(text, restores)
    stream = StreamRehydrator(restores)
    streamed = "".join(stream.feed(c) for c in _chunks(text, cuts)) + stream.flush()
    assert streamed == static
    if json_mode:
        json.loads(f'"{streamed}"')  # restored JSON string content stays valid


@given(stream_case(), st.booleans())
def test_annotator_matches_static_restore_and_locates_every_surrogate(case, json_mode):
    entities, text, _ = case
    if json_mode:
        text = json.dumps(text)[1:-1]
    restores = restores_for(entities, json_mode=json_mode)
    static, ids = restore_text(text, restores)
    restored, found = Annotator(restores).annotate(text)
    assert restored == static
    assert [f.restore.entity_id for f in found] == ids
    for f in found:
        assert text[f.start : f.end] == f.restore.pattern
        assert restored[f.restored_start : f.restored_end] == f.restore.replacement


# The separators of a loose match (``loose.is_separator``), and text around it that may glue to it or break it.
SEPARATORS = [" ", "-", ".", "/", "(", ")", "\N{NO-BREAK SPACE}", "\N{THIN SPACE}", "\N{EN DASH}"]
near = st.one_of(filler, st.text(alphabet=[*SEPARATORS, "\n", ",", "9", "0", "a", "B"], max_size=6))


@st.composite
def regrouped(draw, key):
    """``key`` as a model may write it: cut into groups, one or two separators between two, its letters in any case."""
    cuts = sorted(draw(st.sets(st.integers(1, len(key) - 1), max_size=len(key) - 1)))
    groups = [key[a:b] for a, b in pairwise([0, *cuts, len(key)])]
    out = groups[0]
    for group in groups[1:]:
        out += "".join(draw(st.lists(st.sampled_from(SEPARATORS), min_size=1, max_size=2))) + group
    return "".join(c.upper() if draw(st.booleans()) else c for c in out)


@st.composite
def loose_case(draw):
    keys = draw(
        st.lists(st.text(alphabet="0123456789ab", min_size=8, max_size=14), min_size=1, max_size=3, unique=True)
    )
    restores = []
    for n, key in enumerate(keys):
        value = draw(st.text(alphabet="0123456789cd", min_size=len(key), max_size=len(key)))
        restores.append(Restore(key, value, f"e{n}", False, loose=True, refused=draw(st.booleans())))
        if draw(st.booleans()):  # the fake as it was written too: an exact pattern
            restores.append(Restore(f"{key[:3]} {key[3:]}", f"[{value}]", f"x{n}", draw(st.booleans())))
    parts = []
    for _ in range(draw(st.integers(1, 6))):
        parts.append(draw(near))
        key = draw(st.sampled_from(keys))
        parts.append(draw(st.one_of(regrouped(key), st.just(f"{key[:3]} {key[3:]}"))))
    parts.append(draw(near))
    text = "".join(parts)
    cuts = sorted(draw(st.lists(st.integers(0, len(text)), max_size=12)))
    admit = draw(st.sampled_from([None, lambda run: "-" not in run]))
    return restores, text, cuts, admit


@given(loose_case())
def test_loose_streaming_equals_static_for_any_split_and_holds_back_little(case):
    restores, text, cuts, admit = case
    static = restore_checked(text, restores, admit_loose=admit)
    stream = StreamRehydrator(restores, admit_loose=admit)
    bound = SPAN_TIMES * max(len(loose_key(r.pattern)) for r in restores if r.loose)
    streamed = ""
    for chunk in _chunks(text, cuts):
        streamed += stream.feed(chunk)
        assert len(stream._buf) <= bound  # held back past the last character emitted
    streamed += stream.flush()
    assert streamed == static.text
    assert stream.restored == static.ids and stream.loose_ids == static.loose_ids
    assert stream.spans == static.spans and stream.refused == static.refused
    for start, end in static.spans:
        assert 0 <= start < end <= len(static.text)


@given(loose_case(), st.data())
def test_annotator_matches_static_restore_with_loose_patterns(case, data):
    """The fellow's B1: the recorder's ``Annotator`` restores loose patterns as the stream does (a conversation's
    restores hold them, plan 2's Task 9a), a run that holds one of a pattern's values (``Restore.known``) left as
    written by both; each ``Found`` carries its run as written."""
    restores, text, _, _ = case
    restores = [
        replace(r, known=(data.draw(st.text(alphabet="0123456789ab -", min_size=4, max_size=6)),))
        if r.loose and data.draw(st.booleans())
        else r
        for r in restores
    ]
    static, ids = restore_text(text, restores)
    restored, found = Annotator(restores).annotate(text)
    assert restored == static
    assert [f.restore.entity_id for f in found] == ids
    for f in found:
        assert text[f.start : f.end] == f.run
        laid = fill_like(f.run, f.restore.replacement) if f.restore.loose else f.restore.replacement
        assert restored[f.restored_start : f.restored_end] == laid


@st.composite
def env_file(draw):
    keys = draw(
        st.lists(
            st.sampled_from(["API_KEY", "DB_PASSWORD", "SECRET_TOKEN", "CLIENT_SECRET"]),
            min_size=1,
            max_size=4,
            unique=True,
        )
    )
    lines = [f"{k}={draw(token)}" for k in keys]
    if draw(st.booleans()):
        lines.append(f"OWNER={draw(token)[:6].lower()}.x@acme.it")
    lines.insert(draw(st.integers(0, len(lines))), "# comment " + draw(filler).replace("\n", " "))
    return "\n".join(lines) + "\n"


@given(env_file())
def test_mask_then_restore_round_trips_and_hides_values(text):
    vault = Vault(ROOT_KEY)
    masker = Masker(vault, [AssignmentDetector(), PiiDetector()])
    masked = masker.mask(text)
    for r in masked.replacements:
        assert r.original not in masked.text or r.original in r.replacement
    restored, _ = restore_text(masked.text, restores_for(vault.entities()))
    assert restored == text
    assert masker.mask(text).text == masked.text  # deterministic: byte-stable across turns
