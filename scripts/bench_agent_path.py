"""The speed gate of the agent path (plan 2's Task 10c, design revision item 21): a conversation's answer restored by
the gateway as it streams, and by the Claude Code plugin, on this tree against main's, each measured in a process of
its own, in memory, with no server.

    uv run --frozen python scripts/bench_agent_path.py --main-src .superpowers/tmp/main-src/src [--runs 3] [--repeats 7]
        [--case agent|step] [--main main]

``--main-src``: the ``src`` folder of main at this tree's merge base with it (``git merge-base HEAD main``, or the
branch or commit ``--main`` names), extracted there by the script from ``git archive`` (never a worktree) when it
is not there yet, the commit written beside it (``COMMIT``; a folder of another commit is refused), imported in place
of this tree's by the processes that measure main. Each run starts one process for main and one for this tree, one
after the other, never side by side (this tree's first in the second run); each figure is the median of
``--repeats`` timings in its process (two more, not counted, before them), and the figures written are the median of
the runs, each beside the machine's load while its process ran.

Both sides build the same conversation: 1,000 entities shown to it, 300 of the loose types (100 phones, 100 IBANs, 100
cards), 550 people and 150 `DATA` numbers, each given the fake this script draws for it (``Vault.intern``'s
``generate``: the two trees draw other fakes for a name, and the stream would differ). And the same answer: about 50 KB
of a coding agent's output (``tests/data/agent_output_corpus.txt``), a fake every 40 words (a person's full name or
surname, a `DATA` number, a loose type's fake as drawn or regrouped as a model may write it), streamed as an Anthropic
SSE stream: a text block of about 40 KB in deltas of 40 characters, then a tool call whose input, about 10 KB of JSON,
comes in pieces of 40 characters, each event its own piece of the network's.

Figures, each the time of one answer:

- ``stream``: the gateway's restore of the stream (``SSETransform.feed`` of each event, then ``end``) with the context
  ``Mediator.restore_context`` gives it, its guard left out; this tree's restores the loose forms of the fakes judged
  safe, main's leaves them as written. The gate: at most 1.2 times main's. The conversation's restores are already
  made (``Engine.restores`` keeps them while neither its entities, the vault nor its verdicts moved); on this tree with
  their tries, made where the request was prepared (``Engine.ready_restores``, plan 2's Task 10d), as
  ``restore_context`` finds them.
- ``stream, restores rebuilt`` and ``plugin, restores rebuilt``: the same, the vault moved before each (a value kept
  that no conversation was shown, not timed), so that the restores are made again in the timed call, as
  ``restore_context`` makes them on main after a request that kept a value anywhere in the vault, and on this tree
  where something moved between the request and its answer (its tries then made by the answer's first restore);
  ``restores rebuilt``: that making alone, both modes. Written against main's, beside the gate.
- ``stream, restores made ahead`` (this tree): the vault moved, then the request's step off the loop (``judge_loose``,
  ``ready_guard``, ``ready_restores``, not timed), then the stream: what the answer to a request that kept a value
  costs on the loop. Written against main's ``stream, restores rebuilt``, main's answer to the same request.
  ``restores made ahead``: that step's ``ready_restores`` alone, after the vault moved (both modes and their tries,
  made off the loop): the work main does in ``restores rebuilt``, on the loop.
- ``stream+guard`` (this tree): the same with its guard, each block checked at its end as the gateway checks it (here
  on this thread, there being no event loop: the same work the gateway does on the loop or on the engine's thread).
  Written against main's ``stream``, the stricter reading of the gate (Ruling P2-27).
- ``plugin``: the plugin's restore (``Bridge._rehydrate``'s core) of the text, then of the tool call's input in JSON,
  two calls: main's ``restore_text``; this tree's ``judge_loose`` again (nothing new), ``ready_restores`` of the call's
  mode, then ``restore_checked`` with its tries.
  Written against main's, as ``plugin+guard`` (this tree): with each item checked (``Guard.checked``).
- ``stream, loose off`` and ``plugin, loose off`` (this tree): the same restores with no loose pattern (and no
  judgment): where this tree's time goes, written beside the gate.
- ``guard/10KB`` (this tree): ``Guard.checked`` on the answer's text restored, in pieces of 10 KiB, and on the corpus
  as it is: the time of one piece. Above 5 ms, a block of that size must be checked on the engine's thread: it is where
  ``GUARD_ON_LOOP`` is under 10 KiB. ``guard block on loop``: one block of ``GUARD_ON_LOOP`` characters, the longest the
  event loop checks.
- ``tables`` and ``scope`` (this tree): the guard's tables made of the conversation's entities, and its scope made
  alone (``ConversationScope``: what ``Engine.guard_scope`` makes on the event loop when the vault moved since the
  request, its tables then made off the loop).
- ``judge first``, ``judge again``, ``judge new``, ``judge vault`` (this tree): ``Engine.judge_loose`` the first time
  (every fake judged, as in each conversation that brings them at once), again with nothing new, after a new phone
  shown to the conversation, after a new value kept for another conversation (the vault moved). The gate: each under
  5 ms.

It prints each run's figures, the medians, and each gate's verdict as a table; its exit status is 0 when every gate
holds, 1 when one misses.

``--case step`` (0.19.0's speed gate, its Task 16): the last step of masking, which reads a request's texts against the
vault's marks (the values given back to an agent), on 100,000 marks. Both sides hold the same 100,000 `DATA` entries
(40,000 codes, 40,000 amounts, 10,000 integers of more than 4 digits, 10,000 phrases), marked on this tree and on none
on main, which marks nothing. Each figure is a request prepared through ``Mediator.prepare`` (chat completions,
streamed), a new vault and mediator for each cold one:

- ``history cold`` and ``history kept``, strict data mode off and on: the design's 1,400-call history (an invoice
  each, its result a JSON document of a code, an amount, a customer and a status), first sent to a daemon that knows
  none of it (a new vault of the 100,000 entries), then sent again with two turns more. The gates: off, within 5% of
  main; on, cold within 1.1 times main.
- ``result``: a request whose tool's result is the 1.1 MB document of 4,000 rows and 24,000 numbers (given-back codes,
  amounts and phrases in its notes, some written in escapes, a marked amount as a JSON number), strict data mode off,
  its step's gate shut; ``result, gate open``: the same where a strict value was shown to the conversation (the step
  reads every kind). The gate: shut, within 5% of main; open, written.
- ``step`` (this tree): the step's own time on that document's values and keys, read at once on the engine's thread
  (``Mediator._step_values`` and ``_step`` inside ``_mask_new``), strict data mode on, cold (what it read before
  dropped). The gate: under 50 ms."""

