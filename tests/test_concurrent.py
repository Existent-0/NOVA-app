"""Commands and Sequences running at the same time, sharing the keyboard."""

from __future__ import annotations

import queue
import threading
import time

from test_sequences import GEAR, act, stealth
from test_voice import FakeFeedback, index, make_pipeline  # noqa: F401

from dudecmd.input.arbiter import ArbitratedSender, KeyArbiter
from dudecmd.input.base import RecordingSender
from dudecmd.input.keymap import lookup
from dudecmd.store.commands import WAIT_STEP, CommandSet, SequenceStep


def test_a_free_key_goes_straight_down():
    a = KeyArbiter(max_wait_s=1)
    a.take(1, "g")
    assert not a.conflicts(2, "h")
    assert not a.conflicts(1, "g")  # your own key never blocks you


def test_clashes_tapping_a_held_key_and_modifiers():
    a = KeyArbiter()
    a.take(1, "g")
    assert a.conflicts(2, "g")  # tapping a key another run is holding
    assert a.conflicts(2, "lalt")  # Alt would turn their G into Alt+G
    b = KeyArbiter()
    b.take(1, "lalt")
    assert b.conflicts(2, "h")  # their Alt would turn our H into Alt+H
    assert not b.conflicts(2, "lctrl")  # two modifiers on their own don't clash


def test_waits_for_the_gap_then_presses():
    a = KeyArbiter(max_wait_s=2)
    a.take(1, "g")
    threading.Timer(0.1, a.give_back, args=(1, "g")).start()
    t = time.perf_counter()
    assert a.wait_clear(2, "g") is True
    assert 0.05 < time.perf_counter() - t < 1.5


def test_gives_up_waiting_and_presses_anyway():
    a = KeyArbiter(max_wait_s=0.1)
    a.take(1, "g")
    assert a.wait_clear(2, "g") is False
    abort = threading.Event()
    abort.set()
    assert a.wait_clear(2, "g", abort) is False  # an abort stops the wait at once


def test_a_key_held_by_another_run_still_gets_pressed():
    a = KeyArbiter(max_wait_s=0.05)
    inner = RecordingSender(held={"g"})  # the OS sees G down: another run holds it
    a.take(1, "g")
    s = ArbitratedSender(inner, a, 2)
    assert s.is_physically_down(lookup("g")) is False
    s.press(lookup("g"))
    s.release(lookup("g"))
    assert a.held_by_other(2, "g")  # run 1 still holds it


def wait_seq(cs: CommandSet, name: str, ms: int):
    seq = cs.add_sequence(name)
    seq.steps = [SequenceStep(WAIT_STEP, wait_ms=ms), act(GEAR, delay_after_ms=0)]
    return seq


def test_two_sequences_run_at_the_same_time(index, tmp_path):  # noqa: F811
    cs = CommandSet()
    one, two = wait_seq(cs, "One", 300), wait_seq(cs, "Two", 300)
    p, sender, fb = make_pipeline(index, "", cs, tmp_path)
    p.start()
    try:
        t = time.perf_counter()
        assert p.queue_sequence(one) is None
        assert p.queue_sequence(two) is None
        deadline = time.time() + 5
        while (p.busy or not p._exec_q.empty() or len(sender.events) < 8) and (
            time.time() < deadline
        ):
            time.sleep(0.01)
        took = time.perf_counter() - t
    finally:
        p.stop()
    # Both pressed Alt+G; one after the other would take at least 600 ms.
    assert sorted(sender.sequence()).count("down g") == 2
    assert took < 0.6


def test_the_same_sequence_twice_is_dropped(index, tmp_path):  # noqa: F811
    cs = CommandSet()
    seq = stealth(cs)
    p, sender, fb = make_pipeline(index, "", cs, tmp_path)
    assert p.queue_sequence(seq) is None
    assert p.queue_sequence(seq) is not None  # running it twice would fight itself


def test_one_at_a_time_when_turned_off(index, tmp_path):  # noqa: F811
    cs = CommandSet()
    a, b, c = wait_seq(cs, "A", 0), wait_seq(cs, "B", 0), wait_seq(cs, "C", 0)
    p, sender, fb = make_pipeline(index, "", cs, tmp_path)
    p.concurrent = False
    assert p.queue_sequence(a) is None
    assert p.queue_sequence(b) is not None  # one waiting already
    p.concurrent = True
    assert p.queue_sequence(b) is None
    assert p.queue_sequence(c) is None
    d = wait_seq(cs, "D", 0)
    assert p.queue_sequence(d) is not None  # three at once is the limit
    while True:
        try:
            p.run_job(p._exec_q.get_nowait())
        except queue.Empty:
            break
    assert not p.busy


def test_abort_stops_every_run(index, tmp_path):  # noqa: F811
    cs = CommandSet()
    one, two = wait_seq(cs, "One", 3000), wait_seq(cs, "Two", 3000)
    p, sender, fb = make_pipeline(index, "", cs, tmp_path)
    p.start()
    try:
        p.queue_sequence(one)
        p.queue_sequence(two)
        deadline = time.time() + 2
        while len(p._running) < 2 and time.time() < deadline:
            time.sleep(0.01)
        t = time.perf_counter()
        assert p.abort()
        while p.busy and time.time() < deadline + 2:
            time.sleep(0.01)
        assert not p.busy and time.perf_counter() - t < 1
    finally:
        p.stop()
    assert "down g" not in sender.sequence()


def test_closing_mid_sequence_lets_go_of_its_keys(index, tmp_path):  # noqa: F811
    """A sequence holding a key down when NOVA closes stops and lets go, so no
    key is left down in the game."""
    from dudecmd.store.commands import HOLD_DOWN

    cs = CommandSet()
    seq = cs.add_sequence("Hold")
    seq.steps = [act(GEAR, held=HOLD_DOWN), SequenceStep(WAIT_STEP, wait_ms=5000)]
    p, sender, fb = make_pipeline(index, "", cs, tmp_path)
    p.start()
    assert p.queue_sequence(seq) is None
    deadline = time.time() + 2
    while "down g" not in sender.sequence() and time.time() < deadline:
        time.sleep(0.01)
    assert "down g" in sender.sequence()
    t = time.perf_counter()
    p.stop()
    assert time.perf_counter() - t < 1.5
    assert sender.sequence().count("down g") == sender.sequence().count("up g")
