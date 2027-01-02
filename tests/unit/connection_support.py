"""A computer's connection saved and read as the tests set it up and look at it. Each call selects the connection's
folders afresh, where Latet selects them once for a whole operation and hands them on (``keep_connection``); the
module's own functions are looked up at each call, so that a test that replaces one sees it used here too."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from latet.server import connection
from latet.server.connection import Connection, KeptToken


def save_connection(saved: Connection) -> Path:
    """connection.yaml written, private: it holds the person's name."""
    return connection._save_connection(connection._selected_connection(), saved)


def save_server_token(data: Path, saved: Connection, token: str, key: str | None = None) -> Literal["keyring", "file"]:
    """``token`` and ``key`` kept in one record with ``saved`` (``_save_server_token``): where it was kept."""
    return connection._save_server_token(connection._selected_connection(data), saved, token, key)


def kept_tokens(data: Path) -> list[KeptToken]:
    """Every copy of this computer's token kept with its connection: the keyring's (unless LATET_KEYRING is off), then
    the file's in ``data``. A copy that is not a record is left out. Raises NotConnected when the file is in a folder
    that is not the person's alone, or is not theirs alone itself."""
    selected = connection._selected_connection(data)
    connection._admit_connection(selected)
    return list(connection._copies(selected.data))
