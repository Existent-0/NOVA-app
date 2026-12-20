"""Mouse steps: Click At and Slide, at fixed points."""

from __future__ import annotations

import threading

from test_joined import qapp  # noqa: F401
from test_sequences import GEAR, Clock, act, actions
from test_voice import index  # noqa: F401

from dudecmd.input.arbiter import ArbitratedSender, KeyArbiter
from dudecmd.input.base import RecordingSender
from dudecmd.input.player import ABORTED, GUARD_FAILED, OK
from dudecmd.sequences.mouse import describe, duration_ms, path, run_mouse_step
from dudecmd.sequences.runner import plan_sequence, run_sequence
from dudecmd.store.commands import (
    CLICK_STEP,
    MIN_MOUSE_GAP_MS,
    SLIDE_STEP,
    Sequence,
    SequenceStep,
)


def click(x=100, y=200, **kw):
    return SequenceStep(CLICK_STEP, x=x, y=y, **kw)


def slide(x, y, x2, y2, **kw):
    return SequenceStep(SLIDE_STEP, x=x, y=y, x2=x2, y2=y2, **kw)


def test_mouse_steps_save_and_load():
    for st in (click(5, -7, delay_after_ms=300), slide(10, 20, 410, 140)):
        back = SequenceStep.from_json(st.to_json())
        assert (back.type, back.x, back.y, back.x2, back.y2) == (st.type, st.x, st.y, st.x2, st.y2)
    # Too short a wait after is raised to the minimum; silly coordinates are clamped.
    st = SequenceStep.from_json({"type": "click", "x": 10**9, "y": "?", "delay_after_ms": 0})
    assert st.delay_after_ms == MIN_MOUSE_GAP_MS and st.x == 32_000 and st.y == 0


def test_a_sequence_has_no_limit_on_mouse_steps():
    d = {"id": "s", "name": "S", "steps": [click().to_json() for _ in range(40)]}
    assert Sequence.from_json(d).mouse_count == 40


def test_a_slide_goes_along_x_then_y():
    assert path(slide(0, 0, 300, 100)) == [(0, 0), (300, 0), (300, 100)]
    assert path(slide(0, 0, 0, 100)) == [(0, 0), (0, 100)]  # one axis: no corner
    assert describe(slide(50, 60, 10, 260)) == "Slide from 50, 60: 40 px left, then 200 px down"
    assert duration_ms(slide(0, 0, 1200, 0)) > 1000  # 1200 px at 1200 px/s


def test_a_click_moves_then_clicks():
    s = RecordingSender(Clock())
    assert run_mouse_step(click(100, 200), s, sleep=lambda t, a: True) == (OK, "")
    assert s.sequence() == ["move 100,200", "down mouse1", "up mouse1"]


def test_a_slide_never_moves_both_axes_at_once():
    s = RecordingSender(Clock())
    run_mouse_step(slide(0, 0, 100, 50), s, sleep=lambda t, a: True)
    ops = s.sequence()
    assert ops[0] == "move 0,0" and ops[1] == "down mouse1" and ops[-1] == "up mouse1"
    moves = [tuple(map(int, o.split()[1].split(","))) for o in ops if o.startswith("move")]
    assert moves[-1] == (100, 50)
    for (ax, ay), (bx, by) in zip(moves, moves[1:], strict=False):
        assert ax == bx or ay == by  # one axis per move
    corner = moves.index((100, 0))
    assert all(y == 0 for _x, y in moves[:corner]) and all(x == 100 for x, _y in moves[corner:])


def test_abort_mid_slide_lets_go_of_the_button():
    s = RecordingSender(Clock())
    abort = threading.Event()
    calls = iter(range(100))

    def sleep(t, a):
        if next(calls) == 5:
            abort.set()
        return not abort.is_set()

    status, _ = run_mouse_step(slide(0, 0, 500, 0), s, abort=abort, sleep=sleep)
    assert status == ABORTED and s.sequence()[-1] == "up mouse1"


def test_mouse_steps_stop_when_the_game_isnt_in_front():
    s = RecordingSender(Clock())
    status, why = run_mouse_step(click(), s, guard=lambda: "Not focused.")
    assert status == GUARD_FAILED and s.events == []


def test_no_mouse_pointer_stops_the_sequence(index):  # noqa: F811
    class NoPointer(RecordingSender):
        def move_mouse(self, x, y):
            from dudecmd.input.base import MouseUnavailable

            raise MouseUnavailable("No pointer here.")

    seq = Sequence("s", "S", steps=[click(), act(GEAR, delay_after_ms=0)])
    sp = plan_sequence(seq, actions(index), index.activation_modes)
    r = run_sequence(sp, NoPointer(Clock()), sleep=lambda t, a: True)
    assert r.status == GUARD_FAILED and "No pointer here." in r.reason


def test_a_sequence_with_a_click_and_a_key(index):  # noqa: F811
    seq = Sequence("s", "S", steps=[click(7, 8, delay_after_ms=150), act(GEAR, delay_after_ms=0)])
    sp = plan_sequence(seq, actions(index), index.activation_modes)
    assert sp.runnable_actions == 2 and sp.total_ms >= 150 + duration_ms(seq.steps[0])
    s = RecordingSender(Clock())
    r = run_sequence(sp, s, sleep=lambda t, a: True)
    assert r.ok and s.sequence()[:3] == ["move 7,8", "down mouse1", "up mouse1"]
    assert "down g" in s.sequence()


def test_a_move_waits_while_another_run_slides():
    a = KeyArbiter(max_wait_s=0.05)
    a.take(1, "mouse1")  # run 1 is mid-slide
    s = ArbitratedSender(RecordingSender(), a, 2)
    s.move_mouse(1, 1)
    assert a.waited_s >= 0.04


def test_hold_down_stays_held_until_let_go(index):  # noqa: F811
    from dudecmd.store.commands import HOLD_DOWN, LET_GO

    seq = Sequence(
        "s",
        "S",
        steps=[
            act(GEAR, held=HOLD_DOWN, delay_after_ms=0),
            click(5, 5, delay_after_ms=150),
            act(GEAR, held=LET_GO, delay_after_ms=0),
        ],
    )
    sp = plan_sequence(seq, actions(index), index.activation_modes)
    assert sp.steps[0].label.startswith("Hold Down:") and sp.steps[2].label.startswith("Let Go:")
    s = RecordingSender(Clock())
    assert run_sequence(sp, s, sleep=lambda t, a: True).ok
    ops = s.sequence()
    assert ops.index("down g") < ops.index("down mouse1") < ops.index("up g")


def test_a_hold_with_no_let_go_is_let_go_at_the_end(index):  # noqa: F811
    from dudecmd.store.commands import HOLD_DOWN

    seq = Sequence("s", "S", steps=[act(GEAR, held=HOLD_DOWN, delay_after_ms=0), click()])
    sp = plan_sequence(seq, actions(index), index.activation_modes)
    s = RecordingSender(Clock())
    run_sequence(sp, s, sleep=lambda t, a: True)
    assert s.sequence()[-2:] == ["up g", "up lalt"]
