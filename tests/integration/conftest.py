"""What the tests that cross every path of Latet share: a test marked ``server`` needs PostgreSQL and Valkey on this
computer as the server's own tests do (``tests/server/conftest.py``: skipped without them, failed where they are required,
LATET_TEST_REQUIRE_SERVICES=1); the others need nothing."""

import pytest

from ..server.conftest import _unavailable, required, unmet


@pytest.fixture(autouse=True)
def _services(request):
    """A test marked ``server`` without the services answering: skipped saying why (failed where they are required);
    with one that answers and refuses it, failed saying why. A test of no mark is not asked."""
    if request.node.get_closest_marker("server") is None:
        return
    skipped, failed = _unavailable()
    if skipped:
        unmet(skipped)
    if failed:
        pytest.fail(failed, pytrace=False)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    """Every report of a test marked ``server``, through ``required``, with what its call raised."""
    report = yield
    if item.get_closest_marker("server") is not None:
        required(report, call.excinfo)
    return report