from __future__ import annotations

import argparse
import gc
import io
import json
import random
import statistics
import subprocess
import sys
import tarfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CORPUS = ROOT / "tests" / "data" / "agent_output_corpus.txt"
ROOT_KEY = b"\x07" * 32
SEED = 20261211
TEXT_CHARS = 40_000  # the answer's text block, before its fakes
TOOL_CHARS = 10_000  # the tool call's command, before its fakes
EVERY = 40  # words between two fakes
PIECE = 40  # characters of a delta
GUARD_PIECE = 10 * 1024
RESTORE_CEILING = 1.2  # times main's
JUDGE_CEILING_MS = 5.0
GUARD_CEILING_MS = 5.0  # a piece of 10 KiB, on the event loop
# The step's case (``--case step``): the ceilings of 0.19.0's Global Constraints.
MARKS = 100_000
HISTORY_CALLS = 1_400
OFF_CEILING = 1.05  # strict data mode off: a request within 5% of main's
ON_CEILING = 1.1  # strict data mode on: the history masked cold within 1.1 times main's
STEP_CEILING_MS = 50.0  # the step on the 1.1 MB result, leaf by leaf, on the engine's thread
_now = time.perf_counter

FIRST_NAMES = (
    *("Luca", "Marco", "Giulia", "Francesca", "Alessandro", "Chiara", "Matteo", "Sara", "Andrea", "Elena", "Davide"),
    *("Valentina", "Simone", "Martina", "Federico", "Laura", "Stefano", "Silvia", "Paolo", "Anna", "Giorgio", "Elisa"),
    *("Roberto", "Marta", "Fabio", "Alessia", "Riccardo", "Ilaria", "Daniele", "Serena", "Lorenzo", "Beatrice"),
)
LAST_NAMES = (
    *("Bianchi", "Romano", "Colombo", "Ricci", "Marino", "Greco", "Bruno", "Gallo", "Conti", "Mancini", "Costa"),
    *("Giordano", "Rizzo", "Lombardi", "Moretti", "Barbieri", "Fontana", "Santoro", "Mariani", "Rinaldi", "Caruso"),
    *("Ferrara", "Galli", "Martini", "Leone", "Longo", "Martinelli", "Vitale", "Serra", "Coppola"),
)
FAKE_FIRST_NAMES = (
    *("James", "Olivia", "William", "Emma", "Oliver", "Sophia", "Henry", "Amelia", "Lucas", "Isabella", "Benjamin"),
    *("Mia", "Samuel", "Charlotte", "Daniel", "Harper", "Jack", "Evelyn", "Abigail", "Michael", "Emily", "Grace"),
    *("Joseph", "Chloe", "Ethan", "Lily", "Noah", "Hannah", "Sarah", "Mary"),
)
FAKE_LAST_NAMES = (
    *("Smith", "Johnson", "Williams", "Brown", "Jones", "Miller", "Davis", "Wilson", "Anderson", "Taylor", "Moore"),
    *("Jackson", "Thompson", "White", "Harris", "Clark", "Lewis", "Walker", "Hall", "Young", "Allen", "King"),
    *("Wright", "Scott", "Green", "Baker", "Adams", "Nelson", "Bennett", "Carter", "Mitchell", "Turner"),
)


# --- the conversation and its answer, the same on both sides ----------------------------------------------------------


def _luhn(digits: str) -> str:
    """The check digit that makes ``digits`` and it a number Luhn's sum accepts."""
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch) * (2 if i % 2 == 0 else 1)
        total += d - 9 if d > 9 else d
    return str((10 - total % 10) % 10)


def _iban(rng: random.Random) -> str:
    """An Italian IBAN with its check digits right."""
    bban = rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") + "".join(rng.choice("0123456789") for _ in range(22))
    number = int("".join(str(int(c, 36)) for c in bban + "IT00"))
    return f"IT{98 - number % 97:02d}{bban}"


def _card(rng: random.Random) -> str:
    body = "4" + "".join(rng.choice("0123456789") for _ in range(14))
    return body + _luhn(body)


def _phone(rng: random.Random) -> str:
    digits = "".join(rng.choice("0123456789") for _ in range(9))
    return f"+39 3{digits[:2]} {digits[2:]}"


def _amount(rng: random.Random) -> str:
    return f"{rng.randrange(10_000, 1_000_000)}.{rng.randrange(100):02d}"


