"""Builds the lists a fake person's name is drawn from (``src/latet/engine/surrogates/data/name_lists.py``) from public
sources, and writes what it did to ``scripts/name_lists/build.json``.

Sources (their licences and attribution: ``src/latet/engine/surrogates/data/README.md``):

- Italian first names, with their sex, and surnames: a Wikidata query (CC0) of the people of Italian citizenship born
  from 1930, the queries and their results kept in ``scripts/name_lists/`` (``--refresh-wikidata`` asks again);
- English first names: the US Social Security Administration's baby names (``names.zip``, CC0), births 1950 to 2005;
- English surnames: the US Census Bureau's 2010 surnames (``names.zip``, public domain), kept as they are;
- the frequency filter: the 30,000 most frequent words of English, Italian, German, French and Spanish from
  ``wordfreq`` (its data CC BY-SA 4.0), read at build time only: nothing of it is written anywhere;
- the dictionary check of the surnames: every written form of the nouns and adjectives of the five languages in
  Wikidata's lexemes (CC0, ``scripts/name_lists/wikidata_lexemes.rq``; ``--refresh-lexemes`` asks again), kept outside
  the repository; the surnames it leaves out are written to ``scripts/name_lists/dictionary_surnames.csv``.

A name is left out when it is, casefolded or without its accents, one of those frequent words (German's nouns among
them: wordfreq reads every word in small letters, so `Koch` and `Bauer` are out), a month or a weekday of the five
languages, a common technical word, an ordinary word (``names.ORDINARY_WORDS``) or a word of Latet's other lists
(towns, companies, street words). A surname is left out too when it is a noun or an adjective of one of the five
languages, in any of its forms (`Scapolo`, `Colombi`, `Joiner`, `Pfau`, `Palomo`: Ruling P2-9, so that no part of a
fake drawn now is an ordinary word), or one of ``REVIEWED``, the words review found that the lexemes lack. The build
reads the lexemes where they are in ``--sources`` (``wikidata/lexemes.csv``), and writes what they left out; without
them it reads ``dictionary_surnames.csv`` as committed.

The size of the lists is the largest of ``SIZES`` at which ordinary replies in five languages
(``tests/data/name_part_corpus.jsonl``), checked without `shown` against a vault of 10,000 people drawn from the lists,
have a `name-part` place in at most 5% of them (design revision item 14; ``--size`` takes one instead).

The two downloads are kept outside the repository, in ``--sources`` (by default ``~/latet-name-sources``):
``ssa/names.zip`` from https://www.ssa.gov/oact/babynames/names.zip and ``census/names.zip`` from
https://www2.census.gov/topics/genealogy/2010surnames/names.zip. Their SHA-256 is checked: a new release of either is
refused unless ``--accept-new-sources``, as is a wordfreq other than ``WORDFREQ_VERSION``.

Run: ``uv run --frozen --with wordfreq==3.1.1 python scripts/build_name_lists.py``
"""

from __future__ import annotations

import argparse
import csv
import datetime
import functools
import hashlib
import io
import json
import re
import subprocess
import sys
import unicodedata
import zipfile
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "scripts" / "name_lists"
OUTPUT = ROOT / "src" / "latet" / "engine" / "surrogates" / "data" / "name_lists.py"
RECORD = HERE / "build.json"
CORPUS = ROOT / "tests" / "data" / "name_part_corpus.jsonl"
SOURCES = Path.home() / "latet-name-sources"

