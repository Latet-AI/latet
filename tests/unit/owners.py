"""Who a test says it is and whose the folders are, on any system: a stand-in for the ``os`` and ``sys`` that
``latet.sudo`` and ``latet.storage.folders`` ask, which needs neither root nor POSIX."""

import os
import sys
from pathlib import Path
from types import SimpleNamespace

from latet import sudo
from latet.storage import folders

ROOT, PERSON = 0, 501


class _Os:
    """``os``, but for the user who runs Latet and the owner of each path named in ``owners``."""

    name = "posix"

    def __init__(self, uid: int, owners: dict[Path, int]) -> None:
        self._uid, self._owners = uid, owners

    def __getattr__(self, what):
        return getattr(os, what)

    def getuid(self) -> int:
        return self._uid

    def _seen(self, path, found):
        uid = self._owners.get(Path(path), PERSON)
        return SimpleNamespace(st_uid=uid, st_mode=found.st_mode)

    def stat(self, path):
        return self._seen(path, os.stat(path))

    def lstat(self, path):
        return self._seen(path, os.lstat(path))


class _Accounts:
    """``pwd``, which Windows has not, with the person's account (501, `tom`) in front of the system's own."""

    def __init__(self, home: Path) -> None:
        self._tom = SimpleNamespace(pw_name="tom", pw_uid=PERSON, pw_dir=str(home))
        self._system = sys.modules.get("pwd")

    def _asked(self, how: str, who: int | str):
        if who in ("tom", PERSON):
            return self._tom
        if self._system is None:
            raise KeyError(who)
        return getattr(self._system, how)(who)

    def getpwuid(self, uid: int):
        return self._asked("getpwuid", uid)

    def getpwnam(self, name: str):
        return self._asked("getpwnam", name)


def run_as(
    monkeypatch, uid: int, platform: str = "linux", owners: dict[Path, int] | None = None, tom: Path | None = None
) -> None:
    """Latet run by ``uid`` on ``platform``, every path the person's (501) but those in ``owners``. ``tom``: the
    person's home, where it is not the one in use."""
    monkeypatch.setitem(sys.modules, "pwd", _Accounts(tom or Path.home()))
    for module in (sudo, folders):
        monkeypatch.setattr(module, "os", _Os(uid, owners or {}))
        monkeypatch.setattr(module, "sys", SimpleNamespace(platform=platform))
