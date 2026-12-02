"""A new part, what a request carries that Latet does not know yet, and the grammars that say what can be one
(``notes/unknown-values-design.md`` §1 and §3): a word-like value, an id's or a cache key's shape, a new model in a
family Latet reads, its canonical place, and what a card may show of it."""

from __future__ import annotations

import dataclasses
import logging
import re

import pytest

from latet.gateway import model_ids, new_members
from latet.gateway.new_parts import (
    DENIED_PREFIXES,
    NewPart,
    canonical_place,
    id_shape,
    new_model,
    new_path_model,
    shown_value,
    word_like,
)

_UUID = "0193b5f2-7c1d-7e2a-9f3b-4c5d6e7f8a9b"


@pytest.mark.parametrize("value", ["xhigh", "gpt-6.2-sol", "all_turns", "v1:0", "a12345678", "a" * 64])
def test_word_like(value: str) -> None:
    assert word_like(value)


@pytest.mark.parametrize("value", ["XHIGH", "ultra high", "naïve", "a" * 65, "a123456789", "", "-x", "x-", "a..b"])
def test_not_word_like(value: str) -> None:
    assert not word_like(value)


def test_id_shapes() -> None:
    assert id_shape("at_" + _UUID) == "at_<uuid>"
    assert id_shape("ctc_" + "0123456789abcdef" * 2) == "ctc_<hex:32>"
    assert id_shape("x-" + "AbCdEfGhIjKlMnOpQrStUvWx") == "x-<alnum:24>"
    assert id_shape("thread_abc12345") is None  # denied
    assert id_shape("msg_hello") is None  # a tail under 8
    assert id_shape("a.b.c") is None
    assert id_shape(_UUID, bare=True) == "<uuid>"
    assert id_shape(_UUID) is None  # a lone tail is a cache key's alone


def test_the_tail_s_class_is_the_most_specific() -> None:
    # A UUID before hex, hex before letters and digits: a 32-character lowercase hex tail is hex:32, never alnum:32.
    assert id_shape("pcx_" + "0123456789abcdef" * 2, bare=True) == "pcx_<hex:32>"
    assert id_shape("0123456789abcdef" * 2, bare=True) == "<hex:32>"
    assert id_shape("x_12345678") == "x_<hex:8>"
    assert id_shape("x_0123456789ABCDEF") == "x_<alnum:16>"  # capitals are not hex
    assert id_shape("x_" + _UUID.upper()) is None  # a UUID in capitals is no class: its dashes
    assert id_shape("toolcallx_" + _UUID) == "toolcallx_<uuid>"


def test_an_id_shape_s_bounds() -> None:
    assert id_shape("a" * 16 + "_abcdefgh") == "a" * 16 + "_<alnum:8>"
    assert id_shape("a" * 17 + "_abcdefgh") is None  # a prefix of 17 letters
    assert id_shape("x_" + "Z" * 128) == "x_<alnum:128>"
    assert id_shape("x_" + "Z" * 129) is None
    assert id_shape("x_abcdefg") is None  # a tail of 7
    assert id_shape("X_abcdefgh") is None  # a prefix in capitals
    assert id_shape("x1_abcdefgh") is None  # a prefix with a digit
    assert id_shape("x__abcdefgh") is None
    assert id_shape("x_abc-defgh") is None  # a tail of two classes
    assert id_shape("x_abcdefgh\n") is None
    assert id_shape("abcdefgh") is None
    assert id_shape("abcdefgh", bare=True) == "<alnum:8>"


@pytest.mark.parametrize("prefix", sorted(DENIED_PREFIXES))
def test_a_denied_prefix_is_no_shape_with_either_separator(prefix: str) -> None:
    for separator in "_-":
        assert id_shape(prefix + separator + "AbCdEfGhIjKlMnOpQrStUvWx") is None
        assert id_shape(prefix + separator + _UUID, bare=True) is None