WIKIDATA = "https://qlever.dev/api/wikidata"  # Wikidata's own endpoint stops these queries at its 60 s limit
WIKIDATA_GIVEN = HERE / "wikidata_italian_given"
WIKIDATA_FAMILY = HERE / "wikidata_italian_family"
LEXEMES_QUERY = HERE / "wikidata_lexemes.rq"
DICTIONARY = HERE / "dictionary_surnames.csv"
SURNAMES = ("italian_last", "english_last")  # the lists the dictionary check reads (first names: not Ruling P2-9's)
# Words that are surnames of the sources and Italian nouns or adjectives, which Wikidata's lexemes lack (found by
# review, 2026-12-10, and in samples of the lists after the lexemes): a goldsmith, an apothecary, a swineherd, Saxon, a
# straw mattress, a willow, silversmiths.
REVIEWED = {
    "orefice": "it",
    "speziale": "it",
    "porcaro": "it",
    "sassone": "it",
    "saccone": "it",
    "salce": "it",
    "argentiere": "it",
    "argentieri": "it",
}
SSA_URL = "https://www.ssa.gov/oact/babynames/names.zip"
CENSUS_URL = "https://www2.census.gov/topics/genealogy/2010surnames/names.zip"
SSA_SHA256 = "cd78e975ed7bb358e018dd62fbe14ced89295e9581c49172ca4eedcb011b3724"  # births to 2025, published 2026
CENSUS_SHA256 = "117c41cb4668727b7627b2845b6df3f83eb2a22a1813f42c0ff4bdcab86de135"
SSA_YEARS = range(1950, 2006)  # the births of the adults a text names
ONE_SEX = 0.9  # an English first name is of the sex of at least this share of its births, or left out
FEWEST = 2  # people of Wikidata who bear an Italian name, at least

LANGUAGES = ("en", "it", "de", "fr", "es")
TOP = 30_000
# The wordfreq the lists were built with (``build.json``'s filter): another is refused unless ``--accept-new-sources``,
# as a download of another SHA-256 is, since its words give other lists from the same committed inputs.
WORDFREQ_VERSION = "3.1.1"
LISTS = ("italian_first", "italian_last", "english_first", "english_last")
SIZES = (50, 100, 150, 200, 300, 400, 500, 750, 1000, 1500, 2000, 3000, 4000, 6000, 8000, 10_000)
CEILING = 0.05
PEOPLE = 10_000
KEY = b"\x07" * 32  # the tests' root key (tests/conftest.py), so that the measure is the corpus test's

# Months and weekdays of the five languages, and common technical words, some of which are names too (`Julia`,
# `Ruby`, `Alexa`): never a name of the lists. Casefolded.
MONTHS = frozenset(
    """january february march april may june july august september october november december
    gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre
    januar februar märz april mai juni juli august september oktober november dezember jänner
    janvier février mars avril mai juin juillet août septembre octobre novembre décembre
    enero febrero marzo abril mayo junio julio agosto septiembre setiembre octubre noviembre diciembre""".split()  # noqa: SIM905
)
WEEKDAYS = frozenset(
    """monday tuesday wednesday thursday friday saturday sunday
    lunedì martedì mercoledì giovedì venerdì sabato domenica
    montag dienstag mittwoch donnerstag freitag samstag sonnabend sonntag
    lundi mardi mercredi jeudi vendredi samedi dimanche
    lunes martes miércoles jueves viernes sábado domingo""".split()  # noqa: SIM905
)
TECHNICAL = frozenset(
    """admin alexa android angular ansible apache api array azure bash boolean chrome claude cloud cobol copilot cortana
    debian debug delphi django docker dotnet eclipse elastic electron ember excel fedora firefox flask flutter fortran
    gemini gentoo github gitlab golang gradle grafana haskell heroku http https java javascript jenkins jira json julia
    jupyter kafka kali kotlin kubernetes laravel latet linux llama lua maven mint mistral mongo mysql nano nginx node
    oracle outlook pandas pascal perl php postgres prolog python rails react redis ruby rust safari scala siri slack
    solaris spark spring sql swift tomcat ubuntu unity unix vercel vim vue windows xcode yaml zoom""".split()  # noqa: SIM905
)


def folded(word: str) -> str:
    """``word`` as the guard reads it: NFC, casefolded."""
    return unicodedata.normalize("NFC", word).casefold()


