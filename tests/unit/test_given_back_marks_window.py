"""A value is marked once its reading is held (0.19.0's security review, Important 2, carried from Task 16): while one
answer's mark of a value is being held (``Vault.mark``: its reading made, ``_marks_read``), the value is not marked yet
(``Vault.is_marked``), so that a second answer giving back the same value, of another conversation or a sub-agent,
waits for that mark (``Mediator.marked_off_loop`` on the gateway, ``Bridge._mark`` on the plugin's bridge) instead of
going on at once: a request that follows the second answer finds the value and writes its fake. The same of the marks
another instance committed, read at a refresh (``Vault.marks_caught_up``). Each place of the race is reached by a hook,
with no sleep: the first mark held open on an event, the second one's wait seen as it asks for the marks' lock."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterable
from typing import Any

from latet.engine.marks import Marked, Marks
from latet.engine.masker import MaskReport
from latet.engine.types import EntityClass, SlotKind

from .test_given_back_speed import ZERO_PHONE, ZERO_PHONE_FAKE, _gate_shut, _learn
from .test_marked_answers import CODE, CODE_FAKE, SESSION, _closed, _id, _Marks, _plugin, _rehydrated

PHONE_DIGITS, FAKE_DIGITS = "3389140200", "3136976854"  # the zero phone's national number, and its fake's
PROSE = f"The tool says: call {PHONE_DIGITS} about the pallet."


class _Asked:
    """A vault's marks' lock, told each time a thread asks for it (``asked``, the count so far; ``second``, set once a
    second thread asks): the second mark's wait seen as it begins."""

    def __init__(self, lock: Any) -> None:
        self._lock = lock
        self.asked = 0
        self.second = threading.Event()

    def __enter__(self) -> Any:
        self.asked += 1
        if self.asked >= 2:
            self.second.set()
        return self._lock.__enter__()

    def __exit__(self, *exc: object) -> Any:
        return self._lock.__exit__(*exc)


def _held_open(vault: Any) -> tuple[threading.Event, threading.Event, _Asked]:
    """``vault``'s next mark held open as its reading is made (``_marks_read``: ``entered`` set there, waiting for
    ``release``), and its marks' lock watched."""
    entered, release = threading.Event(), threading.Event()
    real = vault._marks_read

    def held(*args: Any, **kwargs: Any) -> Any:
        entered.set()
        assert release.wait(30)
        return real(*args, **kwargs)

    vault._marks_read = held
    asked = vault._marks_lock = _Asked(vault._marks_lock)
    return entered, release, asked


class _Ctx:
    """What ``Mediator.marked_off_loop`` reads of an answer: the ids it put back since it was last asked."""

    def __init__(self, ids: set[str]) -> None:
        self.to_mark = ids


def _masked(mediator: Any, session: Any) -> str:
    """A tool's prose holding the zero phone, as the next request sends it."""
    return mediator.mask_value(PROSE, SlotKind.TOOL_RESULT, session, MaskReport(), numbers_back=True).text


def test_a_value_being_marked_is_not_marked_before_its_reading_is_held():
    """While the first answer's mark of the zero phone makes its reading, the phone is not marked; a second answer's
    mark waits for the first one (the marks' lock) and returns once the reading is held; the next request, read once
    the second answer went on, writes the phone's fake."""
    mediator, session = _gate_shut(digits=False)
    try:
        vault = mediator.engine.vault
        zero = _learn(mediator.engine, "PHONE", EntityClass.PII, ZERO_PHONE, ZERO_PHONE_FAKE)
        entered, release, asked = _held_open(vault)
        first = threading.Thread(target=vault.mark, args=([zero.id],), daemon=True)
        first.start()
        try:
            assert entered.wait(30)
            assert not vault.is_marked(zero.id) and zero.id not in vault.marks

            async def second_answer() -> str:
                answer = asyncio.create_task(mediator.marked_off_loop(_Ctx({zero.id})))  # type: ignore[arg-type]
                waits = asyncio.ensure_future(asyncio.get_running_loop().run_in_executor(None, asked.second.wait, 30))
                await asyncio.wait({answer, waits}, return_when=asyncio.FIRST_COMPLETED)
                if not answer.done():  # waiting for the first mark: its reading held once released
                    assert asked.second.is_set()
                    release.set()
                    await answer
                    assert vault.is_marked(zero.id) and zero.id in vault.marks
                waits.cancel()
                return _masked(mediator, session)  # the next request, once the second answer went on

            out = asyncio.run(second_answer())
            assert PHONE_DIGITS not in out and FAKE_DIGITS in out, out
        finally:
            release.set()
            first.join(30)
        assert vault.is_marked(zero.id) and zero.id in vault.marks
        assert FAKE_DIGITS in _masked(mediator, session)
    finally:
        mediator.close()