def _regrouped(etype: str, fake: str) -> str:
    """``fake`` written as a model may write it, its digits grouped otherwise (a loose form)."""
    if etype == "IBAN":
        return " ".join(fake[i : i + 4] for i in range(0, len(fake), 4))
    if etype == "CREDIT_CARD":
        return "-".join(fake[i : i + 4] for i in range(0, len(fake), 4))
    digits = fake.replace("+", "").replace(" ", "")[2:]  # a phone: its national number, grouped 3, 3, 4
    return f"{digits[:3]} {digits[3:6]} {digits[6:]}"


def conversation(extra: int = 0, numbers: int = 0) -> list[tuple[str, str, str, str]]:
    """The conversation's entities, as (type, class, value, fake): 100 phones, 100 IBANs, 100 cards, 550 people, 150
    `DATA` numbers; then ``extra`` phones more (the values ``judge new`` and ``judge vault`` keep), and ``numbers``
    `DATA` numbers more (the values kept to move the vault). Every value and fake different from every other."""
    rng = random.Random(SEED)
    used: set[str] = set()

    def fresh(draw: Callable[[], str]) -> str:
        while (value := draw()) in used:
            pass
        used.add(value)
        return value

    def person(first: Sequence[str], last: Sequence[str]) -> Callable[[], str]:
        return lambda: f"{rng.choice(first)} {rng.choice(last)}"

    found: list[tuple[str, str, str, str]] = []
    for _ in range(100):
        found.append(("PHONE", "PII", fresh(lambda: _phone(rng)), fresh(lambda: _phone(rng))))
        found.append(("IBAN", "PII", fresh(lambda: _iban(rng)), fresh(lambda: _iban(rng))))
        found.append(("CREDIT_CARD", "PII", fresh(lambda: _card(rng)), fresh(lambda: _card(rng))))
    for _ in range(550):
        value = fresh(person(FIRST_NAMES, LAST_NAMES))
        found.append(("PERSON", "NER", value, fresh(person(FAKE_FIRST_NAMES, FAKE_LAST_NAMES))))
    for _ in range(150):
        found.append(("DATA", "STRUCT", fresh(lambda: _amount(rng)), fresh(lambda: _amount(rng))))
    for _ in range(extra):
        found.append(("PHONE", "PII", fresh(lambda: _phone(rng)), fresh(lambda: _phone(rng))))
    for _ in range(numbers):
        found.append(("DATA", "STRUCT", fresh(lambda: _amount(rng)), fresh(lambda: _amount(rng))))
    return found