def bare(word: str) -> str:
    """``word`` casefolded, its accents taken out: `garcía` and `garcia` alike."""
    return "".join(c for c in unicodedata.normalize("NFKD", word.casefold()) if not unicodedata.combining(c))


def digest(names: Iterable[str]) -> str:
    """The SHA-256 of ``names``, one a line, as ``build.json`` records each list's."""
    return hashlib.sha256("\n".join(names).encode()).hexdigest()


# --------------------------------------------------------------------------- sources


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _checked(path: Path, expected: str, url: str, accept: bool) -> str:
    if not path.is_file():
        raise SystemExit(f"missing {path}: download {url} there")
    found = _sha256(path)
    if found != expected and not accept:
        raise SystemExit(f"{path} is not the file this build was made from (SHA-256 {found}): --accept-new-sources")
    return found


def _asked(query: Path) -> str:
    """The answer of Wikidata's data (``WIKIDATA``) to ``query``, as CSV."""
    return subprocess.run(
        [
            "curl",
            "-sS",
            "--fail",
            "--max-time",
            "900",
            "-A",
            "latet-name-lists-build/1.0",
            "-H",
            "Accept: text/csv",
            "--data-urlencode",
            f"query@{query}",
            WIKIDATA,
        ],
        check=True,
        capture_output=True,
    ).stdout.decode("utf-8")


def _write_sorted(answer: str, path: Path) -> None:
    rows = list(csv.reader(io.StringIO(answer)))
    header, body = rows[0], sorted(rows[1:])
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(body)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(out.getvalue(), encoding="utf-8", newline="\n")


def refresh_wikidata() -> None:
    """Asks Wikidata again and writes each query's result beside it, sorted, so that the build is repeatable."""
    for stem in (WIKIDATA_GIVEN, WIKIDATA_FAMILY):
        _write_sorted(_asked(stem.with_suffix(".rq")), stem.with_suffix(".csv"))


def dictionary_words(path: Path) -> dict[str, set[str]]:
    """The written forms of the lexemes' nouns and adjectives (``LEXEMES_QUERY``'s answer at ``path``), casefolded and
    without accents too, each with the languages it is a word of."""
    words: dict[str, set[str]] = {}
    with path.open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            for form in (folded(row["written"]), bare(row["written"])):
                words.setdefault(form, set()).add(row["language"])
    return words


def dictionary_surnames(
    candidates: dict[str, list[tuple[str, str, int]]], words: dict[str, set[str]]
) -> list[tuple[str, str, str]]:
    """The surnames of ``candidates`` that are a word of ``words`` or of ``REVIEWED``, each as (name, list, why):
    `lexeme` and its languages, or `review` and its language. Sorted."""
    out = []
    for key in SURNAMES:
        for name, _, _ in candidates[key]:
            languages = words.get(folded(name), set()) | words.get(bare(name), set())
            if languages:
                out.append((name, key, "lexeme " + " ".join(sorted(languages))))
            elif bare(name) in REVIEWED:
                out.append((name, key, f"review {REVIEWED[bare(name)]}"))
    return sorted(out)


def write_dictionary(removed: Sequence[tuple[str, str, str]]) -> None:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(("name", "list", "why"))
    writer.writerows(removed)
    DICTIONARY.write_text(out.getvalue(), encoding="utf-8", newline="\n")


def read_dictionary(path: Path = DICTIONARY) -> list[tuple[str, str, str]]:
    """The surnames the dictionary check left out, as committed: (name, list, why)."""
    with path.open(encoding="utf-8", newline="") as file:
        return [(row["name"], row["list"], row["why"]) for row in csv.DictReader(file)]


# One word, a capital and two small letters or more, of ASCII: a name of the lists is written in a fake e-mail address
# and a user name too, where `mercédesz.romaniello@` would not be what people write (`Nicolò` is left out with it).
_NAME = re.compile(r"[A-Z][a-z]{2,}")


