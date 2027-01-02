"""What a log line may hold is a module of its own (``latet.logline``), below every part that logs: the settings,
storage, the engine, vision and the computer's state read it without importing the gateway, whose routes, forwarding
and app are built on them."""

import ast
import json
import subprocess
import sys
from pathlib import Path

import latet
from latet.logline import Paced, PacedBy, since

# The parts below the gateway that log, each imported in turn in a fresh interpreter.
_BELOW_THE_GATEWAY = (
    "latet.config",
    "latet.storage.keys",
    "latet.engine.masker",
    "latet.engine.detectors.ner",
    "latet.engine.build",
    "latet.vision.ocr",
    "latet.state.local",
)
# Each part named, then the modules of the gateway it imported that none before it had.
_PULLED = """
import importlib, json, sys
sys.path.insert(0, sys.argv.pop(1))
seen, pulled = set(), {}
for name in sys.argv[1:]:
    importlib.import_module(name)
    found = {m for m in sys.modules if m.split(".")[:2] == ["latet", "gateway"]} - seen
    pulled[name], seen = sorted(found), seen | found
print(json.dumps(pulled))
"""


def test_the_parts_below_the_gateway_import_none_of_it():
    done = subprocess.run(
        [sys.executable, "-I", "-B", "-c", _PULLED, str(Path(latet.__file__).parent.parent), *_BELOW_THE_GATEWAY],
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    assert {name: found for name, found in json.loads(done.stdout).items() if found} == {}


def test_what_a_log_line_may_hold_imports_nothing_of_latet():
    """So that any part can read it, the bottom one included, with no cycle."""
    tree = ast.parse((Path(latet.__file__).parent / "logline.py").read_text("utf-8"))
    imported = [alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names]
    imported += [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and not node.level]
    assert imported and not [name for name in imported if name.split(".")[0] == "latet"]
    assert not [node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.level]  # none relative


def test_a_paced_line_says_how_many_times_since_the_line_before():
    assert since(0) == since(1) == ""
    assert since(3) == " (3 times since the line before)"
    assert since(3, times=False) == " (3 since the line before)"
    assert since(3, semicolon=True) == "; 3 times since the line before"
    assert since(3, times=False, semicolon=True) == "; 3 since the line before"


def test_each_key_is_paced_apart_from_the_others():
    now = [0.0]
    paced = PacedBy(60.0, clock=lambda: now[0])
    assert paced.due("refused") == 1 and paced.due("unread") == 1  # each key's first at once
    assert paced.due("refused") == 0 and paced.due("refused") == 0
    now[0] = 59.0
    assert paced.due("unread") == 0
    now[0] = 60.0
    assert paced.due("refused") == 3 and paced.due("unread") == 2  # each with its own count since its line before


def test_what_happened_several_times_at_once_is_counted_as_many_times():
    now = [0.0]
    paced = Paced(60.0, clock=lambda: now[0])
    assert paced.due(5) == 5  # five at once, said at once with their number
    assert paced.due(3) == 0
    now[0] = 60.0
    assert paced.due(2) == 5  # the three before and these two
