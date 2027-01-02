"""What `latet doctor` says of the daemon and of local name detection, right after an install and later."""

import json
from types import SimpleNamespace

import pytest

from latet.config import Config, Profile, data_dir, load_config, save_config
from latet.doctor import checks
from latet.service import autostart, daemon


@pytest.fixture
def stopped(computer, monkeypatch):
    """No daemon running here, Latet not started at login, outside the container."""
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(False))
    monkeypatch.setattr(autostart, "installed", lambda: False)
    monkeypatch.setattr("latet.config.in_container", lambda: False)
    return computer


@pytest.mark.parametrize(
    ("reason", "finding", "level", "named"),
    [
        ("reserved by Windows (5241-5340)", "held", checks.FAIL, True),
        ("free", "at-risk", checks.WARN, True),
        ("latet", "at-risk", checks.WARN, True),
        ("free", "reserved", checks.OK, False),
        ("free", "safe", checks.OK, False),
        ("in use by another program", "safe", checks.FAIL, False),
    ],
)
def test_doctor_fails_on_a_held_port_and_warns_on_one_at_risk(computer, monkeypatch, reason, finding, level, named):
    from latet.service import ports

    monkeypatch.delenv("LATET_PORT", raising=False)
    usable = reason in ("free", "latet")
    monkeypatch.setattr(ports, "probe", lambda port: ports.PortState(port, usable, reason))
    monkeypatch.setattr(ports, "reservation", lambda port: finding)
    (check,) = checks.check_port()
    assert check.status == level
    assert ("latet reserve-port" in check.detail) is named
    if reason == "in use by another program":
        assert "latet global-install" in check.detail


def test_doctor_names_latet_port_where_it_sets_a_port_windows_holds(computer, monkeypatch):
    """`latet reserve-port` never moves a port that LATET_PORT sets: the advice is to choose another one there."""
    from latet.service import ports

    monkeypatch.setenv("LATET_PORT", "5283")
    monkeypatch.setattr(ports, "probe", lambda port: ports.PortState(port, False, "reserved by Windows (5241-5340)"))
    monkeypatch.setattr(ports, "reservation", lambda port: "held")
    (check,) = checks.check_port()
    assert check.status == checks.FAIL
    assert "LATET_PORT" in check.detail
    assert "latet reserve-port" not in check.detail


def _coded(message):
    """A message's code and parameters, as the dashboard words it (a parameter that is a message: its own pair); None
    for one with no code."""
    code = getattr(message, "code", None)
    if code is None:
        return None
    params = getattr(message, "params", {})
    return code, {name: _coded(value) if hasattr(value, "code") else value for name, value in params.items()}


HELD = "reserved by Windows (5241-5340)"
RESERVED = ("port-reserved", {"start": "5241", "end": "5340"})