def test_a_second_mark_on_the_plugins_bridge_waits_for_the_first():
    """The same on the plugin's bridge: an assistant's text on the screen gives back a code being marked by another
    answer; its rehydrate waits for that mark and answers once the code's reading is held."""
    marks = _Marks()
    bridge, mediator = _plugin(marks)
    try:
        vault = mediator.engine.vault
        code = _id(mediator, CODE)
        entered, release, asked = _held_open(vault)
        first = threading.Thread(target=vault.mark, args=([code],), daemon=True)
        first.start()
        answered: list[dict[str, Any]] = []
        try:
            assert entered.wait(30)
            assert not vault.is_marked(code)
            data = {"session": SESSION, "items": [f"Invoice {CODE_FAKE}"], "shown": "assistant"}
            second = threading.Thread(target=lambda: answered.append(_rehydrated(bridge, data)), daemon=True)
            second.start()
            while second.is_alive() and not asked.second.wait(0.05):
                pass
            assert not answered, "the bridge answered while the code's reading was not held"
            release.set()
            second.join(30)
        finally:
            release.set()
            first.join(30)
        assert answered and answered[0]["items"] == [f"Invoice {CODE}"]
        assert vault.is_marked(code) and code in vault.marks and marks.writes == [[code]]
    finally:
        _closed(mediator)


def test_another_instances_mark_is_marked_once_its_reading_is_held(monkeypatch):
    """A mark another instance committed, read at a refresh (``marks_caught_up``): while its reading is added
    (``Marks.plus``, under the vault's lock, which a lookup takes no part of), the value is not marked yet."""
    mediator, _ = _gate_shut(digits=False)
    try:
        vault = mediator.engine.vault
        zero = _learn(mediator.engine, "PHONE", EntityClass.PII, ZERO_PHONE, ZERO_PHONE_FAKE)
        real = Marks.plus
        seen: list[bool] = []

        def plus(self: Marks, marked: Iterable[Marked]) -> Marks:
            marked = list(marked)
            if any(found.entity_id == zero.id for found in marked):
                seen.append(vault.is_marked(zero.id))
            return real(self, marked)

        monkeypatch.setattr(Marks, "plus", plus)
        vault.marks_caught_up(lambda read: (read + 1, [zero.id], False))
        monkeypatch.undo()
        assert seen == [False]
        assert vault.is_marked(zero.id) and zero.id in vault.marks
    finally:
        mediator.close()


# --- 0.19.0's final review: N1 (an entry let go of while it is marked) and carried 112 ----------------------------------

ORDER, ORDER_FAKE = "AFT-8659-3438", "QXR-2210-7781"


def _as_a_servers(vault: Any, stored: Iterable[Any]) -> list[str]:
    """``vault`` as a server's, whose memory lets entries go (``StoredVault._trim``): its store holds ``stored`` and
    marks those of them it is asked to (``on_mark``, its ``INSERT ... SELECT``), and reads one memory does not hold
    (``_marks_unheld``). The ids the store was asked to write, in order."""
    store = {entity.id: entity for entity in stored}
    written: list[str] = []

    def on_mark(ids: Any) -> list[str]:
        written.extend(ids)
        return [entity_id for entity_id in ids if entity_id in store]

    vault._on_mark = on_mark
    vault._marks_unheld = lambda ids: {entity_id: store[entity_id] for entity_id in ids if entity_id in store}
    return written