def _with_fakes(text: str, found: Sequence[tuple[str, str, str, str]], rng: random.Random) -> tuple[str, list[str]]:
    """``text`` with a fake every ``EVERY`` words, and each loose form put in it."""
    loose = [f for f in found if f[0] in ("PHONE", "IBAN", "CREDIT_CARD")]
    people = [f for f in found if f[0] == "PERSON"]
    numbers = [f for f in found if f[0] == "DATA"]
    words = text.split(" ")
    regrouped: list[str] = []
    for i in range(EVERY // 2, len(words), EVERY):
        pick = rng.random()
        if pick < 0.30:
            fake = rng.choice(people)[3]
        elif pick < 0.40:
            fake = rng.choice(people)[3].split(" ")[-1]
        elif pick < 0.50:
            fake = rng.choice(numbers)[3]
        elif pick < 0.75:
            fake = rng.choice(loose)[3]
        else:
            etype, _, _, drawn = rng.choice(loose)
            fake = _regrouped(etype, drawn)
            regrouped.append(fake)
        words[i] = f"{words[i]} {fake}"
    return " ".join(words), regrouped


def answer(found: Sequence[tuple[str, str, str, str]]) -> tuple[str, str, list[str]]:
    """The answer's text, its tool call's input (JSON), and the loose forms written in them."""
    corpus = CORPUS.read_text(encoding="utf-8")
    rng = random.Random(SEED + 1)
    text, loose = _with_fakes(corpus[:TEXT_CHARS], found, rng)
    command, more = _with_fakes(corpus[TEXT_CHARS : TEXT_CHARS + TOOL_CHARS], found, rng)
    tool = json.dumps({"command": command, "description": "Read the logs"}, ensure_ascii=False)
    return text, tool, loose + more


def _event(data: dict[str, Any]) -> bytes:
    return f"event: {data['type']}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode()


def sse_stream(text: str, tool: str) -> list[bytes]:
    """The answer as an Anthropic stream, one event a piece."""
    message = {"id": "msg_bench", "type": "message", "role": "assistant", "model": "bench", "content": []}
    events: list[dict[str, Any]] = [
        {"type": "message_start", "message": {**message, "usage": {"input_tokens": 1, "output_tokens": 1}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
    ]
    for i in range(0, len(text), PIECE):
        delta = {"type": "text_delta", "text": text[i : i + PIECE]}
        events.append({"type": "content_block_delta", "index": 0, "delta": delta})
    events.append({"type": "content_block_stop", "index": 0})
    block = {"type": "tool_use", "id": "toolu_bench", "name": "Bash", "input": {}}
    events.append({"type": "content_block_start", "index": 1, "content_block": block})
    for i in range(0, len(tool), PIECE):
        delta = {"type": "input_json_delta", "partial_json": tool[i : i + PIECE]}
        events.append({"type": "content_block_delta", "index": 1, "delta": delta})
    events.append({"type": "content_block_stop", "index": 1})
    events.append({"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 1}})
    events.append({"type": "message_stop"})
    return [_event(e) for e in events]


def read_stream(data: bytes) -> tuple[str, str]:
    """The text and the tool call's input a restored stream carries."""
    text: list[str] = []
    tool: list[str] = []
    for line in data.decode().splitlines():
        if not line.startswith("data:"):
            continue
        delta = json.loads(line[5:]).get("delta") or {}
        if delta.get("type") == "text_delta":
            text.append(delta["text"])
        elif delta.get("type") == "input_json_delta":
            tool.append(delta["partial_json"])
    return "".join(text), "".join(tool)


# --- one side, in its own process -------------------------------------------------------------------------------------


def timed(call: Callable[[], object], repeats: int, warm: int = 2, before: Callable[[], object] | None = None) -> float:
    """The median of ``repeats`` timings of ``call``, in ms, after ``warm`` not counted; ``before`` called ahead of
    each, not timed."""
    times: list[float] = []
    for n in range(warm + repeats):
        if before is not None:
            before()
        gc.collect()
        started = _now()
        call()
        if n >= warm:
            times.append((_now() - started) * 1000)
    return statistics.median(times)


def side(repeats: int) -> dict[str, Any]:
    """This process's figures, on the ``latet`` it imports (main's when ``--src`` put it first)."""
    import latet
    from latet.config import Config, Profile
    from latet.engine.build import build_masker
    from latet.engine.pipeline import Engine, Session
    from latet.engine.types import EntityClass
    from latet.engine.vault import Vault
    from latet.gateway.mediate import SSETransform
    from latet.protocols import rewrite
    from latet.protocols.rewrite import RestoreContext

    vault = Vault(ROOT_KEY)
    masker, _ = build_masker(Config(profile=Profile.BALANCED, ner="off"), vault)
    engine = Engine(vault, masker)
    session = Session("bench", kept=False)
    phones = 2 * (repeats + 2)
    found = conversation(extra=phones, numbers=5 * (repeats + 2))
    shown, extra, others = found[:1000], found[1000 : 1000 + phones], iter(found[1000 + phones :])

    def kept(etype: str, eclass: str, value: str, fake: str) -> str:
        entity = vault.intern(etype, EntityClass[eclass], value, generate=lambda _value, _rng: fake)
        assert entity.surrogate == fake, (etype, entity.surrogate)
        return entity.id

    def move() -> None:
        """The vault moved: a value kept that no conversation was shown (as another conversation's request keeps one),
        so that the conversation's restores are made again at their next use (``Engine.restores``)."""
        kept(*next(others))

    engine.show(session, [kept(*f) for f in shown])
    branch = hasattr(engine, "judge_loose")
    ahead = hasattr(engine, "ready_restores")  # the restores made where the request is prepared (Task 10d)
    out: dict[str, Any] = {"latet": str(Path(latet.__file__).parent), "entities": len(session.entity_ids)}
    if branch:
        gc.collect()
        started = _now()
        engine.judge_loose(session)
        out["judge first"] = (_now() - started) * 1000
        out["loose safe"] = sum(session.loose_safe.values())
        out["guard on loop"] = rewrite.GUARD_ON_LOOP
    if ahead:
        engine.ready_restores(session)  # where the request's step makes them, after its judgment

    text, tool, loose = answer(shown)
    events = sse_stream(text, tool)
    out["answer chars"] = len(text) + len(tool)
    out["events"] = len(events)

    def context(guarded: bool) -> RestoreContext:
        """What ``Mediator.restore_context`` restores an answer of the conversation with (its guard or none)."""
        if not branch:
            return RestoreContext(
                text_restores=engine.restores(session, json_mode=False),
                json_restores=engine.restores(session, json_mode=True),
                remember=engine.remember_model_output,
            )
        current: frozenset[str] = frozenset()
        text_restores = engine.restores(session, json_mode=False)
        json_restores = engine.restores(session, json_mode=True)
        tries: dict[str, Any] = {}
        if ahead:  # those made where the request was prepared, for these very lists
            tries = {
                "text_tries": engine.tries(session, False, text_restores),
                "json_tries": engine.tries(session, True, json_restores),
            }
        guard = (
            rewrite.Guard(engine.guard_scope(session), vault, undecided=lambda: session.loose_undecided, blocks=[])
            if guarded
            else None
        )
        return RestoreContext(
            text_restores=text_restores,
            json_restores=json_restores,
            remember=engine.remember_model_output,
            current=current,
            number_scope=engine.number_scope(session, current),
            guard=guard,
            **tries,
        )

    def stream(guarded: bool) -> tuple[bytes, RestoreContext]:
        ctx = context(guarded)
        transform = SSETransform("anthropic", ctx, None, lambda _id: None)
        restored = b"".join(transform.feed(event) for event in events) + transform.end()
        return restored, ctx

    out["stream"] = timed(lambda: stream(False), repeats)
    restored, _ = stream(False)
    text_out, tool_out = read_stream(restored)
    json.loads(tool_out)  # the tool call's input is still a JSON document
    exact = {f[3] for f in shown}  # each fake whole (a surname alone is not counted)
    out["fakes left"] = sum(text_out.count(f) + tool_out.count(f) for f in exact)
    out["loose forms left"] = sum(text_out.count(f) + tool_out.count(f) for f in set(loose))
    out["loose forms written"] = len(set(loose))

    from latet.engine import rehydrate

    guard = (
        rewrite.Guard(engine.guard_scope(session), vault, undecided=lambda: session.loose_undecided) if branch else None
    )

    def plugin(guarded: bool) -> None:
        """Two calls of the plugin (``Bridge._rehydrate``'s core): the text, then the tool call's input in JSON."""
        for item, json_mode in ((text, False), (tool, True)):
            if guard is None:  # main
                rehydrate.restore_text(item, engine.restores(session, json_mode=json_mode))
                continue
            engine.judge_loose(session)
            if ahead:
                engine.ready_restores(session, (json_mode,))
            restores = engine.restores(session, json_mode=json_mode)
            tries: dict[str, Any] = {"tries": engine.tries(session, json_mode, restores)} if ahead else {}
            done = rehydrate.restore_checked(item, restores, **tries)
            if guarded:
                guard.checked(done, json_mode, frozenset(), item)

    # The restores made again before each (the vault moved, not timed), as ``restore_context`` makes them whenever the
    # conversation's entities, the vault's version or its loose verdicts moved since the last answer; and that making
    # alone, both modes.
    out["stream, restores rebuilt"] = timed(lambda: stream(False), repeats, before=move)
    out["plugin, restores rebuilt"] = timed(lambda: plugin(False), repeats, before=move)
    both = (False, True)
    out["restores rebuilt"] = timed(lambda: [engine.restores(session, json_mode=m) for m in both], repeats, before=move)
    if ahead:
        # The vault moved, then the request's step off the loop, as the gateway prepares a request that kept a value:
        # the answer's stream on the loop, and the step's making of the restores alone.
        def step() -> None:
            move()
            engine.judge_loose(session)
            engine.ready_guard(session)
            engine.ready_restores(session)

        out["stream, restores made ahead"] = timed(lambda: stream(False), repeats, before=step)
        out["restores made ahead"] = timed(lambda: engine.ready_restores(session), repeats, before=move)

    if branch:
        out["stream+guard"] = timed(lambda: stream(True), repeats)
        _, ctx = stream(True)
        assert ctx.guard is not None
        blocks = ctx.guard.blocks
        out["blocks checked"] = sum(not b.not_checked for b in blocks)
        out["places"] = sum(len(b.places) for b in blocks)
        restore_checked = rehydrate.restore_checked
        assert guard is not None

        out["plugin"] = timed(lambda: plugin(False), repeats)
        out["plugin+guard"] = timed(lambda: plugin(True), repeats)

        # Where the time goes, written beside the gate: the same restores with no loose pattern (every verdict unsafe,
        # under an epoch of its own: the restores are made again without them), the plugin's with no judgment either.
        verdicts, epoch = session.loose_safe, session.loose_epoch
        session.loose_safe, session.loose_epoch = {}, -1
        if ahead:
            engine.ready_restores(session)  # made with their tries, as ``stream`` finds its own
        out["stream, loose off"] = timed(lambda: stream(False), repeats)

        def plugin_exact() -> None:
            for item, json_mode in ((text, False), (tool, True)):
                exact = engine.restores(session, json_mode=json_mode)
                tries: dict[str, Any] = {"tries": engine.tries(session, json_mode, exact)} if ahead else {}
                restore_checked(item, exact, **tries)

        out["plugin, loose off"] = timed(plugin_exact, repeats)
        session.loose_safe, session.loose_epoch = verdicts, epoch
        if ahead:
            engine.ready_restores(session)

        restores = engine.restores(session, json_mode=False)
        corpus = CORPUS.read_text(encoding="utf-8")
        for name, source in (("guard/10KB", text), ("guard/10KB corpus", corpus)):
            pieces = [source[i : i + GUARD_PIECE] for i in range(0, len(source) - GUARD_PIECE + 1, GUARD_PIECE)]
            done = [(restore_checked(p, restores), p) for p in pieces]

            def check(done: list[Any] = done) -> None:
                for restored_piece, written in done:
                    guard.checked(restored_piece, False, frozenset(), written)

            out[name] = timed(check, repeats) / len(pieces)
            out[f"{name} pieces"] = len(pieces)
        block = text[: rewrite.GUARD_ON_LOOP]  # the longest block the event loop checks
        done_block = restore_checked(block, restores)
        out["guard block on loop"] = timed(lambda: guard.checked(done_block, False, frozenset(), block), repeats)

        from latet.engine.guard import ConversationScope

        def scope() -> ConversationScope:
            return ConversationScope(e for i in tuple(session.entity_ids) if (e := vault.get(i)) is not None)

        out["scope"] = timed(scope, repeats)
        out["tables"] = timed(lambda: scope().tables(vault.phone_regions), repeats)

        out["judge again"] = timed(lambda: engine.judge_loose(session), repeats)
        news = iter(extra)

        def judged_after(show: bool) -> float:
            entity_id = kept(*next(news))
            if show:
                engine.show(session, [entity_id])
            started = _now()
            engine.judge_loose(session)
            return (_now() - started) * 1000

        out["judge new"] = statistics.median([judged_after(True) for _ in range(repeats + 2)][2:])
        out["judge vault"] = statistics.median([judged_after(False) for _ in range(repeats + 2)][2:])
        out["loose safe after"] = sum(session.loose_safe.values())
    else:
        out["plugin"] = timed(lambda: plugin(False), repeats)
    return out


# --- the step's case: 100,000 marks, the 1.1 MB result, a 1,400-call history ------------------------------------------


def step_shapes() -> tuple[list[str], str, list[dict[str, Any]]]:
    """The marked values (the design's measure: codes, amounts, integers and phrases), the 1.1 MB tool result (4,000
    rows, 24,000 numbers; given-back values in its notes, as written, regrouped, in capitals, in escapes, and a marked
    amount as a JSON number), and the 1,400-call history's messages, the same on both sides."""
    rng = random.Random(7)

    def code() -> str:
        return f"{rng.choice(['AFT', 'INV', 'ORD', 'PO'])}-{rng.randrange(1000, 9999)}-{rng.randrange(1000, 9999)}"

    def amount() -> str:
        return f"{rng.randrange(1000, 99999)}.{rng.randrange(0, 99):02d}"

    words = ("refused", "treatment", "positive", "negative", "clinic", "north", "warehouse", "contract", "account")
    codes = [code() + f"-{i}" for i in range(MARKS * 4 // 10)]
    amounts = [amount() for _ in range(MARKS * 4 // 10)]
    integers = [str(rng.randrange(1000, 9999)) + str(i) for i in range(MARKS // 10)]
    phrases = [" ".join(rng.choice(words) for _ in range(4)) + f" {i}" for i in range(MARKS // 10)]
    note = "standard delivery to the north warehouse, bay B, on the pallet numbered {}, to be checked by the receiving"
    rows: list[dict[str, Any]] = [
        {
            "id": i, "sku": f"SKU-{i:05d}", "price": float(amount()), "qty": rng.randrange(1, 500),
            "tax": round(rng.random() * 30, 2), "total": float(amount()),
            "note": note.format(rng.randrange(1, 999)) + " team before the end of the shift and signed on the note",
        }
        for i in range(4000)
    ]  # fmt: skip
    for i in range(0, 4000, 40):
        rows[i]["note"] += f" ref {codes[i]} paid {amounts[i]}"
        rows[i + 1]["note"] += " ref " + "".join(c for c in codes[i + 1] if c.isalnum())  # regrouped
        rows[i + 2]["note"] += f" note {phrases[i // 40].upper()}"
        a, c = amounts[i + 3], codes[i + 3]
        rows[i + 3]["note"] += f" paid &#{ord(a[0])};{a[1:]} ref \\u{ord(c[0]):04x}{c[1:]}"  # in escapes
        rows[i + 4]["total"] = float(amounts[i + 4])  # a marked amount as a JSON number
    result = json.dumps({"rows": rows})
    hrng = random.Random(11)
    history: list[dict[str, Any]] = [{"role": "user", "content": "Go through the open invoices and pay the due ones."}]
    for i in range(HISTORY_CALLS):
        invoice = f"{hrng.choice(['AFT', 'INV'])}-{hrng.randrange(1000, 9999)}-{hrng.randrange(1000, 9999)}"
        doc = {"invoice": invoice, "amount": float(f"{hrng.randrange(1000, 99999)}.{hrng.randrange(0, 99):02d}")}
        doc |= {"customer": f"Customer {i}", "status": "open"}
        asked = {"name": "invoice", "arguments": json.dumps({"n": i})}
        call = {"id": f"call_{i}", "type": "function", "function": asked}
        history.append({"role": "assistant", "content": None, "tool_calls": [call]})
        history.append({"role": "tool", "tool_call_id": f"call_{i}", "content": json.dumps(doc)})
    return [*codes, *amounts, *integers, *phrases], result, history


def step_side(repeats: int) -> dict[str, Any]:
    """The step's case's figures, on the ``latet`` this process imports (main's when ``--src`` put it first)."""
    import inspect

    import latet
    from latet.config import Config, IdentityConfig, Profile
    from latet.engine.build import build
    from latet.engine.masker import MaskReport
    from latet.engine.types import EntityClass, SlotKind
    from latet.engine.vault import Entity, Vault
    from latet.gateway.mediate import Mediator
    from latet.gateway.routes import Upstream

    branch = "marked" in inspect.signature(Vault.__init__).parameters
    values, result, history = step_shapes()
    rng = random.Random(13)

    def fake(value: str) -> str:
        return "".join(
            rng.choice("0123456789") if c.isdigit() else rng.choice("KXBQZ") if c.isalpha() else c for c in value
        )

    entities = [Entity(f"{n:032x}", "DATA", EntityClass.STRUCT, v, fake(v), 0, 0.0) for n, v in enumerate(values)]
    openai = Upstream("openai", "/openai", "http://127.0.0.1:1")

    def mediator(profile: Profile) -> Mediator:
        """A new vault of the 100,000 entries (marked on this tree, their readings compiled as at a start) and its
        mediator: a daemon that has read none of the request."""
        if branch:
            vault = Vault(ROOT_KEY, entities=entities, marked=[e.id for e in entities])
            vault.compile_marks()  # type: ignore[attr-defined]
        else:
            vault = Vault(ROOT_KEY, entities=entities)
        built = build(Config(profile=profile, ner="off", identity=IdentityConfig(enabled=False)), vault)
        return Mediator(built.engine, built.verifier)

    def prepare(m: Mediator, messages: list[dict[str, Any]]) -> None:
        body = json.dumps({"model": "gpt-4.1-mini", "messages": messages, "stream": True}).encode()
        headers = {"session-id": "bench", "authorization": "Bearer sk-test"}
        done = m.prepare(openai, "POST", "/openai/v1/chat/completions", headers, body)
        assert done.block_reason is None, done.block_reason

    def cold_and_kept(profile: Profile, messages: list[dict[str, Any]], again: list[dict[str, Any]], open_gate: bool):
        cold: list[float] = []
        kept: list[float] = []
        for n in range(repeats + 1):  # the first not counted
            m = mediator(profile)
            if open_gate:  # a strict value shown to the conversation: the step's gate open
                m.engine.show(m.engine.session("session-id:bench"), [entities[0].id])
            gc.collect()
            started = _now()
            prepare(m, messages)
            first = (_now() - started) * 1000
            gc.collect()
            started = _now()
            prepare(m, again)
            if n:
                cold.append(first)
                kept.append((_now() - started) * 1000)
            m.close()
        return statistics.median(cold), statistics.median(kept)

    out: dict[str, Any] = {"latet": str(Path(latet.__file__).parent), "marks": len(entities) if branch else 0}
    more = [*history, {"role": "assistant", "content": "Done."}, {"role": "user", "content": "Thanks, go on."}]
    for label, profile in (("strict off", Profile.BALANCED), ("strict on", Profile.MAX)):
        cold, kept = cold_and_kept(profile, history, more, False)
        out[f"history cold, {label}"], out[f"history kept, {label}"] = cold, kept
    call = {"id": "call_big", "type": "function", "function": {"name": "prices", "arguments": "{}"}}
    big = [
        {"role": "user", "content": "Load the price list."},
        {"role": "assistant", "content": None, "tool_calls": [call]},
        {"role": "tool", "tool_call_id": "call_big", "content": result},
    ]
    out["result"], out["result kept"] = cold_and_kept(Profile.BALANCED, big, big, False)
    out["result, gate open"], out["result kept, gate open"] = cold_and_kept(Profile.BALANCED, big, big, True)
    if branch:
        # The step alone, strict data mode on, on the engine's thread (here this one): the time spent in the mediator's
        # two readings of it, around the whole masking of the result; what it read before dropped for each.
        from latet.engine.pipeline import WeighedLRU

        m = mediator(Profile.MAX)
        session = m.engine.session("bench")
        spent: list[float] = []
        for name in ("_step", "_step_values"):
            original = getattr(Mediator, name)

            def timed_step(self: Mediator, *a: Any, _original: Any = original, **k: Any) -> Any:
                started = _now()
                try:
                    return _original(self, *a, **k)
                finally:
                    spent.append((_now() - started) * 1000)

            setattr(Mediator, name, timed_step)
        steps: list[float] = []
        for n in range(repeats + 1):  # the first masks the result's values anew, not counted
            m._stepped = WeighedLRU(50_000, lambda kept: 320 + 120 * len(kept[1]))  # type: ignore[attr-defined]
            m._stepped_values = WeighedLRU(10_000, lambda kept: 320 + 120 * len(kept[1]))  # type: ignore[attr-defined]
            spent.clear()
            gc.collect()
            m._mask_new(  # type: ignore[call-arg]
                result, SlotKind.TOOL_RESULT, session, MaskReport(), False, None, "prices", True, False, (),
                numbers_back=True,
            )  # fmt: skip
            if n:
                steps.append(sum(spent))
        out["step"] = statistics.median(steps)
        m.close()
    return out


# --- the runs, in turn, and the gates ---------------------------------------------------------------------------------


def _load() -> Any:
    from bench_engine import Load

    return Load()


def merge_base(main: str = "main") -> str:
    """The commit main is measured at: this tree's merge base with ``main`` (a branch name, or a commit: a checkout
    whose own branch named main is behind the one this tree was made from)."""
    done = subprocess.run(["git", "merge-base", "HEAD", main], capture_output=True, text=True, check=True, cwd=ROOT)
    return done.stdout.strip()


def main_tree(src: Path, base: str) -> None:
    """``src`` holding main's ``src`` at ``base``: extracted from ``git archive`` where it is not there yet (never a
    worktree), with the commit written beside it (``COMMIT``); one extracted from another commit is refused."""
    marker = src.parent / "COMMIT"
    if src.exists():
        found = marker.read_text(encoding="utf-8").strip() if marker.is_file() else "unknown"
        if found != base:
            raise SystemExit(f"{src} holds main at {found}, not at the merge base {base}: remove it to extract again")
        return
    if src.name != "src":
        raise SystemExit(f"{src}: main's tree is extracted into a folder named src")
    archive = subprocess.run(["git", "archive", "--format=tar", base, "src"], capture_output=True, check=True, cwd=ROOT)
    with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
        tar.extractall(src.parent, filter="data")
    marker.write_text(base, encoding="utf-8")


def run_side(src: Path | None, repeats: int, case: str = "agent") -> dict[str, Any]:
    """One side measured in a process of its own, with the machine's load while it ran."""
    command = [sys.executable, str(Path(__file__).resolve()), "side", "--repeats", str(repeats), "--case", case]
    if src is not None:
        command += ["--src", str(src)]
    load = _load()
    started = _now()
    done = subprocess.run(command, capture_output=True, text=True, check=False, cwd=ROOT)
    if done.returncode != 0:
        sys.stderr.write(done.stderr)
        raise SystemExit(f"the side {'main' if src else 'branch'} failed: exit {done.returncode}")
    figures = json.loads(done.stdout.strip().splitlines()[-1])
    figures["load %"] = load.percent()
    figures["seconds"] = _now() - started
    return figures


def step_verdicts(main: dict[str, float], branch: dict[str, float]) -> list[tuple[str, str, bool | None]]:
    """The step's case's gates (0.19.0's Global Constraints): strict data mode off, each request within 5% of main's
    (the result's with the gate open written); on, the history cold within 1.1 times main's, kept written; the step on
    the 1.1 MB result under 50 ms."""
    rows: list[tuple[str, str, bool | None]] = []
    for name, ceiling in (
        ("history cold, strict off", OFF_CEILING),
        ("history kept, strict off", OFF_CEILING),
        ("result", OFF_CEILING),
        ("result kept", OFF_CEILING),
        ("history cold, strict on", ON_CEILING),
        ("history kept, strict on", None),
        ("result, gate open", None),
        ("result kept, gate open", None),
    ):
        ratio = branch[name] / main[name]
        rows.append((name, f"{ratio:.3f} times main", None if ceiling is None else ratio <= ceiling))
    rows.append(("step", f"{branch['step']:.1f} ms", branch["step"] < STEP_CEILING_MS))
    return rows


def verdicts(main: dict[str, float], branch: dict[str, float]) -> list[tuple[str, str, bool | None]]:
    """Each gate's figure and whether it holds (None: written, no gate)."""
    rows: list[tuple[str, str, bool | None]] = []
    ratio = branch["stream"] / main["stream"]
    rows.append(("stream restore", f"{ratio:.2f} times main", ratio <= RESTORE_CEILING))
    # Written, no gate of their own (Ruling P2-27: the gate is the streamed restore alone).
    for name in ("stream+guard", "stream, loose off", "plugin", "plugin+guard", "plugin, loose off"):
        ratio = branch[name] / main[name.split("+")[0].split(",")[0]]
        rows.append((name, f"{ratio:.2f} times main", None))
    # The restores made again (the vault moved since the last answer): against main's made again, and what that gives
    # against the gate's ceiling, written.
    for name in ("stream, restores rebuilt", "plugin, restores rebuilt", "restores rebuilt"):
        ratio = branch[name] / main[name]
        within = "within" if ratio <= RESTORE_CEILING else "over"
        rows.append((name, f"{ratio:.2f} times main ({within} {RESTORE_CEILING})", None))
    # Made where the request is prepared (Task 10d): against main's making them on the loop for the same request.
    for name, theirs in (
        ("stream, restores made ahead", "stream, restores rebuilt"),
        ("restores made ahead", "restores rebuilt"),
    ):
        if name in branch:
            ratio = branch[name] / main[theirs]
            rows.append(
                (name, f"{ratio:.2f} times main's {theirs} (off the loop: {name == 'restores made ahead'})", None)
            )
    for name in ("judge first", "judge again", "judge new", "judge vault"):
        rows.append((name, f"{branch[name]:.2f} ms", branch[name] < JUDGE_CEILING_MS))
    for name in ("guard/10KB", "guard/10KB corpus"):
        slow = branch[name] > GUARD_CEILING_MS
        on_loop = branch["guard on loop"] >= GUARD_PIECE  # a piece of 10 KiB is checked on the event loop
        rows.append((name, f"{branch[name]:.2f} ms", not (slow and on_loop)))
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    sub = parser.add_subparsers(dest="command")
    one = sub.add_parser("side", help="one side's figures, as JSON (started by the runs)")
    one.add_argument("--src", type=Path, help="a src folder whose latet is measured in place of this tree's")
    one.add_argument("--repeats", type=int, default=7)
    one.add_argument("--case", choices=("agent", "step"), default="agent")
    parser.add_argument("--main-src", type=Path, default=ROOT / ".superpowers" / "tmp" / "main-src" / "src")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--repeats", type=int, help="timings in each process (default: 7, the step's case 3)")
    parser.add_argument("--case", choices=("agent", "step"), default="agent", help="the answer's restore, or the step")
    parser.add_argument("--main", default="main", help="main's branch or commit, whose merge base is measured")
    args = parser.parse_args()
    if args.command == "side":
        if args.src is not None:
            sys.path.insert(0, str(args.src.resolve()))
        print(json.dumps(step_side(args.repeats) if args.case == "step" else side(args.repeats)))
        return 0

    main_src = args.main_src.resolve()
    base = merge_base(args.main)
    repeats = args.repeats or (3 if args.case == "step" else 7)
    main_tree(main_src, base)
    print(f"main: the merge base {base}, from {main_src}", flush=True)
    if not (main_src / "latet" / "__init__.py").is_file():
        raise SystemExit(f"no latet in {main_src}")
    runs: dict[str, list[dict[str, Any]]] = {"main": [], "branch": []}
    for n in range(args.runs):
        order = ("branch", "main") if n % 2 else ("main", "branch")
        for name in order:
            figures = run_side(main_src if name == "main" else None, repeats, args.case)
            expected = main_src / "latet" if name == "main" else ROOT / "src" / "latet"
            if Path(figures["latet"]).resolve() != expected.resolve():
                raise SystemExit(f"the side {name} imported {figures['latet']}, not {expected}")
            runs[name].append(figures)
            shown = {k: round(v, 2) if isinstance(v, float) else v for k, v in figures.items() if k != "latet"}
            print(f"run {n + 1} {name}: {json.dumps(shown)}", flush=True)

    def median(name: str, key: str) -> float:
        return statistics.median(r[key] for r in runs[name])

    keys = [k for k, v in runs["branch"][0].items() if isinstance(v, (int, float)) and not isinstance(v, bool)]
    medians = {name: {k: median(name, k) for k in keys if k in runs[name][0]} for name in runs}
    print("\n| figure | main | branch | runs (branch) |\n| --- | --- | --- | --- |")
    for k in keys:
        main_value = f"{medians['main'][k]:.2f}" if k in medians["main"] else ""
        each = " / ".join(f"{r[k]:.2f}" for r in runs["branch"])
        print(f"| {k} | {main_value} | {medians['branch'][k]:.2f} | {each} |")
    print("\n| gate | figure | holds |\n| --- | --- | --- |")
    rows = (step_verdicts if args.case == "step" else verdicts)(medians["main"], medians["branch"])
    for gate, figure, holds in rows:
        print(f"| {gate} | {figure} | {'written' if holds is None else 'yes' if holds else 'NO'} |")
    return 0 if all(holds is not False for _, _, holds in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