def italian(stem: Path, sexed: bool) -> list[tuple[str, str, int]]:
    """Wikidata's Italian names, (name, sex, people), most borne first: one word of ASCII letters (``_NAME``), borne by
    ``FEWEST`` people or more; a first name male or female (the unisex ones left out), of the sex most of its bearers'
    name item says."""
    best: dict[str, tuple[str, int]] = {}
    with stem.with_suffix(".csv").open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            name, count = unicodedata.normalize("NFC", row["name"]), int(row["people"])
            sex = row.get("sex", "")
            if not _NAME.fullmatch(name) or count < FEWEST or (sexed and sex not in ("M", "F")):
                continue
            if name not in best or best[name][1] < count:
                best[name] = (sex, count)
    return sorted(((name, sex, count) for name, (sex, count) in best.items()), key=lambda r: (-r[2], r[0]))


def english_first(path: Path) -> list[tuple[str, str, int]]:
    """The SSA's first names of the births of ``SSA_YEARS``, (name, sex, births), most given first: each of the sex of
    ``ONE_SEX`` of its births or more (the others left out)."""
    births: Counter[tuple[str, str]] = Counter()
    with zipfile.ZipFile(path) as archive:
        for year in SSA_YEARS:
            for line in archive.read(f"yob{year}.txt").decode("ascii").splitlines():
                name, sex, count = line.split(",")
                births[name, sex] += int(count)
    total: Counter[str] = Counter()
    for (name, _), count in births.items():
        total[name] += count
    out = []
    for name, count in total.items():
        sex = "F" if births[name, "F"] >= ONE_SEX * count else "M" if births[name, "M"] >= ONE_SEX * count else ""
        if sex and _NAME.fullmatch(name):
            out.append((name, sex, count))
    return sorted(out, key=lambda r: (-r[2], r[0]))


def english_last(path: Path) -> list[tuple[str, str, int]]:
    """The Census Bureau's 2010 surnames, (name, "", people), most borne first, written as names are: `Smith`,
    `McCoy`. One whose apostrophe the Census took out (`OBRIEN`, an `O` before another surname of the file) is left out,
    no way being sure of it."""
    with zipfile.ZipFile(path) as archive:
        rows = list(csv.DictReader(io.StringIO(archive.read("Names_2010Census.csv").decode("ascii"))))
    upper = {row["name"] for row in rows}
    out = []
    for row in rows:
        name = row["name"]
        if not name.isalpha() or len(name) < 3 or (name.startswith("O") and name[1:] in upper):
            continue
        written = "Mc" + name[2:].capitalize() if name.startswith("MC") and len(name) > 3 else name.capitalize()
        out.append((written, "", int(row["count"])))
    return sorted(out, key=lambda r: (-r[2], r[0]))


# --------------------------------------------------------------------------- filter


def wordfreq_checked(found: str, accept: bool) -> str:
    """``found``, the version of wordfreq read, where it is ``WORDFREQ_VERSION`` or ``accept``
    (``--accept-new-sources``) says to take another; else the build stops."""
    if found != WORDFREQ_VERSION and not accept:
        raise SystemExit(
            f"wordfreq {found} is not the {WORDFREQ_VERSION} this build was made with: --accept-new-sources"
        )
    return found


def frequent_words(accept: bool = False) -> tuple[frozenset[str], str]:
    """The ``TOP`` most frequent words of each of ``LANGUAGES`` (wordfreq's), casefolded and without accents too, and
    the version of wordfreq read (``wordfreq_checked``): in memory only."""
    try:
        import wordfreq  # pyright: ignore[reportMissingImports]  # a build tool: `uv run --with wordfreq==...`
    except ImportError as error:
        raise SystemExit(
            f"run with `uv run --frozen --with wordfreq=={WORDFREQ_VERSION} python scripts/build_name_lists.py`"
        ) from error
    from importlib.metadata import version

    found = wordfreq_checked(version("wordfreq"), accept)
    words: set[str] = set()
    for language in LANGUAGES:
        for word in wordfreq.top_n_list(language, TOP, wordlist="best"):
            words.add(folded(word))
            words.add(bare(word))
    return frozenset(words), found


