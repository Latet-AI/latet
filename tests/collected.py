"""Python's collections of memory, in a test that times the event loop, as a Latet server runs them: what the test run
held before is set aside (``gc.freeze``), as an instance sets aside what it opened when it starts
(``latet.server.instance``), and only what the timed work makes is collected while it runs.

A full collection visits every object the process holds, and every thread waits for it. In one pytest of the whole suite
those are the objects of every test before: 883,000 once the suite is collected, before any test runs, which a full
collection takes 0.21 s to visit on the developer's computer. One that came in a timed part on 0.18.2's CI (GitHub's
Linux runner, Python 3.12) held it about a second, whatever the work: a small answer that takes 0.01 s on the
developer's computer took 1.04 s, then 1.30 s, and the event loop, whose turns take under 0.1 s there while megabytes
are restored off it, waited 0.97 s, then 0.86 s. Python 3.12 runs a young collection after 700 allocations where 3.13
waits for 2,000: on the developer's computer a full collection came in the small answer's time in 3 runs of 10 on 3.12,
in none of 20 on 3.13."""

import contextlib
import gc
from collections.abc import Iterator


@contextlib.contextmanager
def as_a_server_is() -> Iterator[None]:
    """While it is entered, what the process held when it was entered is in no collection, and the garbage among it is
    collected first. What is made inside it is collected as ever: a collection that the timed work brings about still
    comes in its time, and so does any work that holds the event loop."""
    gc.collect()
    gc.freeze()
    try:
        yield
    finally:
        gc.unfreeze()
