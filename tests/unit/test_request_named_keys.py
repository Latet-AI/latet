"""A key a field rule of yours names, in each form a value is written after a key in: masked in what reaches the
provider, whatever the protocol, the place in the request and the length of the text, masked by the Claude Code
plugin's bridge, and stopped by the final check where it is left in clear.

Up to 0.18.1 a value was read after a key in a ``key=value`` pair, a ``"key": value`` fragment and a table's column.
Under a secret rule for ``pin``, ``PIN='580274'``, ``--pin 580274``, ``pin = 580274``, a YAML line ``pin: 580274`` and
``os.environ["PIN"] = "580274"`` reached the provider as they were written, and the final check let them out; above
2,000,000 characters no structure was looked for, and ``pin=580274`` left in clear too. A key no rule names is read as
before, in every form."""

from __future__ import annotations

import itertools
import json
import uuid
from collections.abc import Iterator

import pytest

from latet.config import FieldRule
from latet.engine.types import EntityClass, SlotKind
from latet.gateway.mediate import REWRITE, Mediator

from .test_checked_path import _checked, _claude_code
from .test_request_field_pairs import Texts, _fake, _mediator, _Plugin, _prepared, _settings
from .test_what_leaves import STOPPED

# Each form a tool's output (or a person's message, or the model's call) writes a value after its key in, `{k}` the key
# as a rule names it, `{K}` in capitals, `{v}` the value.
FORMS = {
    # Read from 0.18.2.
    "single-quotes": "{K}='{v}'",
    "two-dashes": "lp-admin --{k}={v} --tray 2",
    "one-dash": "lp-admin -{k}={v}",
    "java-property": "java -D{k}={v} -jar printer.jar",
    "two-dashes-then-a-blank": "lp-admin --{k} {v} --tray 2",
    "blanks-around": "{k} = {v}",
    "blanks-around-quoted": 'Set {k} = "{v}" before printing.',
    "comparison": 'if {k} == "{v}":',
    "walrus": '{k} := "{v}"',
    "colon": "{k}: {v}",
    "colon-indented": "printer:\n  {k}: {v}\n  tray: 2",
    "colon-list-item": "printers:\n  - {k}: {v}\n    tray: 2",
    "colon-quoted-commented": '{k}: "{v}"  # rotated monthly',
    "colon-a-read-tools-line": "     1→printer:\n     2→  {k}: {v}\n     3→  tray: 2",
    "environ": 'os.environ["{K}"] = "{v}"',
    "subscript": "config['{k}'] = '{v}'",
    "env-hash": 'ENV["{K}"]="{v}"',
    "dict-literal": "settings = {{'{k}': '{v}', 'tray': 2}}",
    "arrow": "'{k}' => '{v}',",
    # JSON written inside a string (a log's body), once and twice, and a tag of XML: read from 0.18.2 too.
    "escaped-json": r'INFO body="{{\"{k}\": \"{v}\", \"tray\": 2}}"',
    "escaped-json-not-quoted": r"INFO body={{\"{k}\":{v},\"tray\":2}}",
    "escaped-quotes": r'echo "{k}=\"{v}\""',
    "escaped-json-twice": r'INFO event="{{\"body\": \"{{\\\"{k}\\\": \\\"{v}\\\"}}\"}}"',
    "xml-tag": "<printer><{k}>{v}</{k}><tray>2</tray></printer>",
    "xml-tag-attributes": '<{K} type="code" rotated="monthly">{v}</{K}>',
    # A string with a prefix, what people and models write, a line's start inside a JSON document: read from 0.18.2 too.
    "prefixed-bytes": '{K} = b"{v}"',
    "prefixed-f-string": "{k} = f'{v}'",
    "colon-no-blank": "{K}:{v}",
    "markdown-bullet": "* {K}: {v}",
    "markdown-numbered": "1. {K}: {v}",
    "markdown-bold": "- **{K}:** {v}",
    "markdown-bold-colon-after": "**{K}**: {v}",
    "no-break-spaces": "{k}\u00a0=\u00a0{v}",
    "json-string": '{{"stdout": "{k}: {v}", "code": 0}}',
    "json-string-after-a-line": r'{{"content": "db:\n  {k}: {v}\n  host: x"}}',
    "json-string-pair-after-a-line": r'{{"stdout": "line one\n{k}={v}\nline three"}}',
    # Read alone since 0.18.2's first change, in a run of two before.
    "plain": "{k}={v}",
    "double-quotes": '{k}="{v}"',
    "export": "export {K}={v}",
    "powershell": '$env:{K}="{v}"',
    "query-string": "GET /print?{k}={v}&tray=2",
    "attribute": '<input name="card" {k}="{v}">',
    "dotted": "printer.{k}={v}",
}
# A rule of each kind, with the key it names.
RULES = {
    "secret": (FieldRule(name="pin", secret=True), "pin"),
    "masked": (FieldRule(name="badge", type="badge"), "badge"),
}
ETYPES = {"secret": ("FIELD", EntityClass.SECRET), "masked": ("BADGE", EntityClass.STRUCT)}
_SERIAL = itertools.count()


