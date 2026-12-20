"""Mouse steps: a left click at a fixed point, or a slide from one point to another.

The points are screen pixels the player marked when they made the step. Nothing here
looks at the screen; a step goes to the same place every time.

A slide holds the left button and moves along X first, then along Y, never both at once,
at an even, hand-like speed. That's the shortest path that keeps to one axis at a time,
which is what sliders and scroll bars want. The pointer stays where the step left it.
"""

from __future__ import annotations

import math
import threading
from collections.abc import Callable

from dudecmd.input.base import InputSender, MouseUnavailable
from dudecmd.input.keymap import lookup
from dudecmd.input.player import ABORTED, GUARD_FAILED, OK, precise_sleep
from dudecmd.store.commands import (
    CLICK_STEP,
    CLICK_TEXT_STEP,
    SLIDE_STEP,
    TYPE_STEP,
    WAIT_TEXT_STEP,
    SequenceStep,
)

LEFT = lookup("mouse1")
SPEED_PX_S = 1200  # slide speed
TICK_S = 0.008  # one small move this often while sliding
SETTLE_MS = 40  # after moving onto a point, before the button goes down or up
CLICK_MS = 40  # how long a click holds the button


def path(step: SequenceStep) -> list[tuple[int, int]]:
    """The points a step visits: one for a click; start, corner, end for a slide (the
    corner left out when the slide only goes along one axis)."""
    if step.type == CLICK_STEP:
        return [(step.x, step.y)]
    out = [(step.x, step.y)]
    for p in ((step.x2, step.y), (step.x2, step.y2)):
        if p != out[-1]:
            out.append(p)
    return out


def distance(step: SequenceStep) -> tuple[int, int]:
    """Pixels along X and along Y (signed: right and down are positive)."""
    if step.type != SLIDE_STEP:
        return 0, 0
    return step.x2 - step.x, step.y2 - step.y


def duration_ms(step: SequenceStep) -> int:
    """How long the step takes, not counting its wait after."""
    if step.type == CLICK_STEP:
        return SETTLE_MS + CLICK_MS
    dx, dy = distance(step)
    legs = sum(1 for d in (dx, dy) if d)
    travel = (abs(dx) + abs(dy)) * 1000 / SPEED_PX_S
    return int(SETTLE_MS * (2 + legs) + travel)


def describe(step: SequenceStep) -> str:
    if step.type == CLICK_TEXT_STEP:
        return f"Click Text “{step.text}”" if step.text else "Click Text"
    if step.type == WAIT_TEXT_STEP:
        return f"Wait for Text “{step.text}”" if step.text else "Wait for Text"
    if step.type == TYPE_STEP:
        return f"Type Text “{step.text}”" if step.text else "Type Text"
    tag = f" ({step.caption})" if step.caption else ""
    if step.type == CLICK_STEP:
        return f"Click At {step.x}, {step.y}{tag}"
    dx, dy = distance(step)
    parts = []
    if dx:
        parts.append(f"{abs(dx)} px {'right' if dx > 0 else 'left'}")
    if dy:
        parts.append(f"{abs(dy)} px {'down' if dy > 0 else 'up'}")
    return f"Slide from {step.x}, {step.y}{tag}: " + (", then ".join(parts) or "no distance")


def _glide(
    sender: InputSender,
    start: tuple[int, int],
    end: tuple[int, int],
    abort: threading.Event | None,
    sleep: Callable[[float, threading.Event | None], bool],
) -> bool:
    """Move in a straight line (one axis) at SPEED_PX_S. False if aborted."""
    dist = max(abs(end[0] - start[0]), abs(end[1] - start[1]))
    n = max(1, math.ceil(dist / (SPEED_PX_S * TICK_S)))
    for i in range(1, n + 1):
        x = round(start[0] + (end[0] - start[0]) * i / n)
        y = round(start[1] + (end[1] - start[1]) * i / n)
        sender.move_mouse(x, y)
        if not sleep(TICK_S, abort):
            return False
    return True


def run_mouse_step(
    step: SequenceStep,
    sender: InputSender,
    *,
    guard: Callable[[], str | None] | None = None,
    abort: threading.Event | None = None,
    sleep: Callable[[float, threading.Event | None], bool] = precise_sleep,
) -> tuple[str, str]:
    """Run one click or slide. Returns (status, reason)."""
    if guard is not None and (why := guard()):
        return GUARD_FAILED, why
    points = path(step)
    try:
        sender.move_mouse(*points[0])
        if not sleep(SETTLE_MS / 1000, abort):
            return ABORTED, "Aborted."
        if sender.is_physically_down(LEFT):
            return GUARD_FAILED, "Your left mouse button is held down."
        sender.press(LEFT)
        try:
            if step.type == CLICK_STEP:
                if not sleep(CLICK_MS / 1000, abort):
                    return ABORTED, "Aborted."
                return OK, ""
            if not sleep(SETTLE_MS / 1000, abort):
                return ABORTED, "Aborted."
            for a, b in zip(points, points[1:], strict=False):
                if guard is not None and (why := guard()):
                    return GUARD_FAILED, why
                if not _glide(sender, a, b, abort, sleep) or not sleep(SETTLE_MS / 1000, abort):
                    return ABORTED, "Aborted."
            return OK, ""
        finally:
            sender.release(LEFT)  # never leave the button down, whatever happened
    except MouseUnavailable as exc:
        return GUARD_FAILED, str(exc)