@pytest.mark.parametrize(
    ("reason", "finding", "env", "code", "english"),
    [
        ("free", "safe", None, ("port-free", {"port": "5283"}), "5283 is free"),
        ("latet", "reserved", None, ("port-latet", {"port": "5283"}), "5283, in use by Latet"),
        (
            "free",
            "at-risk",
            None,
            ("port-free-at-risk", {"port": "5283"}),
            "5283 is free, and Windows may take it when it starts: `latet reserve-port` reserves it for Latet",
        ),
        (
            "latet",
            "at-risk",
            None,
            ("port-latet-at-risk", {"port": "5283"}),
            "5283, in use by Latet, and Windows may take it when it starts: `latet reserve-port` reserves it for Latet",
        ),
        (
            HELD,
            "held",
            None,
            ("port-held", {"port": "5283", "reason": RESERVED}),
            "5283 is reserved by Windows (5241-5340): `latet reserve-port` moves Latet to a free port and reserves it",
        ),
        (
            HELD,
            "held",
            "5283",
            ("port-held-by-env", {"port": "5283", "reason": RESERVED}),
            "5283 is reserved by Windows (5241-5340), and the port comes from LATET_PORT: set LATET_PORT to a port "
            "Windows does not hold",
        ),
        (
            "in use by another program",
            "safe",
            None,
            ("port-unusable", {"port": "5283", "reason": ("port-in-use", {})}),
            "5283 is in use by another program: `latet global-install` moves Latet to a free port",
        ),
        (
            "in use by another account's Latet",
            "safe",
            None,
            ("port-unusable", {"port": "5283", "reason": ("port-anothers-latet", {})}),
            "5283 is in use by another account's Latet: `latet global-install` moves Latet to a free port",
        ),
        (
            "not allowed",
            "safe",
            None,
            ("port-unusable", {"port": "5283", "reason": ("port-not-allowed", {})}),
            "5283 is not allowed: `latet global-install` moves Latet to a free port",
        ),
        (  # a reason this Latet does not know: its English alone, never English words as a parameter
            "something new",
            "safe",
            None,
            None,
            "5283 is something new: `latet global-install` moves Latet to a free port",
        ),
    ],
    ids=[
        "free",
        "latet",
        "free-at-risk",
        "latet-at-risk",
        "held",
        "held-by-latet-port",
        "in-use",
        "anothers-latet",
        "not-allowed",
        "unknown",
    ],
)
def test_each_port_check_has_its_code_for_the_dashboard_and_the_same_english(
    computer, monkeypatch, reason, finding, env, code, english
):
    """Protected agents words the port check in the reader's language; `latet doctor` says the same English. The
    port's reason ("in use by another program", Windows' range) is a message of its own, the range's numbers its
    parameters."""
    from latet.service import ports

    if env is None:
        monkeypatch.delenv("LATET_PORT", raising=False)
    else:
        monkeypatch.setenv("LATET_PORT", env)
    usable = reason in ("free", "latet")
    monkeypatch.setattr(ports, "probe", lambda port: ports.PortState(5283, usable, reason))
    monkeypatch.setattr(ports, "reservation", lambda port: finding)
    (check,) = checks.check_port()
    assert (check.title, _coded(check.title)) == ("Port", ("check-port", {}))
    assert check.detail == english
    assert _coded(check.detail) == code


def test_the_masking_self_test_has_its_code_for_the_dashboard_and_the_same_english(computer, monkeypatch):
    (check,) = checks.check_engine()
    assert check.status == checks.OK
    assert (check.title, _coded(check.title)) == ("Masking self-test", ("check-masking", {}))
    profile = str(load_config().profile)
    count = check.detail.split(" values masked and restored (")[0]
    assert check.detail == f"{count} values masked and restored ({profile} profile)"
    assert _coded(check.detail) == ("engine-ok", {"count": count, "profile": (f"profile-{profile}", {})})
    assert int(count) >= 3


def test_a_failed_masking_self_test_has_its_code_for_the_dashboard_and_the_same_english(computer, monkeypatch):
    """Neither failure counts words in the parameters: the count is a number, the words around it the language's."""
    from latet.engine import build as building
    from latet.engine import rehydrate

    monkeypatch.setattr(rehydrate, "restore_text", lambda text, restores: ("not the original", None))
    (check,) = checks.check_engine()
    assert (check.status, check.detail) == (checks.FAIL, "restore did not give back the original")
    assert _coded(check.detail) == ("engine-restore-failed", {})
    unmasked = SimpleNamespace(mask=lambda text, slot: SimpleNamespace(text=text, replacements=[]))
    monkeypatch.setattr(building, "build", lambda *args, **kwargs: SimpleNamespace(masker=unmasked))
    (check,) = checks.check_engine()
    assert (check.status, check.detail) == (checks.FAIL, "3 canary value(s) not masked")
    assert _coded(check.detail) == ("engine-leaked", {"count": "3"})
    assert _coded(check.title) == ("check-masking", {})


def _daemon(found):
    return next(check for check in found if check.title == "Daemon")