def _value(kind: str) -> str:
    """A value no other test here writes, of six digits for a secret pin (``FIELD[6]``): a daemon is shared by the tests
    of a module, and a value its vault holds is found again wherever it is written, which would hide a form not read."""
    n = next(_SERIAL)
    return f"{581000 + n}" if kind == "secret" else f"TESSERA-{41000 + n}"


def _written(form: str, key: str, value: str) -> str:
    return FORMS[form].format(k=key, K=key.upper(), v=value)


@pytest.fixture(scope="module")
def mediators() -> Iterator[dict[str, Mediator]]:
    """A daemon for each rule, in strict data mode too, and one with no rule."""
    made = {name: _mediator(_settings(rule)) for name, (rule, _) in RULES.items()}
    made |= {f"{name}-strict": _mediator(_settings(rule, data="strict")) for name, (rule, _) in RULES.items()}
    made["none"] = _mediator(_settings())
    yield made
    for mediator in made.values():
        mediator.close()


# --- through the gateway ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("streamed", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize("protocol", ["chat", "responses", "anthropic", "gemini"])
@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("kind", RULES)
def test_a_key_a_rule_names_is_masked_in_each_form_on_every_protocol_streamed_and_whole(
    mediators, kind, form, protocol, streamed
):
    """A tool's output holding the value in the form, on chat completions, Responses, Anthropic's messages and Gemini,
    asking for the answer streamed or whole: the fake leaves, as the rule's type, never the value; nothing stops."""
    _, key = RULES[kind]
    value = _value(kind)
    mediator = mediators[kind]
    prepared = _prepared(mediator, protocol, Texts(result=_written(form, key, value)), streamed=streamed)
    assert prepared.block_reason is None and prepared.mode == REWRITE
    assert value.encode() not in prepared.body
    assert _fake(mediator, value).encode() in prepared.body
    entry = mediator.engine.vault.by_original(value)
    assert entry is not None and (entry.etype, entry.eclass) == ETYPES[kind]


@pytest.mark.parametrize("place", ["user", "call"], ids=["user-message", "model-call"])
@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("kind", RULES)
def test_a_key_a_rule_names_is_masked_in_each_form_in_a_persons_message_and_the_models_call(
    mediators, kind, form, place
):
    _, key = RULES[kind]
    value = _value(kind)
    mediator = mediators[kind]
    prepared = _prepared(mediator, "responses", Texts(**{place: _written(form, key, value)}))
    assert prepared.block_reason is None and value.encode() not in prepared.body
    assert _fake(mediator, value).encode() in prepared.body


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("rules", ["none", "secret"], ids=["no-rules", "a-rule-for-another-key"])
def test_a_key_no_rule_names_leaves_each_form_as_it_was_written(mediators, rules, form):
    """`badge` in each form, with no rule or a rule for `pin` alone: the tool's output leaves byte for byte, and the
    final check passes it."""
    mediator = mediators[rules]
    line = _written(form, "badge", _value("masked"))
    prepared = _prepared(mediator, "responses", Texts(result=line))
    assert prepared.block_reason is None
    assert json.loads(prepared.body)["input"][2]["output"] == line
    assert mediator.verifier.verify([(line, SlotKind.TOOL_RESULT, False)], "gw|none").blocking == []


