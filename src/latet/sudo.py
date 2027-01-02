"""Latet run with sudo, in a person's home: macOS's sudo keeps HOME, and so does `sudo -E`, so what root writes there is
root's, and the person's own Latet can no longer change it."""

from __future__ import annotations

import contextlib
import os
import re
import shlex
import stat
import sys
from collections.abc import Iterator
from pathlib import Path

GIVES_BACK = "`sudo chown "  # what every sentence with the command that gives something back holds
# The variables that name a folder Latet writes in, its own or an agent's: `sudo -E` keeps them where it changes HOME.
_FOLDERS = (
    "LATET_DATA_DIR", "LATET_CONFIG", "LATET_CONNECTION", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "CLAUDE_CONFIG_DIR",
    "CODEX_HOME", "GEMINI_CLI_HOME", "OPENCODE_CONFIG", "OPENCODE_CONFIG_DIR", "COPILOT_HOME",
)  # fmt: skip
_MOST_LINKS = 40  # followed on the way to a path, as the system itself does
# What Latet makes at the top of its data folder (macOS keeps its settings there too), a file's journals, copies and
# half written ones included: LATET_DATA_DIR may name a folder with another program's files beside them.
_LATETS = re.compile(
    r"backups|certificates|claude-marketplace|claude-settings|connection|logs|models|before-restore-.+"
    r"|new-parts-told|upgrade-0\.11-checked|\.start\.lock"
    r"|\.?(?:(?:latet|exchanges)\.db|(?:bridge|server)\.token|(?:root|reviewer)\.key|(?:config|connection)\.yaml"
    r"|(?:config\.reviewed|integrations|port-reservations|repositories|restore|tutorial)\.json|daemon\.pid)(?:[-.].+)?"
)


def in_a_persons_home() -> bool:
    """Whether Latet runs as root, by sudo or doas, in a person's home. On macOS root always does: its sudo keeps HOME,
    and no login starts root's Latet. On Linux only where sudo or doas says it started this, and the home in use, or a
    folder a variable names, is the person's: a container job's root may have the home of the account that runs it, and
    the Latet image's has its own."""
    if sys.platform == "win32" or os.getuid() != 0:
        return False
    if sys.platform == "darwin":
        return True
    from latet.config import in_container

    if in_container() or not (os.environ.get("SUDO_UID") or os.environ.get("DOAS_USER")):
        return False
    return home_in_use() is not None


def home_in_use() -> Path | None:
    """The person's home that Latet, run as root, would write in: HOME where it is not root's, or else the one of who
    ran sudo or doas, where a variable names a folder in it. None where neither is."""
    home = Path.home()
    with contextlib.suppress(OSError):
        if os.stat(home).st_uid != 0:
            return home
    theirs = _home_of_who_ran_it()
    named = [os.environ[name] for name in _FOLDERS if os.environ.get(name)]
    return theirs if theirs is not None and any(within(theirs, folder) for folder in named) else None


def _home_of_who_ran_it() -> Path | None:
    if sys.platform == "win32":
        return None
    import pwd

    uid, name = os.environ.get("SUDO_UID"), os.environ.get("DOAS_USER")
    try:
        account = pwd.getpwuid(int(uid)) if uid else pwd.getpwnam(name) if name else None
    except (KeyError, ValueError):
        return None
    return Path(account.pw_dir) if account is not None and account.pw_uid != 0 else None


def within(home: Path, path: Path | str) -> bool:
    """Whether ``path`` is in ``home``, by its name or past the links on the way to either."""
    return Path(os.path.abspath(path)).is_relative_to(home) or Path(os.path.realpath(path)).is_relative_to(
        os.path.realpath(home)
    )


def installed_for_everyone() -> bool:
    """Whether the Latet that runs is root's own and in no person's home: one for the whole computer, or root's in
    root's own home, which only root upgrades."""
    here = Path(__file__)
    homes = (home_in_use(), _home_of_who_ran_it())
    return os.stat(here).st_uid == 0 and not any(home is not None and within(home, here) for home in homes)


@contextlib.contextmanager
def leave_the_home() -> Iterator[None]:
    """Root works in root's own home while this lasts, with what it starts: nothing of the environment leads into the
    person's, a list of folders with one of theirs among them included, but PATH, where the programs to run may be."""
    before, home = dict(os.environ), home_in_use()
    if home is not None:
        for name, value in before.items():
            if name != "PATH" and any(os.path.isabs(each) and within(home, each) for each in value.split(os.pathsep)):
                del os.environ[name]
    os.environ["HOME"] = os.path.expanduser("~root")
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(before)


def left_by_root(path: Path) -> str | None:
    """What an earlier `sudo` left of root's on the way to ``path``, inside the person's home or Latet's data folder:
    the topmost folder or file, where it is once the links inside the home are followed, with the command that gives it
    back; None where nothing there is root's. Words only: no owner is changed."""
    if sys.platform == "win32" or os.getuid() == 0:
        return None
    found, _, alone = _on_the_way(path)
    return _left_in_a_data_folder_elsewhere(path) if found is None else _left(found, alone=alone)


