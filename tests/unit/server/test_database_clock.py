"""PostgreSQL's clock as an instance last read it (``latet.server.space_parts.DatabaseClock``): a reading older than the
time it holds by ``CLOCK_CROSSING`` at most is two readings that crossed (the one that read first ending last), and is
not taken, whatever order they are told in; one older by more is the database's clock set back (a failover to a node
behind it, a correction), and is taken, so that the space follows the database rather than staying ahead of it by the
step. A seed that is not the database's (``provisional``: the company's, this machine's time until the first read)
gives way to the first reading, whatever its time, and holds from then on."""

from datetime import UTC, datetime, timedelta

import pytest

from latet.server.space_parts import CLOCK_CROSSING, DatabaseClock

READ = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)


def test_an_older_time_is_not_taken():
    clock = DatabaseClock(READ)
    clock.seen(READ - timedelta(seconds=1))  # a reading that read first and ended last
    assert clock() >= READ
    clock.seen(READ + timedelta(hours=1))  # a newer one is taken
    assert clock() >= READ + timedelta(hours=1)
    clock.seen(READ + timedelta(hours=1) - CLOCK_CROSSING / 2)
    assert clock() >= READ + timedelta(hours=1)


def test_a_time_the_clock_cannot_use_is_not_taken():
    clock = DatabaseClock(READ)
    clock.seen(datetime(2027, 1, 1))  # no zone: not the database's
    clock.seen("2027-01-01T00:00:00+00:00")  # type: ignore[arg-type]
    assert READ <= clock() < READ + timedelta(hours=1)
    with pytest.raises(ValueError, match="with its zone"):
        DatabaseClock(datetime(2026, 12, 7))


def test_a_provisional_seed_takes_an_older_first_reading_and_then_holds():
    """The company's clock starts from this machine's time, here a day ahead of the database's: the first reading
    replaces it though it is older, and from then on an older reading that crossed a newer one is not taken."""
    clock = DatabaseClock(READ + timedelta(days=1), provisional=True)
    clock.seen(READ)
    assert READ <= clock() < READ + timedelta(hours=1)
    clock.seen(READ - timedelta(seconds=1))
    assert clock() >= READ
    clock.seen(READ + timedelta(minutes=5))
    assert clock() >= READ + timedelta(minutes=5)


def test_a_seed_read_from_the_database_holds_against_a_reading_that_crossed_it():
    clock = DatabaseClock(READ)  # not provisional: the database's own time
    clock.seen(READ - CLOCK_CROSSING / 2)  # within the bound: a reading that read before the seed and ended after it
    assert clock() >= READ


def test_the_database_s_clock_set_back_by_more_than_the_bound_is_followed():
    """A failover to a node whose clock is two minutes behind: the next reading is older than the time held by more
    than two readings that crossed ever are, and is taken, so that the space's cards and approvals are stamped by the
    database's time again, never two minutes ahead of it until it catches up; the clock carries on from there, and a
    reading that crossed it is again not taken."""
    clock = DatabaseClock(READ)
    back = READ - 2 * CLOCK_CROSSING
    clock.seen(back)
    assert back <= clock() < READ - CLOCK_CROSSING
    clock.seen(back - CLOCK_CROSSING / 2)  # a reading that crossed the one set back: not taken
    assert clock() >= back
    clock.seen(back + timedelta(seconds=1))  # newer: taken, as ever
    assert clock() >= back + timedelta(seconds=1)