# --- the final check ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("form", FORMS)
def test_the_final_check_stops_a_secret_key_in_each_form_left_in_clear(mediators, form):
    """The verifier alone, and a request the gateway only checks (Claude Code's, masked by its plugin): the value in
    clear stops it, named by its type and length, never the value."""
    mediator = mediators["secret"]
    value = _value("secret")
    text = _written(form, "pin", value)
    result = mediator.verifier.verify([(text, SlotKind.TOOL_RESULT, False)], "cc:named")
    [leak] = result.blocking
    assert (leak.etype, leak.eclass, leak.rule, leak.preview) == ("FIELD", EntityClass.SECRET, "field:pin", "FIELD[6]")
    assert value not in repr(result)
    stopped = _checked(mediator, _claude_code(output=_written(form, "pin", _value("secret"))))
    assert stopped.block_reason == f"{STOPPED}FIELD[6]"


# --- the Claude Code plugin's bridge --------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def plugin() -> Iterator[_Plugin]:
    made = _Plugin(*(rule for rule, _ in RULES.values()))
    yield made
    made.close()


def _session(*names: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "/".join(names)))


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("kind", RULES)
def test_the_plugins_mask_masks_a_key_a_rule_names_in_each_form(plugin, kind, form):
    """``/mask`` of a tool's output: the value masked, as its rule's type, and the masked text passes ``/verify``."""
    _, key = RULES[kind]
    value = _value(kind)
    session = _session("mask", kind, form)
    text = _written(form, key, value)
    answer = plugin.post("mask", {"session": session, "items": [{"text": text, "kind": "tool_result", "tool": "Bash"}]})
    assert answer.status_code == 200, answer.text
    [item] = answer.json()["items"]
    assert value not in item["text"] and item["count"] >= 1
    entry = plugin.built.engine.vault.by_original(value)
    assert entry is not None and entry.surrogate in item["text"] and (entry.etype, entry.eclass) == ETYPES[kind]
    checked = plugin.post("verify", {"session": session, "slots": [{"text": item["text"], "kind": "tool_result"}]})
    assert checked.status_code == 200 and checked.json()["blocking"] == []


@pytest.mark.parametrize("form", FORMS)
def test_the_plugins_verify_stops_a_secret_key_in_each_form_left_in_clear(plugin, form):
    """``/verify`` of a tool's output holding the secret in clear: it blocks, naming the type and length, never the
    value; the same form of a key no rule names passes."""
    session = _session("verify", form)
    value = _value("secret")
    text = _written(form, "pin", value)
    checked = plugin.post("verify", {"session": session, "slots": [{"text": text, "kind": "tool_result"}]})
    assert checked.status_code == 200, checked.text
    [blocked] = checked.json()["blocking"]
    assert (blocked["type"], blocked["kind"], blocked["preview"]) == ("FIELD", "tool_result", "FIELD[6]")
    assert value not in checked.text
    other = _written(form, "shift", "night-north")
    clean = plugin.post("verify", {"session": session, "slots": [{"text": other, "kind": "tool_result"}]})
    assert clean.json()["blocking"] == []


# --- a value holding a backslash, on a line that is no line of JSON -------------------------------------------------

# A value holding a backslash on a line that begins with a bracket or a quote but is no line of JSON (a log line's
# prefix, a CSV row), and in JSON whose string holds such a log line: each value is read whole, its tail never left in
# clear, and what is masked passes the final check. Each case: the line (`{k}` the key, `{v}` the value as written), the
# value (`{n}` a number of its own), and whether the line is JSON's, which writes the value's backslash as two.
BACKSLASHED = {
    "log-line": (r"[2026-12-17 10:00:01] connect {k}={v}", r"Xy\7kq{n}Lm", False),
    "csv-row": (r'"note","{k}={v}"', r"Xy\7kq{n}Lm", False),
    "log-line-backslash-first": (r"[INFO] {k}={v}", r"\Sec{n}Ret", False),
    "json-of-a-log-line": ('{{"stdout": "[2026-12-17 10:00:01] connect {k}={v}"}}', r"Qp\Zr{n}kq", True),
    "json-of-a-windows-path": ('{{"log": "[INFO] loaded {k}={v}"}}', r"C:\Users\alice{n}\id_rsa", True),
}