def test_the_denied_prefixes() -> None:
    # The design's list (§1), each one kept.
    design = (
        "file conv resp cntr cfile vsfb asst pmpt msgbatch ftjob upload skill container vs thread run batch step "
        "chatcmpl"
    )
    assert set(design.split()) <= DENIED_PREFIXES
    # Every stored resource new_members refuses by a prefix of letters is denied here too, so that a prefix added
    # there is never left out here.
    resources = set(re.findall(r"([a-z]+)[_-](?=[|)])", new_members._RESOURCE_ID.pattern))
    assert resources
    assert resources <= DENIED_PREFIXES
    assert all(re.fullmatch(r"[a-z]{1,16}", prefix) for prefix in DENIED_PREFIXES)


def test_a_stored_resource_s_id_is_no_shape() -> None:
    assert id_shape("file-" + "A" * 24) is None  # OpenAI's file
    assert id_shape("file_011CNha8iCJcU1wXNR6q4V8w") is None  # Anthropic's
    assert id_shape("vs_" + "a1" * 12) is None
    assert id_shape("ftjob-abc123de") is None
    assert id_shape("chatcmpl-" + "a" * 29) is None
    assert id_shape("sesn_011CZkZAtmR3yMPDzynEDxu7") is None
    assert id_shape("wrkspc_011CZkZaBF1tNoB5wlCeusgy") is None
    assert id_shape("vlt_" + "AbCdEfGhIjKlMnOpQrStUvWx") is None  # Anthropic's vaults, which hold credentials


@pytest.mark.parametrize(
    ("protocol", "family", "value"),
    [
        ("responses", "openai", "gpt-6.3-sol"),
        ("responses", "openai", "o5-mini"),
        ("responses", "openai", "codex-auto-review-2"),
        ("chat", "openai", "gpt-6.3-sol"),
        ("embeddings", "openai", "gpt-6.3-sol"),
        ("anthropic", "anthropic", "claude-opus-6"),
        ("anthropic", "bedrock", "claude-opus-6"),
        ("gemini", "gemini", "gemini-4-pro"),
        ("chat", "gemini", "gemini-4-pro"),  # Gemini's OpenAI-compatible route
        ("chat", "openrouter", "openai/gpt-7"),
        ("chat", "openrouter", "google/gemini-4-flash"),
        ("chat", "openrouter", "anthropic/claude-opus-6.1"),
        ("responses", "openai", "gpt-a-b-c-d-e"),  # six words
        ("responses", "openai", "gpt-" + "1-" * 29 + "12"),  # 64 characters
        ("responses", "openai", "gpt-20261201"),  # a number of eight digits
    ],
)
def test_new_models_accepted(protocol: str, family: str, value: str) -> None:
    assert new_model(protocol, family, value)


@pytest.mark.parametrize(
    ("protocol", "family", "value"),
    [
        ("chat", "openrouter", "google/gemma-4"),
        ("responses", "openai", "mistral-large-3"),
        ("responses", "openai", "ft:gpt-4o:acme:x1"),
        ("responses", "openai", "gpt-" + "abcdefghijklm"),  # a word of 13 letters
        ("responses", "openai", "gpt-a-b-c-d-e-f"),  # seven words
        ("responses", "openai", "gpt-123456789"),
        ("responses", "openai", "gpt-" + "1-" * 30 + "1"),  # 65 characters
        ("anthropic", "bedrock", "arn:aws:bedrock:us-east-1:1:x"),
        ("anthropic", "anthropic", "gpt-7"),  # another provider's family
        ("responses", "openai", "claude-opus-6"),
        ("gemini", "gemini", "gpt-7"),
        ("chat", "gemini", "gpt-7"),
        ("chat", "openrouter", "openai/claude-opus-6"),  # another vendor's family
        ("chat", "openrouter", "anthropic/gpt-7"),
        ("chat", "openrouter", "gpt-7"),  # no vendor
        ("chat", "openrouter", "mistralai/mistral-large-3"),
        ("chat", "openrouter", "openai/gpt-7/x"),  # a second slash
        ("chat", "openrouter", "openai/gpt-7:free"),
        ("responses", "openai", "gpt-7:latest"),
        ("responses", "openai", "GPT-7"),
        ("responses", "openai", "gpt-"),
        ("responses", "openai", "gpt"),
        ("responses", "openai", "gpt_7"),
        ("responses", "openai", "codexy-1"),
        ("responses", "openai", "o5x-mini"),
        ("responses", "openai", "gpt--7"),
        ("responses", "openai", "models/gpt-7"),
        ("anthropic", "anthropic", "claude-opus-6@20261201"),  # Vertex's form, in a path alone
    ],
)
def test_new_models_refused(protocol: str, family: str, value: str) -> None:
    assert not new_model(protocol, family, value)


