"""The e2e suite runs under the runtime send guard (``tests/request_send_guard.py``, RC-REC-8): a provider request
Latet's code makes without the transport's token fails the test. Several of its modules share a stub model."""

import pytest

from ..request_send_guard import no_unguarded_send, send_guard
from .fake_upstream import FakeUpstream

__all__ = ["no_unguarded_send", "send_guard"]


@pytest.fixture(scope="module")
def module_upstream():
    """A stub model on 127.0.0.1 for the module's tests, which says back what it got."""
    fake = FakeUpstream().start()
    yield fake
    fake.stop()