def _left_in_a_data_folder_elsewhere(path: Path) -> str | None:
    """``left_by_root`` for the data folder in use where it is outside the home. Root's own one may be another
    program's, or a server's, whose files are root's for a reason: what is in it is looked at first, which only root
    can. An agent's setup and a daemon leave these two files there, and a server neither; its models and a
    ``bridge.token`` may be in both."""
    from latet.config import data_dir

    if sys.platform == "win32":
        return None
    folder = Path(os.path.abspath(data_dir()))
    whole = Path(os.path.abspath(path))
    if within(Path.home(), folder) or not whole.is_relative_to(folder):
        return None
    try:
        found = os.lstat(folder)
        if not stat.S_ISDIR(found.st_mode):
            return None
        if found.st_uid == os.getuid():
            for part in (*reversed(whole.parents), whole):
                if part.is_relative_to(folder):
                    if (there := os.lstat(part)).st_uid == 0:
                        return _left(part)
                    if stat.S_ISLNK(there.st_mode):  # past it is not Latet's folder
                        return None
            return None
    except OSError:
        return None
    if found.st_uid != 0 or stat.S_IMODE(found.st_mode) != 0o700 or os.path.ismount(folder):
        return None
    if os.path.realpath(folder) == os.path.realpath(os.path.expanduser("~root")):
        return None
    look = shlex.join(["sudo", "ls", str(folder)])
    return (
        f"{folder} is root's: where `{look}` shows `integrations.json` or `latet.db`, an earlier `sudo latet` made it, "
        f"and {_chown(folder)} gives it back to you; where it does not, use a data folder of your own (LATET_DATA_DIR)"
    )


def past_a_link(path: Path) -> str | None:
    """``path`` with the link on the way to it that leads out of the person's home, where there is one: whose the
    folders there are is not Latet's to say, so no command is given."""
    if sys.platform == "win32":
        return None
    _, link, _ = _on_the_way(path)
    return None if link is None else f"{path}, past the link {link}, which leads out of your home"


def left_in(folder: Path) -> str | None:
    """What root left in Latet's own ``folder``, its logs included, with the one command that gives it all back: what
    goes by a name of Latet's there, and never what another program keeps beside it."""
    if sys.platform == "win32" or os.getuid() == 0:
        return None
    if (said := left_by_root(folder)) is not None:
        return said
    folder = Path(os.path.realpath(folder))
    found: list[Path] = []
    given: list[Path] = []  # one thing in a folder of Latet's by itself, more with that folder
    with contextlib.suppress(OSError):
        for name in sorted(os.listdir(folder)):
            if _LATETS.fullmatch(name) and (there := _of_root_at(folder / name)):
                found += there
                given += there if len(there) == 1 else [folder / name]
    if len(found) < 2:
        return _left(found[0]) if found else None
    return (
        f"{found[0]} and {len(found) - 1} more in {folder} are root's, as an earlier `sudo` may have left them; "
        f"{_chown(*given)} gives them back to you"
    )


def _of_root_at(path: Path) -> list[Path]:
    """What is root's at ``path`` and in it, at any depth; what a folder of root's holds goes with it. Nothing past a
    link, which may lead to another disk or another program's folder: a link root made is itself root's here."""
    with contextlib.suppress(OSError):  # gone meanwhile
        if os.lstat(path).st_uid == 0:
            return [path]
    if os.path.islink(path):  # the walk follows the link it is given, and none that it meets
        return []
    found: list[Path] = []
    for where, folders, files in os.walk(path):
        for name in sorted((*folders, *files)):
            with contextlib.suppress(OSError):  # gone meanwhile
                if os.lstat(Path(where, name)).st_uid == 0:
                    found.append(Path(where, name))
        folders[:] = [name for name in folders if Path(where, name) not in found]
    return found


def _left(path: Path, *, alone: bool = False) -> str:
    return f"{path} is root's, as an earlier `sudo` may have left it; {_chown(path, alone=alone)} gives it back to you"


def _chown(*paths: Path, alone: bool = False) -> str:
    """The command that gives ``paths`` back, to copy whole, a folder with all it holds unless ``alone``. ``-h``: a link
    put in its place meanwhile is given back itself, never what it leads to. A name with a dot goes by its number:
    `tom.smith` is also an owner and a group."""
    from latet.config import os_user_name

    assert sys.platform != "win32"  # nothing is root's there
    name = os_user_name()
    who = name if name and "." not in name else str(os.getuid())
    how = "-hR" if not alone and any(stat.S_ISDIR(os.lstat(path).st_mode) for path in paths) else "-h"
    return f"`{shlex.join(['sudo', 'chown', how, who, *map(str, paths)])}`"


def _on_the_way(path: Path) -> tuple[Path | None, Path | None, bool]:
    """The topmost thing of root's on the way to ``path`` inside the home, or the link that leads out of it. A folder
    above the one LATET_DATA_DIR names is not taken for Latet's: what else is in it is other programs'. It is named
    only where nothing can be looked at past it, and then (the third answer) to be given back by itself."""
    from latet.config import data_dir

    home = Path.home()
    homes = (home, Path(os.path.realpath(home)))
    own = Path(os.path.realpath(data_dir()))
    to_own = os.environ.get("LATET_DATA_DIR") and Path(os.path.realpath(path)).is_relative_to(own)
    others = own.parents if to_own else ()

    def below(where: str | Path) -> list[str] | None:
        whole = Path(os.path.abspath(where))
        return next((list(whole.relative_to(each).parts) for each in homes if whole.is_relative_to(each)), None)

    there, rest, links = home, below(path) or [], 0
    closed = False  # ``there`` is root's, and passed over
    while rest:
        step = there / rest.pop(0)
        try:
            found = os.lstat(step)
        except PermissionError:
            return (there, None, True) if closed else (None, None, False)
        except OSError:
            return None, None, False
        if stat.S_ISLNK(found.st_mode):
            links += 1
            onward = below(there / os.readlink(step)) if links <= _MOST_LINKS else None
            if onward is None:
                return None, step if links <= _MOST_LINKS else None, False
            there, rest, closed = home, onward + rest, False
            continue
        there, closed = step, found.st_uid == 0
        if closed and Path(os.path.realpath(there)) not in others:
            return there, None, False
    return None, None, False
