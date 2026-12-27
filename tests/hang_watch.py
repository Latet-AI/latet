"""A watch on the test that runs, on when LATET_TEST_HANG_SECONDS is set, as CI sets it: a test still running that
many seconds after it began, the setup and teardown of its fixtures included, has its id and the stack of every
thread written to the terminal, and the run ends there with exit status 1. Without it a test that never ends leaves
nothing in a CI log, as `pytest -q` names no test and GitHub stops a job only after six hours: on PR
Latet-AI/latet#26, server (3.14) printed nothing in 2 h 44 min, where server (3.13) printed its first line after two
minutes.

One thread watches the whole run, started before the first test, so that a test comparing the threads before and
after it does not see it, and named so that no count of Latet's own threads (`latet-...`) takes it in. It writes to
a copy of the standard error made before any test's capture holds it. A test that holds the interpreter's lock
forever stops this thread too: CI's limit on a job's minutes ends that run.

A test that failed and then does not end in the teardown of its fixtures (a request it left waiting, which the end
of its fixtures waits for) has its failure written first: the run ends before pytest reports it."""

from __future__ import annotations

import faulthandler
import os
import threading
import time

import pytest

SECONDS = "LATET_TEST_HANG_SECONDS"

_seconds = 0.0
_terminal = -1
_running: tuple[str, float] | None = None  # the running test's id, and when it began
_failed = ""  # what the running test's setup or call reported, when it failed


def pytest_configure(config: pytest.Config) -> None:
    global _seconds, _terminal
    _seconds = float(os.environ.get(SECONDS) or 0)
    if _seconds > 0:
        _terminal = os.dup(2)
        threading.Thread(target=_watch, name="test-hang-watch", daemon=True).start()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item: pytest.Item, nextitem: pytest.Item | None):
    global _running, _failed
    _failed = ""
    _running = (item.nodeid, time.monotonic())
    try:
        return (yield)
    finally:
        _running = None
        _failed = ""


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]):
    global _failed
    report = yield
    if report.failed and report.when != "teardown":
        _failed = report.longreprtext
    return report


def _watch() -> None:
    while True:
        time.sleep(min(1.0, _seconds / 4))
        running, failed = _running, _failed
        if running is not None and time.monotonic() - running[1] > _seconds:
            os.write(
                _terminal,
                f"\n\n{running[0]} is still running {_seconds:g} s after it began: the stack of every thread "
                "follows, and the run ends here.\n\n".encode(),
            )
            if failed:
                os.write(_terminal, f"It had already failed:\n\n{failed}\n\n".encode(errors="replace"))
            faulthandler.dump_traceback(file=_terminal, all_threads=True)
            os._exit(1)
