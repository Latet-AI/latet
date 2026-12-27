"""tests/hang_watch.py, run in a pytest of its own: a test that never ends is named with the stack of every thread,
and the run ends; without LATET_TEST_HANG_SECONDS it watches nothing."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

TESTS = {
    "sync": "import time\n\n\ndef test_quick():\n    pass\n\n\ndef test_stuck():\n    time.sleep(300)\n",
    "async": "import asyncio\n\n\ndef test_quick():\n    pass\n\n\nasync def test_stuck():\n    await asyncio.sleep(300)\n",
    "slow": "import time\n\n\ndef test_slow():\n    time.sleep(3)\n",
    "teardown": (
        "import time\n\nimport pytest\n\n\n@pytest.fixture\ndef held():\n    yield\n    time.sleep(300)\n\n\n"
        "def test_failed(held):\n    assert 1 == 2, 'what really failed'\n"
    ),
}


def _pytest(folder: Path, kind: str, seconds: str | None) -> subprocess.CompletedProcess[str]:
    (folder / "pytest.ini").write_text("[pytest]\nasyncio_mode = auto\n", encoding="utf-8")
    (folder / "test_hang.py").write_text(TESTS[kind], encoding="utf-8")
    env = {name: value for name, value in os.environ.items() if name != "LATET_TEST_HANG_SECONDS"}
    env["PYTHONPATH"] = str(ROOT)
    if seconds is not None:
        env["LATET_TEST_HANG_SECONDS"] = seconds
    command = [sys.executable, "-m", "pytest", "-q", "-p", "tests.hang_watch", "-p", "no:cacheprovider", "test_hang.py"]
    return subprocess.run(command, cwd=folder, env=env, capture_output=True, text=True, timeout=90)


@pytest.mark.parametrize("kind", ["sync", "async"])
def test_a_test_that_does_not_end_is_named_with_every_thread_s_stack_and_the_run_ends(tmp_path, kind):
    run = _pytest(tmp_path, kind, "1")
    assert run.returncode == 1, run
    assert "test_hang.py::test_stuck is still running 1 s after it began" in run.stderr, run
    assert "test_quick" not in run.stderr
    assert "Thread 0x" in run.stderr or "Current thread 0x" in run.stderr, run
    if kind == "sync":
        assert 'test_hang.py", line 9 in test_stuck' in run.stderr, run


def test_a_test_that_failed_and_does_not_end_in_its_teardown_has_its_failure_written_first(tmp_path):
    run = _pytest(tmp_path, "teardown", "1")
    assert run.returncode == 1, run
    assert "test_hang.py::test_failed is still running 1 s after it began" in run.stderr, run
    failure = run.stderr.index("It had already failed:")
    assert "what really failed" in run.stderr[failure:] and failure < run.stderr.index("Thread 0x"), run


def test_a_test_that_does_not_end_without_failing_has_no_failure_written(tmp_path):
    run = _pytest(tmp_path, "sync", "1")
    assert run.returncode == 1 and "still running" in run.stderr, run
    assert "already failed" not in run.stderr, run


def test_without_the_setting_a_test_runs_as_long_as_it_takes(tmp_path):
    run = _pytest(tmp_path, "slow", None)
    assert run.returncode == 0, run
    assert "still running" not in run.stderr