def _routed(*agents):
    data_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    rows = {agent: {"integration": agent, "applied_at": 1.0} for agent in agents}
    (data_dir() / "integrations.json").write_text(json.dumps(rows), encoding="utf-8")


def test_a_stopped_daemon_is_a_warning_while_no_agent_goes_through_latet_for_good(stopped):
    """Right after the installer, nothing is routed through Latet yet and the wrappers start the daemon themselves:
    not running is no failure there."""
    check = _daemon(checks.check_daemon())
    assert check.status == checks.WARN
    assert "latet start" in check.detail and "latet claude" in check.detail


def test_a_stopped_daemon_fails_once_an_agent_goes_through_latet_for_good(stopped):
    _routed("codex")
    check = _daemon(checks.check_daemon())
    assert check.status == checks.FAIL
    assert "Codex" in check.detail and "latet start" in check.detail


def test_a_record_of_another_settings_folder_routes_nothing_through_the_daemon(stopped):
    """Latet applied Claude Code with another CLAUDE_CONFIG_DIR: the settings it uses now go elsewhere."""
    data_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    other = {
        "path": str(stopped / "elsewhere" / "settings.json"),
        "backup": None,
        "sha_before": None,
        "sha_after": None,
    }
    rows = {"claude": {"integration": "claude", "applied_at": 1.0, "files": [other]}}
    (data_dir() / "integrations.json").write_text(json.dumps(rows), encoding="utf-8")
    assert _daemon(checks.check_daemon()).status == checks.WARN


def test_a_stopped_daemon_fails_when_latet_starts_at_login(stopped, monkeypatch):
    monkeypatch.setattr(autostart, "installed", lambda: True)
    assert _daemon(checks.check_daemon()).status == checks.FAIL


def _names():
    found = checks.check_ner()
    assert [check.title for check in found] == ["Names"], found
    assert found[0].status == checks.OK
    return found[0].detail


def test_the_names_line_says_the_model_is_not_downloaded(computer, monkeypatch):
    from latet.engine.detectors import ner

    monkeypatch.setattr(ner, "runtime_available", lambda: True)
    monkeypatch.setattr(ner, "is_installed", lambda data, spec=ner.MODEL: False)
    detail = _names()
    assert "not looked for" in detail and "latet ner install" in detail


def test_the_names_line_says_the_extra_is_missing(computer, monkeypatch):
    from latet.engine.detectors import ner

    monkeypatch.setattr(ner, "runtime_available", lambda: False)
    monkeypatch.setattr(ner, "is_installed", lambda data, spec=ner.MODEL: False)
    detail = _names()
    assert "not looked for" in detail and "ner extra" in detail


@pytest.mark.parametrize(
    ("config", "said"),
    [
        (Config(), "in your prompts and attachments"),
        (Config(profile="max"), "everywhere"),
        (Config(ner="off"), "`ner: off`"),
        (Config(profile="secrets"), "secrets"),
    ],
    ids=["balanced", "max", "off", "secrets"],
)
def test_the_names_line_says_where_names_are_looked_for(computer, monkeypatch, config, said):
    from latet.config import config_path
    from latet.engine.detectors import ner

    save_config(config, config_path())
    monkeypatch.setattr(ner, "runtime_available", lambda: True)
    monkeypatch.setattr(ner, "is_installed", lambda data, spec=ner.MODEL: True)
    assert said in _names()


@pytest.mark.parametrize("profile", list(Profile))
def test_each_masking_profile_is_a_message_the_dashboard_names_as_its_rules_page_does(profile):
    said = checks._profile(profile)
    assert (said, _coded(said)) == (profile.value, (f"profile-{profile.value}", {}))
    assert type(str(said)) is str and str(said) == profile.value


def test_a_profile_latet_has_no_code_for_is_said_as_it_is():
    said = checks._profile("custom")
    assert said == "custom" and _coded(said) is None
