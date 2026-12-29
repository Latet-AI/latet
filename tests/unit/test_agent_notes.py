"""The notes on an agent (``latet.integrations.notes``): each is its English, as `latet agents status` and `latet doctor`
say it, with a code and the parameters (a command, an address, a version) the dashboard's Protected agents words it
with in the reader's language. Every code has its words in the dashboard's five languages, its English the same as the
command line's, and each command a command in all of them: in backticks, which the page makes copyable, and never
translated. A dashboard that does not know a code shows the English (`dashboard/src/lib/agentNotes.test.ts`)."""

from __future__ import annotations

import copy
import json
import pickle
import re
from pathlib import Path
from string import Formatter

import pytest

from latet.integrations.notes import CHECKS, NOTES, ROUTES, Note, coded, coded_message

ROOT = Path(__file__).resolve().parents[2]
LOCALES = ROOT / "dashboard" / "src" / "locales"
LANGUAGES = ("en", "it", "de", "fr", "es")
# The page's words for a code: `NOTES` of `dashboard/src/lib/agentNotes.ts`, a code to its key.
_WORDS = re.compile(r"^\s*'([a-z-]+)': tk\('integrations\.agentNotes\.(\w+)'\),$", re.MULTILINE)
_VARIABLE = re.compile(r"\{\{(\w+)\}\}")
_COMMAND = re.compile(r"`\{\{(\w+)\}\}`")


def _words() -> dict[str, str]:
    return dict(_WORDS.findall((ROOT / "dashboard" / "src" / "lib" / "agentNotes.ts").read_text(encoding="utf-8")))


def _said(language: str) -> dict[str, str]:
    return json.loads((LOCALES / f"{language}.json").read_text(encoding="utf-8"))["integrations"]["agentNotes"]


def _parameters(english: str) -> set[str]:
    return {name for _, name, _, _ in Formatter().parse(english) if name}


def test_every_code_the_daemon_gives_has_its_words_in_the_five_languages():
    words = _words()
    assert set(words) == set(NOTES)  # each code the page words, and none the daemon never gives
    english = _said("en")
    for language in LANGUAGES:
        said = _said(language)
        assert set(said) == set(words.values()), language
        for code, key in words.items():
            assert set(_VARIABLE.findall(said[key])) == _parameters(NOTES[code]), (language, code)
            # A command stays one: in backticks where the English has it so, copied as the daemon gives it.
            assert set(_COMMAND.findall(said[key])) == set(re.findall(r"`\{(\w+)\}`", NOTES[code])), (language, code)
            assert language == "en" or said[key] != english[key], (language, code)


def test_the_dashboard_s_english_words_each_note_as_the_command_line_does():
    english = _said("en")
    for code, key in _words().items():
        assert english[key] == re.sub(r"\{(\w+)\}", r"{{\1}}", NOTES[code]), code


def test_a_note_is_its_english_with_its_code_and_parameters():
    note = Note("codex-outdated", version="0.115", command="npm i -g @openai/codex")
    assert note == "Codex older than 0.115 ignores openai_base_url: update it (`npm i -g @openai/codex`)."
    assert (note.code, note.params) == ("codex-outdated", {"version": "0.115", "command": "npm i -g @openai/codex"})
    for again in (copy.copy(note), copy.deepcopy(note), pickle.loads(pickle.dumps(note))):
        assert isinstance(again, Note) and (again, again.code, again.params) == (note, note.code, note.params)


def test_a_note_has_exactly_the_parameters_its_words_name():
    with pytest.raises(ValueError, match="command"):
        Note("codex-outdated", version="0.115")
    with pytest.raises(ValueError, match="host"):
        Note("codex-desktop", host="localhost:4000")
    with pytest.raises(KeyError):
        Note("no-such-note")


def test_the_dashboard_reads_each_note_s_code_and_parameters_beside_its_english():
    local = Note("local-address", host="localhost:4000", command="latet config add upstreams")
    assert coded([Note("codex-desktop"), local, "a note an older Latet wrote"]) == [
        {"code": "codex-desktop", "params": {}, "text": "Codex Desktop found: it reads the same config.toml."},
        {"code": "local-address", "params": {"host": "localhost:4000", "command": "latet config add upstreams"},
         "text": str(local)},
        {"code": None, "params": {}, "text": "a note an older Latet wrote"},
    ]  # fmt: skip
    assert json.loads(json.dumps(coded([local])))[0]["text"] == str(local)


# --- the routes and the health checks: the same registry, three groups ---------------------------------------------


def test_the_routes_and_the_checks_are_groups_of_the_same_registry_each_code_once():
    assert NOTES and ROUTES and CHECKS
    assert not (set(NOTES) & set(ROUTES) or set(NOTES) & set(CHECKS) or set(ROUTES) & set(CHECKS))
    gateway = Note("route-gateway", host="llm.acme.com")
    assert gateway == "your company's gateway llm.acme.com: Latet goes in front of it"
    assert (gateway.code, gateway.params) == ("route-gateway", {"host": "llm.acme.com"})
    assert Note("check-port") == "Port" and Note("port-free", port="5283") == "5283 is free"