def other_words() -> frozenset[str]:
    """Latet's other lists and the ordinary words, casefolded: no name of the lists is one of them."""
    from latet.engine.surrogates.data import names

    lists = (
        *(*names.CITIES, *names.COMPANIES, *names.ITALIAN_TOWN_WORDS, *names.ITALIAN_TOWN_PARTS),
        *(*names.ENGLISH_TOWN_PARTS, *names.STREET_TYPES, *names.STREET_PARTICLES, *names.ADDRESS_WORDS),
        *names.ORDINARY_WORDS,
    )
    return frozenset(folded(word) for word in lists)


@functools.cache
def closed() -> frozenset[str]:
    """The months, weekdays and technical words, casefolded and without accents."""
    return frozenset({*MONTHS, *WEEKDAYS, *TECHNICAL, *(bare(w) for w in (*MONTHS, *WEEKDAYS, *TECHNICAL))})


def kept(name: str, frequent: frozenset[str], others: frozenset[str]) -> bool:
    """Whether ``name`` may be a name of the lists: none of the frequent words, the closed lists or Latet's others."""
    shut = closed()
    return not any(form in frequent or form in shut or form in others for form in (folded(name), bare(name)))


# --------------------------------------------------------------------------- size


def chosen(candidates: dict[str, list[tuple[str, str, int]]], size: int) -> dict[str, tuple[str, ...]]:
    """The lists of ``size`` names each (fewer where a source has fewer), the most borne first; first names half male,
    half female. Each list sorted."""
    out = {}
    for key, rows in candidates.items():
        if key.endswith("_first"):
            male = [name for name, sex, _ in rows if sex == "M"][: (size + 1) // 2]
            female = [name for name, sex, _ in rows if sex == "F"][: size // 2]
            names = male + female
        else:
            names = [name for name, _, _ in rows][:size]
        out[key] = tuple(sorted(set(names)))
    return out


_SYLLABLES = ("ba", "ze", "ko", "mi", "tu", "re", "lo", "va", "di", "ne", "pu", "sa", "fo", "gi", "le", "ru")


def _word(index: int, ending: str) -> str:
    syllables = []
    for _ in range(3):
        syllables.append(_SYLLABLES[index % 16])
        index //= 16
    return ("".join(syllables) + ending).capitalize()


def people(count: int) -> list[str]:
    """The people of the corpus test's vault (``tests/unit/test_name_part_corpus.py``), the same names."""
    return [
        f"{_word(i % 4096, 'q' + 'xyz'[i // 4096])} {_word(i * 7 + 3, 'o' if i % 2 else 'son')}" for i in range(count)
    ]


def measure(lists: dict[str, tuple[str, ...]], replies: Sequence[dict[str, str]]) -> tuple[float, dict[str, int]]:
    """The share of ``replies`` with a `name-part` place, checked without `shown` against a vault of ``PEOPLE`` people
    whose fakes are drawn from ``lists``, and how many of each language: the corpus test's measure."""
    from latet.engine.guard import leftovers
    from latet.engine.rehydrate import Restored
    from latet.engine.surrogates import generators
    from latet.engine.types import EntityClass
    from latet.engine.vault import Vault

    names = ("ITALIAN", "ENGLISH", "FIRST_NAMES", "LAST_NAMES", "_ITALIAN_KNOWN", "_ENGLISH_KNOWN")
    saved = {name: getattr(generators, name) for name in names}
    italian_names = replace(generators.ITALIAN, first=lists["italian_first"], last=lists["italian_last"])
    english_names = replace(generators.ENGLISH, first=lists["english_first"], last=lists["english_last"])
    try:
        generators.ITALIAN, generators.ENGLISH = italian_names, english_names
        generators.FIRST_NAMES = italian_names.first + english_names.first
        generators.LAST_NAMES = italian_names.last + english_names.last
        generators._ITALIAN_KNOWN, generators._ENGLISH_KNOWN = italian_names.known(), english_names.known()
        generators._UNLIKE_LAST.clear()
        generators._INDEXES.clear()
        vault = Vault(KEY)
        for person in people(PEOPLE):
            vault.intern("PERSON", EntityClass.NER, person)
        flagged: Counter[str] = Counter()
        for reply in replies:
            text = reply["text"]
            found = leftovers(Restored(text, [], [], [], []), vault=vault, scope=[], shown_clear=None, entities={})
            if any(place.reason == "name-part" for place in found):
                flagged[reply["language"]] += 1
    finally:
        for name, value in saved.items():
            setattr(generators, name, value)
        generators._UNLIKE_LAST.clear()
        generators._INDEXES.clear()
    return sum(flagged.values()) / len(replies), dict(sorted(flagged.items()))


# --------------------------------------------------------------------------- output


def _sexes(rows: Sequence[tuple[str, str, int]], names: Sequence[str]) -> dict[str, int]:
    """How many of ``names`` are of each sex, as ``rows`` give it."""
    taken = set(names)
    return dict(sorted(Counter(sex for name, sex, _ in rows if name in taken).items()))


def render(lists: dict[str, tuple[str, ...]]) -> str:
    out = [
        '"""The names a fake person' + "'" + "s name is drawn from, Italian and English, generated by",
        "`scripts/build_name_lists.py` from public sources (`README.md` beside this file): do not edit",
        "by hand. None is among the 30,000 most frequent words of English, Italian, German, French or",
        "Spanish, a month, a weekday, a common technical word or an ordinary word",
        "(``names.ORDINARY_WORDS``), and no surname is a noun or an adjective of one of them",
        '(`scripts/name_lists/dictionary_surnames.csv`)."""',
    ]
    for key in LISTS:
        out += ["", f"{key.upper()}_NAMES: tuple[str, ...] = ("]
        line: list[str] = []
        for name in lists[key]:
            if line and len(_row([*line, name])) > 120:
                out.append(_row(line))
                line = []
            line.append(name)
        if line:
            out.append(_row(line))
        out.append(")")
    return "\n".join(out) + "\n"


def _row(names: Sequence[str]) -> str:
    """A line of a list in ``name_lists.py``: `*("A", "B"),`, or `"A",` for one name (`*("A")` would be its letters)."""
    quoted = ", ".join(f'"{name}"' for name in names)
    return f"    *({quoted})," if len(names) > 1 else f"    {quoted},"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--sources", type=Path, default=SOURCES, help="where the two downloads are")
    parser.add_argument("--refresh-wikidata", action="store_true", help="ask Wikidata again first")
    parser.add_argument("--refresh-lexemes", action="store_true", help="ask Wikidata's lexemes again first")
    parser.add_argument("--accept-new-sources", action="store_true", help="take downloads of another SHA-256")
    parser.add_argument("--size", type=int, help="this size, not the measured one")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT / "src"))

    if args.refresh_wikidata:
        refresh_wikidata()
    ssa = args.sources / "ssa" / "names.zip"
    census = args.sources / "census" / "names.zip"
    hashes = {
        "ssa": _checked(ssa, SSA_SHA256, SSA_URL, args.accept_new_sources),
        "census": _checked(census, CENSUS_SHA256, CENSUS_URL, args.accept_new_sources),
        "wikidata_given": _sha256(WIKIDATA_GIVEN.with_suffix(".csv")),
        "wikidata_family": _sha256(WIKIDATA_FAMILY.with_suffix(".csv")),
    }
    frequent, wordfreq_version = frequent_words(args.accept_new_sources)
    others = other_words()
    sources = {
        "italian_first": italian(WIKIDATA_GIVEN, sexed=True),
        "italian_last": italian(WIKIDATA_FAMILY, sexed=False),
        "english_first": english_first(ssa),
        "english_last": english_last(census),
    }
    filtered = {key: [row for row in rows if kept(row[0], frequent, others)] for key, rows in sources.items()}
    lexemes = args.sources / "wikidata" / "lexemes.csv"
    if args.refresh_lexemes:
        _write_sorted(_asked(LEXEMES_QUERY), lexemes)
    if lexemes.is_file():  # the check made again, and what it left out written
        hashes["wikidata_lexemes"] = _sha256(lexemes)
        removed = dictionary_surnames(filtered, dictionary_words(lexemes))
        write_dictionary(removed)
    else:  # what it left out, as committed
        print(f"no {lexemes}: the surnames left out are read from {DICTIONARY.relative_to(ROOT)}")
        removed = read_dictionary()
    out = {(key, name) for name, key, _ in removed}
    candidates = {key: [row for row in rows if (key, row[0]) not in out] for key, rows in filtered.items()}
    for key, rows in candidates.items():
        counts = f"{len(sources[key]):,} names, {len(filtered[key]):,} after the filter"
        print(f"{key}: {counts}, {len(rows):,} after the dictionary")

    replies = [json.loads(line) for line in CORPUS.read_text(encoding="utf-8").splitlines() if line.strip()]
    curve = []
    sizes = (args.size,) if args.size else SIZES
    for size in sizes:
        lists = chosen(candidates, size)
        share, flagged = measure(lists, replies)
        counts = {key: len(names) for key, names in lists.items()}
        curve.append({"size": size, "lists": counts, "share": round(share, 4), "flagged": flagged})
        print(f"size {size:>5}: {counts}, {share:.1%} of replies with a name-part place {flagged}")
    meeting = [point["size"] for point in curve if point["share"] <= CEILING]
    size = max(meeting) if meeting else min(sizes)
    lists = chosen(candidates, size)

    record = {
        "built": datetime.date.today().isoformat(),
        "sources": {
            "wikidata_given": {"file": "scripts/name_lists/wikidata_italian_given.csv", "endpoint": WIKIDATA},
            "wikidata_family": {"file": "scripts/name_lists/wikidata_italian_family.csv", "endpoint": WIKIDATA},
            "ssa": {"url": SSA_URL, "years": [SSA_YEARS.start, SSA_YEARS.stop - 1], "one_sex": ONE_SEX},
            "census": {"url": CENSUS_URL},
        },
        "sha256": hashes,
        "filter": {
            "source": f"wordfreq {wordfreq_version}",
            "wordlist": "best",
            "languages": list(LANGUAGES),
            "top": TOP,
            "forms": ["casefolded", "casefolded without accents"],
            "also": ["months", "weekdays", "technical words", "ordinary words", "Latet's other lists"],
        },
        "dictionary": {
            "source": "Wikidata lexemes: nouns and adjectives of en, it, de, fr, es, every written form",
            "query": "scripts/name_lists/wikidata_lexemes.rq",
            "lists": list(SURNAMES),
            "removed": dict(Counter(key for _, key, _ in removed)),
            "reviewed": sorted(REVIEWED),
            "file": "scripts/name_lists/dictionary_surnames.csv",
        },
        "filtered": {key: len(rows) for key, rows in filtered.items()},
        "candidates": {key: len(rows) for key, rows in candidates.items()},
        "ceiling": CEILING,
        "people": PEOPLE,
        "curve": curve,
        "size": size,
        "met": bool(meeting),
        "lists": {
            key: {
                "count": len(names),
                "sha256": digest(names),
                "frequent": sum(1 for name in names if not kept(name, frequent, others)),
                **({"sex": _sexes(candidates[key], names)} if key.endswith("_first") else {}),
            }
            for key, names in lists.items()
        },
    }
    OUTPUT.write_text(render(lists), encoding="utf-8", newline="\n")
    RECORD.write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"size {size} ({'meets' if meeting else 'does not meet'} the ceiling): wrote {OUTPUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
