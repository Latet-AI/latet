"""The bounds of new cards as the dashboard and the documentation state them: the new cards the requests of one person
or API key open in an hour, ``CardLimits.per_hour``; the new things one request holds, ``PARTS_MOST``; and, in the same
sentences of the docs, a requester's cards waiting at once, ``CardLimits.per_requester``, and the company's,
``CardLimits.company``. The dashboard's three ``limit*Detail`` strings, in the five locale files, and the
troubleshooting and upgrading pages, in the five languages, write them as numbers: each number of those strings is one
of them, where the string states it, and each sentence of those pages that states one says the code's value as a whole
number (a shorter or longer one around it does not count), so that a change of any of these constants fails here until
the words follow.

The negative control reads the same words against other values, one bound at a time: every string and every sentence
that states that bound is found stale, and none that does not."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from string import Formatter

from latet.gateway import forward
from latet.gateway.cards import DEFAULT_LIMITS
from latet.gateway.parts_service import PARTS_MOST

ROOT = Path(__file__).resolve().parents[2]
LOCALES = ROOT / "dashboard" / "src" / "locales"
DOCS = ROOT / "docs" / "src" / "content" / "docs"
LANGUAGES = ("en", "it", "de", "fr", "es")

# The bounds the words state, by the name the strings and sentences below give them: CardLimits' fields by name, and
# ``most`` for PARTS_MOST.
BOUNDS = {
    "per_hour": DEFAULT_LIMITS.per_hour,
    "per_requester": DEFAULT_LIMITS.per_requester,
    "company": DEFAULT_LIMITS.company,
    "most": PARTS_MOST,
}

# The strings of an exchange no card could be opened for (``WhyBlocked.tsx``), under ``newParts.exchange``, with the
# bounds each states.
DETAILS: dict[str, tuple[str, ...]] = {
    "limitHourDetail": ("per_hour",),
    "limitRequestDetail": ("most",),
    "limitUnknownDetail": ("most", "per_hour"),
}

# The agent's words for a request past the bound (``forward.parts_limit_words``), quoted in English on every page.
_ONE_REQUEST = "*One request can hold at most {most} new things for review*"

# Each page's sentences that state a bound, by language, as they read once the page's line breaks are spaces.
SENTENCES: dict[str, dict[str, tuple[str, ...]]] = {
    "troubleshooting.md": {
        "en": (
            "its requester opened {per_hour} cards in the last hour",
            "the company's {company} cards were all waiting",
            _ONE_REQUEST,
            "it carried more than {most} new things at once",
            "once the requester already holds {per_requester}, their oldest leaves, and while the company's {company}"
            " are full, their oldest leaves even under {per_requester}",
        ),
        "it": (
            "chi l'ha inviata ha aperto {per_hour} schede nell'ultima ora",
            "le {company} schede dell'azienda erano tutte in attesa",
            _ONE_REQUEST + " (Una richiesta può contenere al massimo {most} novità)",
            "portava più di {most} novità insieme",
            "quando chi l'ha inviata ne ha già {per_requester}, la più vecchia esce, e finché le {company} dell'azienda"
            " sono piene esce anche prima di {per_requester}",
        ),
        "de": (
            "Für ihren Absender wurden in der letzten Stunde schon {per_hour} Karten geöffnet",
            "Die {company} Karten des Unternehmens warteten alle",
            _ONE_REQUEST + " (Eine Anfrage kann höchstens {most} neue Dinge zur Prüfung enthalten)",
            "Sie enthielt mehr als {most} neue Dinge auf einmal",
            "Wenn der Absender schon {per_requester} hat, verschwindet die älteste, und solange die {company} des"
            " Unternehmens voll sind, auch schon vor {per_requester}",
        ),
        "fr": (
            "{per_hour} cartes de la personne qui l'a envoyée avaient déjà été ouvertes dans la dernière heure",
            "les {company} cartes de l'entreprise attendaient toutes",
            _ONE_REQUEST + " (Une requête peut porter au plus {most} nouveautés)",
            "elle portait plus de {most} nouveautés à la fois",
            "quand cette personne en a déjà {per_requester}, la plus ancienne s'en va, et tant que les {company} de"
            " l'entreprise sont pleines, elle s'en va même avant {per_requester}",
        ),
        "es": (
            "quien la envió ya abrió {per_hour} en la última hora",
            "las {company} tarjetas de la empresa esperaban todas",
            _ONE_REQUEST + " (Una petición puede llevar como mucho {most} cosas nuevas)",
            "llevaba más de {most} cosas nuevas a la vez",
            "cuando quien la envió ya tiene {per_requester}, sale la más antigua, y mientras las {company} de la"
            " empresa están llenas, sale incluso antes de {per_requester}",
        ),
    },
    "getting-started/upgrading-to-0-11.md": {
        "en": (
            "{per_requester} of your cards wait at once",
            "you open {per_hour} new ones an hour at most",
            "the company holds {company}, and while they are full your oldest leaves even before you hold"
            " {per_requester}",
            "past the hour's {per_hour}",
            "with more than {most} new things in one request",
            _ONE_REQUEST,
            "soon reaches the {per_hour} new cards of an hour",
        ),
        "it": (
            "{per_requester} tue schede attendono alla volta",
            "ne apri al massimo {per_hour} nuove all'ora",
            "l'azienda ne tiene {company}, e finché sono piene la più vecchia delle tue esce anche prima che tu ne"
            " abbia {per_requester}",
            "oltre le {per_hour} dell'ora",
            "con più di {most} novità in una sola richiesta",
            _ONE_REQUEST + " (Una richiesta può contenere al massimo {most} novità)",
            "raggiunge presto le {per_hour} schede nuove dell'ora",
        ),
        "de": (
            "{per_requester} Ihrer Karten warten gleichzeitig",
            "Sie öffnen höchstens {per_hour} neue pro Stunde",
            "hält das Unternehmen {company}, und solange diese voll sind, verschwindet Ihre älteste Karte schon, bevor"
            " Sie {per_requester} haben",
            "über die {per_hour} der Stunde hinaus",
            "bei mehr als {most} neuen Dingen in einer Anfrage",
            _ONE_REQUEST + " (Eine Anfrage kann höchstens {most} neue Dinge zur Prüfung enthalten)",
            "erreicht bald die {per_hour} neuen Karten einer Stunde",
        ),
        "fr": (
            "{per_requester} de vos cartes attendent à la fois",
            "vous en ouvrez {per_hour} nouvelles par heure au plus",
            "l'entreprise en garde {company}, et tant qu'elles sont pleines, votre carte la plus ancienne s'en va même"
            " avant que vous en ayez {per_requester}",
            "au-delà des {per_hour} de l'heure",
            "avec plus de {most} nouveautés dans une seule requête",
            _ONE_REQUEST + " (Une requête peut porter au plus {most} nouveautés)",
            "atteint vite les {per_hour} nouvelles cartes d'une heure",
        ),
        "es": (
            "{per_requester} de tus tarjetas esperan a la vez",
            "abres como máximo {per_hour} nuevas por hora",
            "la empresa guarda {company}, y mientras están llenas la más antigua de las tuyas sale aunque aún no"
            " tengas {per_requester}",
            "por encima de las {per_hour} de la hora",
            "con más de {most} cosas nuevas en una sola petición",
            _ONE_REQUEST + " (Una petición puede llevar como mucho {most} cosas nuevas)",
            "llega pronto a las {per_hour} tarjetas nuevas de una hora",
        ),
    },
}


def _names(sentence: str) -> set[str]:
    """The bounds ``sentence`` states, by their names."""
    return {name for _, name, _, _ in Formatter().parse(sentence) if name}


def _pattern(sentence: str, bounds: dict[str, int]) -> re.Pattern[str]:
    """``sentence`` with each bound it states written as ``bounds`` says, a whole number: no digit before or after
    it, so that 1 is not found in 12 nor 2 in 512."""
    return re.compile(
        "".join(
            re.escape(literal) + (rf"(?<!\d){bounds[name]}(?!\d)" if name else "")
            for literal, name, _, _ in Formatter().parse(sentence)
        )
    )


def _stale(bounds: dict[str, int]) -> set[str]:
    """What states a bound otherwise than ``bounds``: a locale string by its file and key, whose numbers are not the
    bounds it states, and a page's sentence by its language, page and sentence, not found with them."""
    stale: set[str] = set()
    for lang in LANGUAGES:
        locale = json.loads((LOCALES / f"{lang}.json").read_text(encoding="utf-8"))
        said = locale["newParts"]["exchange"]
        for key, names in DETAILS.items():
            if Counter(int(number) for number in re.findall(r"\d+", said[key])) != Counter(bounds[n] for n in names):
                stale.add(f"{lang}.json {key}")
        for page, by_language in SENTENCES.items():
            path = DOCS / page if lang == "en" else DOCS / lang / page
            text = " ".join(path.read_text(encoding="utf-8").split())
            stale |= {f"{lang} {page}: {s}" for s in by_language[lang] if not _pattern(s, bounds).search(text)}
    return stale