def test_a_message_may_name_another_one_as_a_parameter():
    """Codex's "in Codex's {name}, {problem}", an address refused for one of a destination's reasons: the message named
    is a message of its own, with its code, which the dashboard words first, in the same language."""
    reason = Note("destination-http")
    refused = Note("route-refused", var="openai_base_url", host="llm.acme.com", reason=reason)
    problem = Note("codex-in-file", name="config.toml", problem=refused)
    assert problem == (
        "in Codex's config.toml, openai_base_url sends to llm.acme.com, and a server outside your local network must "
        "be reached over https"
    )
    for again in (copy.deepcopy(problem), pickle.loads(pickle.dumps(problem))):
        inner = again.params["problem"]
        assert isinstance(inner, Note) and isinstance(inner.params["reason"], Note) and again == problem
    assert coded_message(problem) == {
        "code": "codex-in-file",
        "params": {
            "name": "config.toml",
            "problem": {
                "code": "route-refused",
                "params": {
                    "var": "openai_base_url",
                    "host": "llm.acme.com",
                    "reason": {"code": "destination-http", "params": {}, "text": str(reason)},
                },
                "text": str(refused),
            },
        },
        "text": str(problem),
    }
    assert coded([problem]) == [coded_message(problem)]


def test_one_message_is_coded_or_none_when_there_is_none():
    assert coded_message(None) is None and coded_message("") is None
    assert coded_message("repr of an error") == {"code": None, "params": {}, "text": "repr of an error"}
    said = coded_message(Note("route-anthropic"))
    assert said == {"code": "route-anthropic", "params": {}, "text": "Anthropic: Latet goes in front of it"}
    assert type(said["text"]) is str and json.loads(json.dumps(said)) == said


_GROUPS = {"routeWords": ROUTES, "checkWords": CHECKS}
# A title that is the same word in that language as in English (the documentation's own words for these checks).
_SAME_WORD = {("check-daemon", language) for language in ("it", "de", "fr", "es")} | {
    ("check-port", "de"),
    ("check-port", "fr"),
    ("check-server", "it"),
    ("check-server", "de"),
}
_TICKED = re.compile(r"`[^`]+`")


def _group_words(group: str) -> dict[str, str]:
    """The page's words for a group's codes: its map in `dashboard/src/lib/agentNotes.ts`, a code to its key."""
    pattern = re.compile(rf"^\s*'([a-z0-9-]+)': tk\('integrations\.{group}\.(\w+)'\),$", re.MULTILINE)
    return dict(pattern.findall((ROOT / "dashboard" / "src" / "lib" / "agentNotes.ts").read_text(encoding="utf-8")))


def _group_said(language: str, group: str) -> dict[str, str]:
    return json.loads((LOCALES / f"{language}.json").read_text(encoding="utf-8"))["integrations"][group]


@pytest.mark.parametrize("group", sorted(_GROUPS))
def test_every_route_and_check_code_has_its_words_in_the_five_languages(group):
    """Exactly the parameters the English names, and its commands as they are, in backticks: both those among the
    parameters and those in the words (`latet disconnect`, `latet service install`)."""
    registry, words = _GROUPS[group], _group_words(group)
    assert set(words) == set(registry)  # each code the page words, and none the daemon never gives
    english = _group_said("en", group)
    for language in LANGUAGES:
        said = _group_said(language, group)
        assert set(said) == set(words.values()), language
        for code, key in words.items():
            assert set(_VARIABLE.findall(said[key])) == _parameters(registry[code]), (language, code)
            assert sorted(_TICKED.findall(said[key])) == sorted(_TICKED.findall(english[key])), (language, code)
            assert said[key].count("`") % 2 == 0, (language, code)
            different = language == "en" or (code, language) in _SAME_WORD
            assert different or said[key] != english[key], (language, code)


@pytest.mark.parametrize("group", sorted(_GROUPS))
def test_the_dashboard_s_english_words_each_route_and_check_as_the_command_line_does(group):
    english = _group_said("en", group)
    for code, key in _group_words(group).items():
        assert english[key] == re.sub(r"\{(\w+)\}", r"{{\1}}", _GROUPS[group][code]), code


def test_a_word_the_same_as_english_is_only_a_title_that_is_so():
    """The titles allowed to read as in English are still each language's own words: none other is."""
    for code, language in _SAME_WORD:
        assert code in CHECKS and language in LANGUAGES


def test_the_masking_profile_is_named_as_the_rules_page_names_it():
    """`profile-*`: each profile of config.py, in English its id (as `latet doctor` says it), in the other languages the
    label the Rules page gives it (`rules.profile.<id>.label`), so the two pages name it alike."""
    from latet.config import Profile

    assert {code for code in CHECKS if code.startswith("profile-")} == {f"profile-{p.value}" for p in Profile}
    words = _group_words("checkWords")
    for language in LANGUAGES:
        said = _group_said(language, "checkWords")
        labels = json.loads((LOCALES / f"{language}.json").read_text(encoding="utf-8"))["rules"]["profile"]
        for profile in Profile:
            expected = profile.value if language == "en" else labels[profile.value]["label"]
            assert said[words[f"profile-{profile.value}"]] == expected, (language, profile)
