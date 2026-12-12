"""What tests of a Latet server use, in E0b and in later parts: PostgreSQL and Valkey on this computer, an instance of
a server in a test's own schema and Valkey prefix (two sharing them, when a test asks for two), each instance's ear on
Valkey, a wait for what one instance publishes to reach another, and what the server logs meanwhile."""

from __future__ import annotations

import asyncio
import atexit
import contextlib
import functools
import io
import os
import shutil
import tempfile
import time
from collections.abc import AsyncIterator, Callable, Iterable, Iterator
from datetime import UTC, date, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any

import psycopg

from latet.server.app import Server, listen, open_server
from latet.server.db import Database, migrate
from latet.server.logs import configure_logging, saved
from latet.server.master import MasterKey
from latet.server.settings import ServerSettings

DATABASE = os.environ.get("LATET_TEST_DATABASE_URL", "")
VALKEY = os.environ.get("LATET_TEST_VALKEY_URL", "")
URL = "https://latet.acme.lan"


@contextlib.contextmanager
def role_catalog() -> Iterator[psycopg.Connection]:
    """Serialize shared database ACL updates while each test keeps its own role and schema."""
    with psycopg.connect(DATABASE, autocommit=True, connect_timeout=5) as admin, admin.transaction():
        admin.execute("SET LOCAL lock_timeout = '5s'")
        admin.execute("SELECT pg_advisory_xact_lock(1818326117, 1)")
        yield admin


@functools.cache
def master_key_file() -> Path:
    """The master key every test server of this run shares, in a file of its own, in a folder removed when the run ends
    (a test key, but a key file all the same), whatever its tests did."""
    folder = Path(tempfile.mkdtemp(prefix="latet-server-tests-"))
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    path = folder / "master.key"
    path.write_text(MasterKey.generate(), "utf-8")
    return path


def open_test_server(
    schema: str, prefix: str, *, clock: Callable[[], float] = time.time, url: str = URL, data: Path | None = None
) -> Server:
    """An instance of a Latet server in ``schema`` and ``prefix`` (the fixtures ``schema`` and ``prefix`` give a test
    its own, and remove them after it), the schema migrated first. Called again with the same two, it is another
    instance of the same server, with its own memory."""
    settings = ServerSettings(url=url, database_url=DATABASE, valkey_url=VALKEY, master_key_file=master_key_file())
    db = Database(DATABASE, schema=schema, max_size=1)
    try:
        migrate(db, master=MasterKey.load(settings))
    finally:
        db.close()
    return open_server(settings, clock=clock, schema=schema, prefix=prefix, data=data)


def close_test_server(server: Server) -> None:
    """Its connections closed. Its app's lifespan closes its spaces; a test that built some without one awaits
    ``server.spaces.close()`` first (``listening`` does)."""
    server.close()


@contextlib.asynccontextmanager
async def listening(*servers: Server) -> AsyncIterator[None]:
    """Each instance's ear on Valkey while it lasts (an app's lifespan starts it otherwise); their spaces closed after."""
    tasks = []
    for server in servers:
        server.listening = asyncio.Event()
        tasks.append(asyncio.create_task(listen(server)))
    try:
        for server in servers:
            await asyncio.wait_for(server.listening.wait(), 5)
        yield
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        for server in servers:
            await server.spaces.close()


@contextlib.contextmanager
def captured_logs(format: str = "json", level: str = "info") -> Iterator[io.StringIO]:
    """What the server logs while it lasts, as configure_logging writes it at ``level``; after it, the loggers, how
    warnings are shown and the hooks as they were (``latet.server.logs.saved``: the tests share one process)."""
    stream = io.StringIO()
    with saved():
        configure_logging("json" if format == "json" else "text", level, stream=stream)
        yield stream


async def until(check: Callable[[], object], seconds: float = 5.0) -> None:
    """Wait for ``check()`` to hold: what one instance publishes takes a moment to reach the others."""
    for _ in range(int(seconds / 0.02)):
        if check():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("not within the time")


def scanned_once(keys: Iterable[bytes], most: int) -> set[bytes]:
    """The keys a Valkey SCAN returns (``scan_iter``), each once, ``most`` of them at most: SCAN may return a key more
    than once, as its documentation says, and does when other tests write to Valkey meanwhile. Read as they come, the
    read stops once ``most`` keys are found, each counted once, so that a key returned twice within the bound hides no
    key past it, as a bound over the keys as returned (``islice``) would."""
    found: set[bytes] = set()
    for key in keys:
        found.add(key)
        if len(found) >= most:
            break
    return found


def zone_changed_lately(conn: Any) -> str:
    """A time zone for a session, in PostgreSQL's POSIX form, whose clocks went forward an hour at 02:00 fifteen days
    before the database's day (from UTC+1 to UTC+2) and go back a hundred days after it: every window of 30 or 31 days
    that ends now crosses that change, whatever the date, so that an interval counted in days in the session's zone
    (``interval '30 days'``) ends an hour off the elapsed seconds. Read on ``conn``, set on none."""
    [(today,)] = conn.execute("SELECT (clock_timestamp() AT TIME ZONE 'UTC')::date").fetchall()

    def day(of: date) -> int:  # POSIX's zero-based day of the year, a leap day counted
        return (of - date(of.year, 1, 1)).days

    return f"ZZA-1ZZB,{day(today - timedelta(days=15))}/2,{day(today + timedelta(days=100))}/2"


def in_zone(conn: Any, zone: str) -> None:
    """``zone`` set for the rest of ``conn``'s transaction (``set_config``'s local form: gone at its end), checked to
    put the window of 31 days that ends now across an hour's change."""
    conn.execute("SELECT set_config('TimeZone', %s, true)", (zone,))
    [(gap,)] = conn.execute(
        "SELECT extract(timezone FROM clock_timestamp())"
        " - extract(timezone FROM clock_timestamp() - make_interval(secs => 2678400.0))"
    ).fetchall()
    assert gap == 3600, gap


class Zoned:
    """``db`` whose every connection and transaction it gives reads its session's time zone as ``zone``, for that
    transaction alone (the server pins no zone: a database's or a role's is what its sessions read)."""

    def __init__(self, db: Database, zone: str) -> None:
        self.db, self.zone = db, zone

    @contextlib.contextmanager
    def transaction(self) -> Iterator[Any]:
        with self.db.transaction() as conn:
            in_zone(conn, self.zone)
            yield conn

    connection = transaction


class Forward(tzinfo):
    """A zone whose clocks go forward an hour at ``change`` (UTC+1 before, UTC+2 after), past or to come, given as
    psycopg gives the database's time in a session's zone with daylight saving time (a ``ZoneInfo``): days added to a
    time given in it are added in its wall time. psycopg gives a POSIX zone it does not know (``zone_changed_lately``'s)
    in UTC, so a test of what Python adds stands in for the session's zone with this one."""

    def __init__(self, change: datetime) -> None:
        self.change = change.astimezone(UTC).replace(tzinfo=None)

    def utcoffset(self, dt: datetime | None) -> timedelta:
        if dt is None or dt.replace(tzinfo=None) - timedelta(hours=1) < self.change:
            return timedelta(hours=1)
        return timedelta(hours=2)

    def dst(self, dt: datetime | None) -> timedelta:
        return self.utcoffset(dt) - timedelta(hours=1)

    def tzname(self, dt: datetime | None) -> str:
        return "ZZB" if self.dst(dt) else "ZZA"

    def fromutc(self, dt: datetime) -> datetime:
        utc = dt.replace(tzinfo=None)
        return (utc + (timedelta(hours=1) if utc < self.change else timedelta(hours=2))).replace(tzinfo=self)