@pytest.mark.parametrize(
    ("protocol", "family", "value"),
    [
        ("responses", "openai", "gpt-5.2-codex"),
        ("responses", "openai", "o3"),
        ("responses", "openai", "codex-mini-latest"),
        ("anthropic", "anthropic", "claude-opus-4-6"),
        ("gemini", "gemini", "gemini-2.5-pro"),
        ("chat", "openrouter", "openai/gpt-4o"),
        ("chat", "openrouter", "anthropic/claude-sonnet-4.5"),
        ("chat", "openrouter", "google/gemini-2.5-pro"),
    ],
)
def test_the_families_are_the_vocabulary_s(protocol: str, family: str, value: str) -> None:
    # A model the vocabulary holds keeps a family the new-model predicate reads: the families are model_ids' own.
    assert model_ids.body_model(protocol, family, value)
    assert new_model(protocol, family, value)


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        ("bedrock", "us.anthropic.claude-opus-6-v1:0"),
        ("bedrock", "anthropic.claude-opus-6-v1:0"),
        ("bedrock", "global.anthropic.claude-sonnet-6-20261201-v2:0"),
        # The forms the vocabulary's Bedrock grammar reads (model_ids.BEDROCK_MODEL): the newer ids with no version,
        # a version with no revision, a provisioned context, every geography of BEDROCK_GEOGRAPHIES.
        ("bedrock", "anthropic.claude-opus-6"),
        ("bedrock", "us.anthropic.claude-opus-6"),
        ("bedrock", "anthropic.claude-opus-6-v1"),
        ("bedrock", "anthropic.claude-opus-6-v1:0:28k"),
        ("bedrock", "us-gov.anthropic.claude-opus-6-v1:0"),
        ("bedrock", "jp.anthropic.claude-opus-6"),
        ("bedrock", "au.anthropic.claude-opus-6-v1:0"),
        ("vertex", "claude-opus-6@20261201"),
        ("vertex", "claude-opus-6"),
        ("google", "gemini-4-pro"),
        ("anthropic", "claude-opus-6"),
        ("openai", "gpt-6.3-sol"),
    ],
)
def test_new_path_models(kind: str, value: str) -> None:
    assert new_path_model(kind, value)


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        ("bedrock", "arn:aws:bedrock:us-east-1:123456789012:application-inference-profile/a1b2c3d4e5f6"),
        ("bedrock-profile", "arn:aws:bedrock:us-east-1:123456789012:application-inference-profile/a1b2c3d4e5f6"),
        ("bedrock-profile", "us.anthropic.claude-opus-6-v1:0"),  # never
        ("google", "projects/p/locations/l/publishers/google/models/x"),
        ("vertex", "projects/p/locations/l/publishers/google/models/x"),
        ("bedrock", "xx.anthropic.claude-opus-6-v1:0"),  # a geography Bedrock has not
        ("bedrock", "us.us.anthropic.claude-opus-6"),
        ("bedrock", "anthropic.claude-opus-6-v123:0"),
        ("bedrock", "anthropic.claude-opus-6-v1:0:2800k"),
        ("bedrock", "anthropic.claude-opus-6-v1:0:28"),
        ("bedrock", "anthropic.gpt-7-v1:0"),  # another vendor's family
        ("bedrock", "meta.llama4-maverick-17b-instruct-v1:0"),
        ("bedrock", "claude-opus-6"),
        ("bedrock", "us.anthropic.claude-a-b-c-d-e-f-v1:0"),  # seven words
        ("vertex", "claude-opus-6@2026120"),
        ("vertex", "gemini-4-pro"),
        ("google", "gemma-4"),
        ("google", "models/gemini-4-pro"),
        ("anthropic", "gpt-7"),
        ("openai", "claude-opus-6"),
    ],
)
def test_new_path_models_refused(kind: str, value: str) -> None:
    assert not new_path_model(kind, value)