def _let_go(vault: Any, entity_id: str) -> None:
    """``entity_id``'s entry let go of from memory, as a server's trim does once its conversation's hold lapsed."""
    with vault._lock:
        vault._by_id.pop(entity_id, None)


def test_an_entry_let_go_of_during_the_stores_read_is_written_and_marked():
    """N1: an answer gives back two values, one already out of memory (its entry read from the store first), the other
    let go of by a trim during that read. Both are written to the store and marked here: the next request of the
    conversation finds either."""
    mediator, _ = _gate_shut(digits=False)
    vault = mediator.engine.vault
    out = _learn(mediator.engine, "PHONE", EntityClass.PII, ZERO_PHONE, ZERO_PHONE_FAKE)
    trimmed = _learn(mediator.engine, "ORDER_ID", EntityClass.STRUCT, ORDER, ORDER_FAKE)
    written = _as_a_servers(vault, [out, trimmed])
    _let_go(vault, out.id)
    read = vault._marks_unheld

    def trimmed_meanwhile(ids: list[str]) -> dict[str, Any]:
        _let_go(vault, trimmed.id)  # another thread's trim, during the store's round trip
        return read(ids)

    vault._marks_unheld = trimmed_meanwhile
    assert vault.mark([out.id, trimmed.id]) == [out.id, trimmed.id]
    assert set(written) == {out.id, trimmed.id}
    assert vault.is_marked(out.id) and vault.is_marked(trimmed.id)
    assert out.id in vault.marks and trimmed.id in vault.marks  # their readings held
    mediator.close()


def test_an_entry_let_go_of_during_the_write_is_read_back_and_marked():
    """N1's older case: the entry is let go of while its mark is written. The store marked it: it is read back from
    the store and marked here, not left to the next refresh."""
    mediator, _ = _gate_shut(digits=False)
    vault = mediator.engine.vault
    trimmed = _learn(mediator.engine, "ORDER_ID", EntityClass.STRUCT, ORDER, ORDER_FAKE)
    written = _as_a_servers(vault, [trimmed])
    on_mark = vault._on_mark

    def trimmed_meanwhile(ids: Any) -> list[str]:
        _let_go(vault, trimmed.id)
        return on_mark(ids)

    vault._on_mark = trimmed_meanwhile
    assert vault.mark([trimmed.id]) == [trimmed.id]
    assert written == [trimmed.id] and vault.is_marked(trimmed.id) and trimmed.id in vault.marks
    mediator.close()


def test_a_mark_passed_over_for_a_forget_heard_while_marks_are_read_is_read_again():
    """Carried 112: while this instance reads the marks committed elsewhere, it hears that the value was forgotten
    (with no hold of the marks' lock, ``spaces._learned``); the value is then learnt again and marked again on another
    instance, and the read returns that new mark. It is not held now (the read may be older than the forget), and the
    count read stays where it was: the next refresh reads the new mark and holds it."""
    mediator, _ = _gate_shut(digits=False)
    vault = mediator.engine.vault
    code = _learn(mediator.engine, "ORDER_ID", EntityClass.STRUCT, ORDER, ORDER_FAKE)
    rows: list[tuple[int, str]] = []  # the store's marks: the count each was committed at, and its entry

    def since(count: int) -> tuple[int, list[str], bool]:
        found = [(at, entity_id) for at, entity_id in rows if at > count]
        return max([count, *(at for at, _ in found)]), [entity_id for _, entity_id in found], False

    def forgotten_meanwhile(count: int) -> tuple[int, list[str], bool]:
        vault.forget(code.id)  # heard here while the marks are read
        vault.learn(code)  # the same value met again, the same id
        rows.append((7, code.id))  # and marked again elsewhere
        return since(count)

    before = vault.marks_read
    vault.marks_caught_up(forgotten_meanwhile)
    assert not vault.is_marked(code.id) and vault.marks_read == before
    assert vault.marks_caught_up(since) == 7
    assert vault.is_marked(code.id) and code.id in vault.marks and vault.marks_read == 7
    mediator.close()
