"""A value or a file that is not YAML, given to a command: one sentence says where the mistake is, and nothing of what
was written, which may be a secret. PyYAML's own words quote the line, a tag or an anchor whole."""

from __future__ import annotations

import pytest
import typer

from latet.config import config_path

from .conftest import run_cli
from .test_server_admin_cli import admin  # noqa: F401 - the administration API's stand-in

SECRET = "hunter2-falcon"
NOT_YAML = {
    "not-closed": (f"{{value: {SECRET}", "column"),
    "quote": (f'"{SECRET}', "column"),
    "tag": (f"!{SECRET}", "column 1"),
    "alias": (f"*{SECRET}", "aliases"),
    "character": (f"{SECRET}\x07", "column"),
    "nested": ("[" * 3000 + SECRET, "nested too deep"),
}
given = pytest.mark.parametrize(("text", "said"), NOT_YAML.values(), ids=NOT_YAML)


def _one_sentence(done, *said: str) -> None:
    words = " ".join(done.output.replace("\u2502", " ").split())
    assert done.exit_code != 0 and isinstance(done.exception, SystemExit), repr(done.exception)  # never a traceback
    assert SECRET not in words and "Traceback" not in words, words
    assert all(each in words for each in said), words


@given
@pytest.mark.parametrize("command", [("set", "pii"), ("add", "terms"), ("remove", "terms")], ids=" ".join)
def test_a_value_that_is_not_yaml_is_said_by_its_place(computer, text, said, command):
    done = run_cli("config", *command, text)
    _one_sentence(done, "not valid YAML", said)
    assert done.exit_code == 2 and not config_path().exists()


@given
@pytest.mark.parametrize(
    "command",
    [("set", "history"), ("add", "upstreams"), ("remove", "upstreams")],
    ids=" ".join,
)
def test_a_servers_value_that_is_not_yaml_is_said_by_its_place(admin, text, said, command):  # noqa: F811
    done = run_cli("server", "config", *command, text)
    _one_sentence(done, "not valid YAML", said)
    assert done.exit_code == 2 and all(method == "GET" for method, _, _ in admin.calls)


@given
@pytest.mark.parametrize("command", [("rules", "test"), ("rules", "add"), ("config", "validate")], ids=" ".join)
def test_a_file_that_is_not_yaml_is_said_by_its_place(computer, text, said, command):
    file = computer / "mine.yaml"
    file.write_text(f"# mine\n{text}", "utf-8")
    _one_sentence(run_cli(*command, str(file)), "not valid YAML", said, *(["line 2"] if "column" in said else []))


@pytest.mark.parametrize("command", [("rules", "test"), ("rules", "add"), ("config", "validate"), ("rules", "import")],
                         ids=" ".join)  # fmt: skip
def test_a_file_that_is_not_utf_8_is_said_by_its_line(computer, command):
    """Notepad's "ANSI", for one."""
    file = computer / "mine.yaml"
    file.write_bytes(f"# mine\n# {SECRET}\xe8\n".encode("cp1252"))
    _one_sentence(run_cli(*command, str(file)), "not UTF-8 text (line 2)")


@given
def test_an_api_keys_rules_file_that_is_not_yaml_is_said_by_its_place(admin, computer, text, said):  # noqa: F811
    file = computer / "mine.yaml"
    file.write_text(text, "utf-8")
    _one_sentence(run_cli("server", "rules", "--key", "Billing CI", "add", str(file)), "not valid YAML", said)


@given
@pytest.mark.parametrize(
    "command",
    [("config", "set", "profile", "max"), ("status",), ("stop",)],
    ids=" ".join,
)
def test_a_config_yaml_that_is_not_yaml_stops_a_command_in_one_sentence(computer, text, said, command):
    config_path().parent.mkdir(parents=True)
    config_path().write_text(text, "utf-8")
    _one_sentence(run_cli(*command), "config.yaml is not valid YAML", said)
    assert config_path().read_text("utf-8") == text


@pytest.mark.parametrize("command", [("config", "get"), ("status",)], ids=" ".join)
def test_a_config_yaml_that_is_not_settings_or_not_text_stops_a_command_in_one_sentence(computer, command):
    config_path().parent.mkdir(parents=True)
    config_path().write_text(f"profile: {SECRET}\n", "utf-8")
    _one_sentence(run_cli(*command), "config.yaml is not valid settings: profile")
    config_path().write_bytes(f"# {SECRET}\xe8\n".encode("cp1252"))
    _one_sentence(run_cli(*command), "config.yaml is not valid YAML: not UTF-8 text (line 1)")


@pytest.mark.parametrize("whose", ["the backup's", "this computer's"])
@given
def test_a_restore_says_by_its_place_what_is_not_yaml(computer, capsys, text, said, whose):
    """In the settings of the backup, or in this computer's own config.yaml, whose port is kept: nothing is restored."""
    from latet.cli.backup import _restored_config

    config_path().parent.mkdir(parents=True)
    config_path().write_text(text if whose == "this computer's" else "port: 6001\n", "utf-8")
    with pytest.raises(typer.Exit) as ended:
        _restored_config(text.encode() if whose == "the backup's" else b"profile: max\n", [])
    shown = capsys.readouterr()
    words = " ".join((shown.out + shown.err).split())
    assert ended.value.exit_code == 1 and words.startswith("Nothing was restored: ") and said in words
    assert SECRET not in words and ("config.yaml" in words) == (whose == "this computer's")