def _stating(bound: str) -> set[str]:
    """The strings and sentences that state ``bound``, named as ``_stale`` names them."""
    keys = {f"{lang}.json {key}" for lang in LANGUAGES for key, names in DETAILS.items() if bound in names}
    return keys | {
        f"{lang} {page}: {sentence}"
        for page, by_language in SENTENCES.items()
        for lang, sentences in by_language.items()
        for sentence in sentences
        if bound in _names(sentence)
    }


def test_the_dashboard_and_the_docs_state_the_code_s_bounds():
    """Each string and sentence states the bounds the code keeps: a change of ``CardLimits.per_hour``,
    ``per_requester``, ``company`` or ``PARTS_MOST`` fails here until the five locale files and the five languages'
    pages say the new value. The pages quote the agent's words as the agent shows them."""
    assert all(set(by_language) == set(LANGUAGES) for by_language in SENTENCES.values())
    assert _stale(BOUNDS) == set()
    said = forward.parts_limit_words("Codex", PARTS_MOST + 1, cause="request", security=False)
    assert _ONE_REQUEST.strip("*").format(most=PARTS_MOST) in said


def test_other_bounds_find_each_string_and_sentence_that_states_them_stale():
    """The negative control: read against one bound one higher, exactly the strings and sentences that state it are
    stale, and each string and sentence states one, so that none of them holds whatever the constants say."""
    every = {f"{lang}.json {key}" for lang in LANGUAGES for key in DETAILS} | {
        f"{lang} {page}: {sentence}"
        for page, by_language in SENTENCES.items()
        for lang, sentences in by_language.items()
        for sentence in sentences
    }
    assert set().union(*(_stating(name) for name in BOUNDS)) == every
    for name in BOUNDS:
        assert _stale(BOUNDS | {name: BOUNDS[name] + 1}) == _stating(name), name
    assert _stale({name: value + 1 for name, value in BOUNDS.items()}) == every


def test_a_bound_is_read_as_a_whole_number():
    """A shorter bound is not found inside a longer number, nor a longer one around a shorter: each sentence fails
    on its own when its bound is any other number."""
    hour = "past the hour's {per_hour}"
    assert _pattern(hour, {"per_hour": 12}).search("past the hour's 12, retry")
    assert not _pattern(hour, {"per_hour": 1}).search("past the hour's 12, retry")
    assert not _pattern(hour, {"per_hour": 12}).search("past the hour's 120, retry")
    cards = "{per_hour} cartes de la personne"
    assert not _pattern(cards, {"per_hour": 2}).search(": 12 cartes de la personne")
    assert not _pattern(cards, {"per_hour": 12}).search(": 512 cartes de la personne")