def test_canonical_place() -> None:
    assert canonical_place(("response", "input", 3, "phase"), frame=True) == "/input/*/phase"
    assert canonical_place(("a/b",)) == "/a~1b"
    assert canonical_place(("a~/b",)) == "/a~0~1b"
    assert canonical_place(("response", "input", 3, "phase")) == "/response/input/*/phase"
    assert canonical_place(("input", "response"), frame=True) == "/input/response"
    assert canonical_place(()) == ""
    assert canonical_place(("response",), frame=True) == ""


def test_shown_value() -> None:
    assert shown_value("xhigh") == ("xhigh", 5)
    sentence = "Keep every answer short and to the point"
    assert len(sentence) == 40
    assert shown_value(sentence) == (None, 40)
    assert shown_value("XHIGH") == (None, 5)
    assert shown_value(12) == (None, 2)
    assert shown_value(1.5) == (None, 3)
    assert shown_value(True) == (None, 4)
    assert shown_value(None) == (None, 4)
    # An empty object or array, a leaf of its own (Ruling R15): by its length as JSON writes it.
    assert shown_value({}) == (None, 2)
    assert shown_value([]) == (None, 2)
    with pytest.raises(TypeError):
        shown_value({"a": 1})
    with pytest.raises(TypeError):
        shown_value([1])


def test_the_part_s_key() -> None:
    part = NewPart("value", "/reasoning/effort", "", "string", "ultra", 5, "responses.reasoning.effort")
    assert part.key() == ("value", "/reasoning/effort", "", "string", "ultra")
    hidden = NewPart("member", "/hint", "message:user", "string", None, 40, "member")
    assert hidden.key() == ("member", "/hint", "message:user", "string", "")
    # Its length and its rule say more of it, but the same part met under another rule or length is the same part.
    assert dataclasses.replace(part, length=6, rule="member").key() == part.key()
    with pytest.raises(dataclasses.FrozenInstanceError):
        part.shown = "max"  # type: ignore[misc]
    assert not hasattr(part, "__dict__")


def test_a_part_formats_none_of_the_client_s_text() -> None:
    # Its place (a member's name), holder and shown value are the client's: a log line, an exception's message or a
    # traceback that formats a part never carries them (R-79). Its kind, leaf, length and rule are Latet's words.
    part = NewPart("member", "/hint", "message:narratorx", "string", "ultra", 5, "member")
    logged = logging.LogRecord("latet", logging.DEBUG, __file__, 1, "%r %s", (part, part), None).getMessage()
    for text in (repr(part), str(part), f"{part}", f"{part!r}", logged, repr([part])):
        assert "ultra" not in text
        assert "/hint" not in text
        assert "hint" not in text
        assert "narratorx" not in text
    assert repr(part) == "NewPart(kind='member', leaf='string', length=5, rule='member')"
    # Equality and hashing still read every field.
    assert part != dataclasses.replace(part, shown="max")
    assert len({part, dataclasses.replace(part, place="/other")}) == 2