def _backslashed(case: str, key: str) -> tuple[str, str, str, str]:
    """The text of ``case`` for ``key``, the value as a rule reads it, the value as the text writes it, and the value's
    number, which only its tail holds."""
    line, value, in_json = BACKSLASHED[case]
    number = str(582000 + next(_SERIAL))
    value = value.format(n=number)
    written = json.dumps(value)[1:-1] if in_json else value
    return line.format(k=key, v=written), value, written, number


@pytest.mark.parametrize("streamed", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize("protocol", ["chat", "responses", "anthropic", "gemini"])
@pytest.mark.parametrize("data", ["", "-strict"], ids=["default", "strict"])
@pytest.mark.parametrize("case", BACKSLASHED)
@pytest.mark.parametrize("kind", RULES)
def test_a_value_holding_a_backslash_on_a_line_that_is_no_jsons_is_masked_whole(
    mediators, kind, case, data, protocol, streamed
):
    """A tool's output holding the line, on every protocol, streamed and whole, in strict data mode too: the request
    leaves, the value masked whole as the rule's type, no part of it after the backslash in what leaves. In strict data
    mode a rule that only masks sees the Windows path's value masked inside its line masked whole, as before this
    reading: that case alone is not asked for the rule's type."""
    _, key = RULES[kind]
    text, value, _, number = _backslashed(case, key)
    mediator = mediators[kind + data]
    prepared = _prepared(mediator, protocol, Texts(result=text), streamed=streamed)
    assert prepared.block_reason is None and prepared.mode == REWRITE
    assert number.encode() not in prepared.body
    entry = mediator.engine.vault.by_original(value)
    if not (kind == "masked" and data and case == "json-of-a-windows-path"):
        assert entry is not None and (entry.etype, entry.eclass) == ETYPES[kind]


@pytest.mark.parametrize("case", BACKSLASHED)
def test_a_value_holding_a_backslash_no_rule_names_leaves_as_it_was_written(mediators, case):
    mediator = mediators["none"]
    text, _, _, _ = _backslashed(case, "pin")
    prepared = _prepared(mediator, "responses", Texts(result=text))
    assert prepared.block_reason is None
    assert json.loads(prepared.body)["input"][2]["output"] == text


@pytest.mark.parametrize("case", BACKSLASHED)
def test_the_final_check_stops_a_secret_value_holding_a_backslash_left_in_clear_whole(mediators, case):
    """The verifier alone, and Claude Code's checked request: the value in clear stops it, named by its type and its
    whole length as the request writes it."""
    mediator = mediators["secret"]
    text, value, written, _ = _backslashed(case, "pin")
    result = mediator.verifier.verify([(text, SlotKind.TOOL_RESULT, False)], "cc:backslashed")
    [leak] = result.blocking
    expected = f"FIELD[{len(written)}]"
    assert (leak.etype, leak.eclass, leak.rule, leak.preview) == ("FIELD", EntityClass.SECRET, "field:pin", expected)
    assert value not in repr(result) and written not in repr(result)
    text, _, written, _ = _backslashed(case, "pin")
    stopped = _checked(mediator, _claude_code(output=text))
    assert stopped.block_reason == f"{STOPPED}FIELD[{len(written)}]"


@pytest.mark.parametrize("case", BACKSLASHED)
@pytest.mark.parametrize("kind", RULES)
def test_the_plugins_mask_masks_a_value_holding_a_backslash_whole_and_its_text_passes_verify(plugin, kind, case):
    _, key = RULES[kind]
    text, value, _, number = _backslashed(case, key)
    session = _session("backslashed", kind, case)
    answer = plugin.post("mask", {"session": session, "items": [{"text": text, "kind": "tool_result", "tool": "Bash"}]})
    assert answer.status_code == 200, answer.text
    [item] = answer.json()["items"]
    assert number not in item["text"]
    entry = plugin.built.engine.vault.by_original(value)
    assert entry is not None and (entry.etype, entry.eclass) == ETYPES[kind]
    checked = plugin.post("verify", {"session": session, "slots": [{"text": item["text"], "kind": "tool_result"}]})
    assert checked.status_code == 200 and checked.json()["blocking"] == []


@pytest.mark.parametrize("line", [r"pin:\n", r"PIN:\r\nnext", r"- pin:\nnext"])
def test_a_key_heading_its_line_then_an_escape_with_no_blank_reads_nothing(mediators, line):
    """`pin:` then a line break written as an escape: no value, so nothing is masked or stopped."""
    mediator = mediators["secret"]
    prepared = _prepared(mediator, "responses", Texts(result=line))
    assert prepared.block_reason is None
    assert json.loads(prepared.body)["input"][2]["output"] == line
    assert mediator.verifier.verify([(line, SlotKind.TOOL_RESULT, False)], "gw|escape").blocking == []


# --- a value holding an escape that does not end it, on a line of JSON -----------------------------------------------

# JSON lines, a document on each line (a log's), are read as written, not as one document: on such a line a value stops
# only at an escape that ends it once read (a line break, a tab, a quote). An escape whose character a value goes on
# after, PHP's `\/` for a slash or Python's for a letter past ASCII (`\u` and four hex digits), is the value's: it is
# masked whole, its tail never left in clear, and what is masked passes the final check. Each case: the message of the
# log's first line (`{k}` the key, `{v}` the value as written) and the value as written (`{n}` a number of its own,
# which only its tail holds).
JSON_LINES = '{{"level":"info","msg":"{message}"}}\n{{"level":"info","msg":"done"}}'
ESCAPED_IN_JSON = {
    "json-lines-escaped-slash": ("auth ok {k}={v}", r"Hn4\/Lq{n}+Vd=="),
    "json-lines-escaped-letter": ("user {k}={v}", "Jos\\u00e9{n}Ry"),
}


def _escaped(case: str, key: str) -> tuple[str, str, str, str]:
    """The log of ``case`` for ``key``, its first line's message and the value as the log writes them, and the value's
    number, which only its tail holds."""
    message, value = ESCAPED_IN_JSON[case]
    number = str(583000 + next(_SERIAL))
    written = value.format(n=number)
    message = message.format(k=key, v=written)
    return JSON_LINES.format(message=message), message, written, number


@pytest.mark.parametrize("streamed", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize("protocol", ["chat", "responses", "anthropic", "gemini"])
@pytest.mark.parametrize("data", ["", "-strict"], ids=["default", "strict"])
@pytest.mark.parametrize("case", ESCAPED_IN_JSON)
@pytest.mark.parametrize("kind", RULES)
def test_a_value_holding_an_escape_that_does_not_end_it_on_a_line_of_json_is_masked_whole(
    mediators, kind, case, data, protocol, streamed
):
    """A tool's output of JSON lines, on every protocol, streamed and whole, in strict data mode too: the request
    leaves, the value masked whole as the rule's type, its fake in what leaves and no part of it after the escape. In
    strict data mode a rule that only masks sees the message, whose one structure is the lone pair, masked whole as
    data, the value inside it (as the Windows path's above)."""
    _, key = RULES[kind]
    text, message, written, number = _escaped(case, key)
    mediator = mediators[kind + data]
    prepared = _prepared(mediator, protocol, Texts(result=text), streamed=streamed)
    assert prepared.block_reason is None and prepared.mode == REWRITE
    assert number.encode() not in prepared.body
    if kind == "masked" and data:
        entry = mediator.engine.vault.by_original(message)
        assert entry is not None and (entry.etype, entry.eclass) == ("DATA", EntityClass.STRUCT)
    else:
        entry = mediator.engine.vault.by_original(written)
        assert entry is not None and (entry.etype, entry.eclass) == ETYPES[kind]
    assert entry.surrogate.encode() in prepared.body


@pytest.mark.parametrize("case", ESCAPED_IN_JSON)
@pytest.mark.parametrize("kind", RULES)
def test_a_value_holding_an_escape_that_does_not_end_it_is_masked_whole_in_a_persons_message(mediators, kind, case):
    """JSON lines pasted into a person's message: the value masked whole, no part of it after the escape leaves."""
    _, key = RULES[kind]
    text, _, written, number = _escaped(case, key)
    mediator = mediators[kind]
    prepared = _prepared(mediator, "responses", Texts(user=text))
    assert prepared.block_reason is None and number.encode() not in prepared.body
    assert _fake(mediator, written).encode() in prepared.body


@pytest.mark.parametrize("case", ESCAPED_IN_JSON)
def test_the_final_check_stops_a_secret_value_holding_an_escape_on_a_line_of_json_whole(mediators, case):
    """The verifier alone, and Claude Code's checked request: the value in clear stops it, named by its type and among
    what it names its whole length as the request writes it, never the value."""
    mediator = mediators["secret"]
    text, _, written, number = _escaped(case, "pin")
    result = mediator.verifier.verify([(text, SlotKind.TOOL_RESULT, False)], "cc:escaped")
    assert result.blocking
    assert {(leak.etype, leak.eclass, leak.rule) for leak in result.blocking} == {
        ("FIELD", EntityClass.SECRET, "field:pin")
    }
    assert f"FIELD[{len(written)}]" in [leak.preview for leak in result.blocking]
    assert written not in repr(result) and number not in repr(result)
    text, _, written, _ = _escaped(case, "pin")
    stopped = _checked(mediator, _claude_code(output=text))
    assert stopped.block_reason is not None and stopped.block_reason.startswith(STOPPED)
    assert f"FIELD[{len(written)}]" in stopped.block_reason.removeprefix(STOPPED).split(", ")


@pytest.mark.parametrize("case", ESCAPED_IN_JSON)
@pytest.mark.parametrize("kind", RULES)
def test_the_plugins_mask_masks_a_value_holding_an_escape_on_a_line_of_json_whole_and_its_text_passes_verify(
    plugin, kind, case
):
    _, key = RULES[kind]
    text, _, written, number = _escaped(case, key)
    session = _session("escaped", kind, case)
    answer = plugin.post("mask", {"session": session, "items": [{"text": text, "kind": "tool_result", "tool": "Bash"}]})
    assert answer.status_code == 200, answer.text
    [item] = answer.json()["items"]
    assert number not in item["text"]
    entry = plugin.built.engine.vault.by_original(written)
    assert entry is not None and entry.surrogate in item["text"] and (entry.etype, entry.eclass) == ETYPES[kind]
    checked = plugin.post("verify", {"session": session, "slots": [{"text": item["text"], "kind": "tool_result"}]})
    assert checked.status_code == 200 and checked.json()["blocking"] == []


# --- above 2,000,000 characters --------------------------------------------------------------------------------------

BIG = 2_100_000


def _big(lines: list[str]) -> str:
    """A tool's output of more than 2,000,000 characters, a log's, with ``lines`` among its lines: at its start, spread
    through it and at its end."""
    filler = [
        f"2026-12-17 10:{i % 60:02d}:{i % 59:02d} INFO worker-{i % 17} printed job {i} on tray {i % 3}\n"
        for i in range(64)
    ]
    block = "".join(filler)
    count = BIG // len(block) + 1
    parts: list[str] = []
    every = max(1, count // max(1, len(lines) - 1))
    waiting = list(lines)
    for i in range(count):
        if waiting and i % every == 0:
            parts.append(waiting.pop(0) + "\n")
        parts.append(block)
    parts += [line + "\n" for line in waiting]
    text = "".join(parts)
    assert len(text) > BIG
    return text


def _values(kind: str) -> dict[str, str]:
    """A value of its own for each form, of the rule's kind."""
    return {form: _value(kind) for form in FORMS}


@pytest.mark.parametrize("streamed", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize("kind", RULES)
def test_above_two_million_characters_a_key_a_rule_names_is_masked_in_each_form(mediators, kind, streamed):
    _, key = RULES[kind]
    mediator = mediators[kind]
    values = _values(kind)
    text = _big([_written(form, key, value) for form, value in values.items()])
    prepared = _prepared(mediator, "anthropic", Texts(result=text), streamed=streamed)
    assert prepared.block_reason is None and prepared.mode == REWRITE
    left = [form for form, value in values.items() if value.encode() in prepared.body]
    assert left == []
    for value in values.values():
        assert _fake(mediator, value).encode() in prepared.body


def test_above_two_million_characters_the_final_check_stops_a_secret_key_in_each_form_left_in_clear(mediators):
    values = _values("secret")
    text = _big([_written(form, "pin", value) for form, value in values.items()])
    result = mediators["secret"].verifier.verify([(text, SlotKind.TOOL_RESULT, False)], "cc:big")
    assert sorted(leak.preview for leak in result.blocking) == ["FIELD[6]"] * len(FORMS)
    assert not any(value in repr(result) for value in values.values())


@pytest.mark.parametrize("rules", ["none", "secret"], ids=["no-rules", "a-rule-for-another-key"])
def test_above_two_million_characters_a_text_no_rule_names_a_key_of_leaves_as_it_was_written(mediators, rules):
    mediator = mediators[rules]
    text = _big([_written(form, "badge", value) for form, value in _values("masked").items()])
    prepared = _prepared(mediator, "responses", Texts(result=text))
    assert prepared.block_reason is None
    assert json.loads(prepared.body)["input"][2]["output"] == text
    assert mediator.verifier.verify([(text, SlotKind.TOOL_RESULT, False)], "cc:big").blocking == []


@pytest.mark.parametrize("kind", RULES)
def test_above_two_million_characters_the_plugins_mask_masks_a_key_a_rule_names_in_each_form(plugin, kind):
    """``/mask`` of a tool's output of more than 2,000,000 characters: each value masked, as its rule's type, and the
    masked text passes ``/verify``."""
    _, key = RULES[kind]
    values = _values(kind)
    session = _session("mask", "big", kind)
    text = _big([_written(form, key, value) for form, value in values.items()])
    answer = plugin.post("mask", {"session": session, "items": [{"text": text, "kind": "tool_result", "tool": "Bash"}]})
    assert answer.status_code == 200, answer.status_code
    [item] = answer.json()["items"]
    assert [form for form, value in values.items() if value in item["text"]] == []
    for value in values.values():
        entry = plugin.built.engine.vault.by_original(value)
        assert entry is not None and entry.surrogate in item["text"] and (entry.etype, entry.eclass) == ETYPES[kind]
    checked = plugin.post("verify", {"session": session, "slots": [{"text": item["text"], "kind": "tool_result"}]})
    assert checked.status_code == 200 and checked.json()["blocking"] == []


def test_above_two_million_characters_the_plugins_verify_stops_a_secret_key_in_each_form_left_in_clear(plugin):
    """``/verify`` of a tool's output of more than 2,000,000 characters holding the secrets in clear: each blocks,
    named by its type and length, never its value; the same text with keys no rule names passes."""
    session = _session("verify", "big")
    values = _values("secret")
    text = _big([_written(form, "pin", value) for form, value in values.items()])
    checked = plugin.post("verify", {"session": session, "slots": [{"text": text, "kind": "tool_result"}]})
    assert checked.status_code == 200, checked.status_code
    blocking = [(b["type"], b["kind"], b["preview"]) for b in checked.json()["blocking"]]
    assert blocking == [("FIELD", "tool_result", "FIELD[6]")] * len(FORMS)
    assert not any(value in checked.text for value in values.values())
    other = _big([_written(form, "shift", "night-north") for form in FORMS])
    clean = plugin.post("verify", {"session": session, "slots": [{"text": other, "kind": "tool_result"}]})
    assert clean.status_code == 200 and clean.json()["blocking"] == []
