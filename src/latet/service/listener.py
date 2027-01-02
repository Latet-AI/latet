"""Which process listens on a port of this computer's, and whose it is, as the system tells it: nothing is sent to what
listens there, as it may be another person's."""

from __future__ import annotations

import contextlib
import os
import socket
import subprocess
import sys
from pathlib import Path

PROC = Path("/proc")
# The addresses of a socket that takes the connections to 127.0.0.1, as /proc/net/tcp and tcp6 write them: that one,
# 0.0.0.0, ::, and the first two as IPv6 addresses; on a big-endian processor too.
_TAKES_127_0_0_1 = {
    "0100007F", "7F000001", "0" * 8, "0" * 32,
    "0000000000000000FFFF00000100007F", "00000000000000000000FFFF7F000001",
    "0000000000000000FFFF000000000000", "00000000000000000000FFFF00000000",
}  # fmt: skip


def anothers(port: int) -> bool:
    """Whether what listens on 127.0.0.1:``port`` is shown to be another account's. False where the system does not
    say, and on Linux for root's, which may be what hands a container's port on (docker-proxy); on macOS root's is
    another account's as any other."""
    if sys.platform == "win32":
        return any(_of_another(pid) for pid in _pids(port) or ())
    if sys.platform == "darwin":
        # It shows one's own processes alone: none of them where another's has the port, or nobody any more.
        return _lsof(port) == set() and _taken(port)
    accounts = {account for account, _ in sockets(port)}
    return bool(accounts) and not accounts & {"0", str(os.getuid())}


def _taken(port: int) -> bool:
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
    except OSError:
        return False
    return True


def listens(pid: int | None, port: int) -> bool:
    """Whether process ``pid`` is shown to be what listens on 127.0.0.1:``port``: one's own, and root may ask of any."""
    if pid is None:
        return False
    if sys.platform == "win32":
        return pid in (_pids(port) or ())
    if sys.platform == "darwin":
        return pid in (_lsof(port) or ())
    found, refused = sockets(port), False
    try:
        for opened in (PROC / str(pid) / "fd").iterdir():
            try:
                if os.readlink(opened) in {f"socket:[{inode}]" for _, inode in found}:
                    return True
            except PermissionError:
                refused = True
            except OSError:  # closed meanwhile
                continue
    except PermissionError:
        refused = True
    except OSError:  # ended
        return False
    # Root in a container may be refused it too: there the process is known by its account.
    return refused and os.getuid() == 0 and _account(pid) in {account for account, _ in found}


def _account(pid: int) -> str | None:
    with contextlib.suppress(OSError):
        for line in (PROC / str(pid) / "status").read_text().splitlines():
            if line.startswith("Uid:"):
                return line.split()[1]
    return None


def sockets(port: int, proc: Path | None = None) -> set[tuple[str, str]]:
    """The account and the inode of each socket that takes the connections to 127.0.0.1:``port``: Linux says both to
    everyone."""
    lines = []
    for name in ("tcp", "tcp6"):  # with no IPv6 there is no tcp6
        with contextlib.suppress(OSError):
            lines += ((proc or PROC) / "net" / name).read_text().splitlines()[1:]
    found = set()
    for line in lines:
        fields = line.split()
        address, _, number = fields[1].partition(":")
        if fields[3] == "0A" and number == f"{port:04X}" and address in _TAKES_127_0_0_1:
            found.add((fields[7], fields[9]))
    return found


def _lsof(port: int) -> set[int] | None:
    """One's own processes that listen on ``port``, on macOS; None where nothing says it."""
    command = ["/usr/sbin/lsof", "-w", "-nP", "-t", f"-iTCP:{port}", "-sTCP:LISTEN"]
    try:
        shown = subprocess.run(command, capture_output=True, text=True, timeout=5, check=False)  # noqa: S603
        # It fails where it finds none, as where it cannot look: then it says why.
        return None if shown.stderr.strip() else {int(pid) for pid in shown.stdout.split()}
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


if sys.platform == "win32":
    import ctypes
    import struct
    from ctypes import wintypes

    _OWNER_PID_LISTENER = 3  # TCP_TABLE_OWNER_PID_LISTENER
    _TOO_SMALL = 122  # ERROR_INSUFFICIENT_BUFFER
    # A row of each table (MIB_TCPROW_OWNER_PID, MIB_TCP6ROW_OWNER_PID): the address, the port and the process.
    _ROWS = ((socket.AF_INET, struct.Struct("<4x4s4s8xI")), (socket.AF_INET6, struct.Struct("<16s4x4s28xI")))
    # Of two programs on one port, the one on the nearer address takes the connection.
    _NEAREST = (b"\x7f\0\0\x01", bytes(10) + b"\xff\xff\x7f\0\0\x01", bytes(4), bytes(16))

    def _table(family: int) -> bytes:
        ask = ctypes.WinDLL("iphlpapi").GetExtendedTcpTable
        ask.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), wintypes.BOOL, wintypes.ULONG, ctypes.c_int,
            wintypes.ULONG,
        ]  # fmt: skip
        ask.restype = wintypes.DWORD
        size = wintypes.DWORD(0)
        for _ in range(5):  # it may grow between the two calls
            table = ctypes.create_string_buffer(size.value)
            error = ask(table, ctypes.byref(size), False, family, _OWNER_PID_LISTENER, 0)
            if error != _TOO_SMALL:
                return b"" if error else table.raw
        return b""

    def _pids(port: int) -> set[int] | None:
        """The process that takes the connections to 127.0.0.1:``port``; None where Windows does not say."""
        found: dict[bytes, int] = {}
        for family, row in _ROWS:
            table = _table(family)
            count = int.from_bytes(table[:4], "little")
            for address, number, pid in row.iter_unpack(table[4 : 4 + count * row.size]):
                if int.from_bytes(number[:2], "big") == port:
                    found[address] = pid
        return next(({found[address]} for address in _NEAREST if address in found), None)

    class _Process(ctypes.Structure):  # WTS_PROCESS_INFOW
        _fields_ = [
            ("session", wintypes.DWORD), ("pid", wintypes.DWORD), ("name", wintypes.LPWSTR), ("sid", ctypes.c_void_p),
        ]  # fmt: skip

    def _sessions() -> dict[int, int]:
        """The session of each process, whoever's it is; empty where Windows does not say."""
        wtsapi32 = ctypes.WinDLL("wtsapi32")
        listing = wtsapi32.WTSEnumerateProcessesW
        listing.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(_Process)),
            ctypes.POINTER(wintypes.DWORD),
        ]  # fmt: skip
        listing.restype = wintypes.BOOL
        wtsapi32.WTSFreeMemory.argtypes = [ctypes.c_void_p]
        rows, count = ctypes.POINTER(_Process)(), wintypes.DWORD()
        if not listing(None, 0, 1, ctypes.byref(rows), ctypes.byref(count)):
            return {}
        try:
            return {row.pid: row.session for row in rows[: count.value]}
        finally:
            wtsapi32.WTSFreeMemory(rows)

    def _of_another(pid: int) -> bool:
        """Windows tells whose a process is for one's own; of another account's it refuses to, unless an administrator
        asks. It refuses it too for one's own that runs as administrator: that one is in one's own session. One that
        has ended, its socket left to another process, is in no session."""
        from latet.storage.folders import my_sid, sid_of

        try:
            return sid_of(pid) != my_sid()
        except OSError as error:
            sessions = _sessions()
            if pid not in sessions:
                return bool(sessions) and isinstance(error, PermissionError)
            return sessions[pid] != sessions.get(os.getpid(), sessions[pid])
