"""Play a Plan through an InputSender.

Safety rules (spec, "Key injection"):
* Release only keys the app pressed.
* Never press or release a key the user is already physically holding.
* A guard (e.g. "Star Citizen is the active window") is checked before every press;
  if it fails, everything already pressed is released and the plan stops.
* An abort event stops the plan at once and releases held keys.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from dudecmd.input.activation import DOWN, UP, WAIT, WHEEL, Plan
from dudecmd.input.base import InputSender
from dudecmd.input.keymap import KeyInfo

OK = "ok"
ABORTED = "aborted"
GUARD_FAILED = "guard_failed"


@dataclass
class PlayResult:
    status: str
    reason: str = ""
    skipped_held: list[str] = field(default_factory=list)
    via: str = ""  # how, when it wasn't a key press (input.game_action)

    @property
    def ok(self) -> bool:
        return self.status == OK


def precise_sleep(seconds: float, abort: threading.Event | None = None) -> bool:
    """Sleep accurately (coarse sleep, then spin the last ~2 ms). False if aborted."""
    end = time.perf_counter() + seconds
    while True:
        remaining = end - time.perf_counter()
        if abort is not None and abort.is_set():
            return False
        if remaining <= 0:
            return True
        if remaining > 0.003:
            # Wake at least every 20 ms to notice an abort.
            if abort is not None:
                if abort.wait(min(remaining - 0.002, 0.02)):
                    return False
            else:
                time.sleep(remaining - 0.002)


def play(
    plan: Plan,
    sender: InputSender,
    *,
    guard: Callable[[], str | None] | None = None,
    abort: threading.Event | None = None,
    sleep: Callable[[float, threading.Event | None], bool] = precise_sleep,
) -> PlayResult:
    """Run the plan. ``guard`` returns None when it's fine to send, else a reason."""
    pressed: list[KeyInfo] = []
    skipped: set[str] = set()
    result = PlayResult(OK)

    def release_all() -> None:
        for k in reversed(pressed):
            sender.release(k)
        pressed.clear()

    # Waits are measured from the first event against an absolute schedule, so the
    # small cost of each send/guard check doesn't add up across a long chord.
    start: float | None = None
    planned_s = 0.0
    try:
        for step in plan.steps:
            if abort is not None and abort.is_set():
                result = PlayResult(ABORTED, "Aborted.")
                break
            if step.op == WAIT:
                planned_s += step.ms / 1000.0
                if start is None:
                    start = time.perf_counter()
                remaining = start + planned_s - time.perf_counter()
                if not sleep(max(0.0, remaining), abort):
                    result = PlayResult(ABORTED, "Aborted.")
                    break
                continue
            if start is None:
                start = time.perf_counter()
            if step.op in (DOWN, WHEEL) and guard is not None:
                reason = guard()
                if reason:
                    result = PlayResult(GUARD_FAILED, reason)
                    break
            key = step.key
            if step.op == DOWN:
                if sender.is_physically_down(key):
                    skipped.add(key.token)
                    continue
                sender.press(key)
                pressed.append(key)
            elif step.op == UP:
                if key.token in skipped:
                    continue
                if any(p.token == key.token for p in pressed):
                    sender.release(key)
                    pressed[:] = [p for p in pressed if p.token != key.token]
            elif step.op == WHEEL:
                sender.wheel(key)
    finally:
        release_all()
    result.skipped_held = sorted(skipped)
    return result


def press_and_keep(
    plan: Plan,
    sender: InputSender,
    *,
    guard: Callable[[], str | None] | None = None,
    abort: threading.Event | None = None,
) -> tuple[PlayResult, list[KeyInfo]]:
    """Press a hold action's keys and leave them down (Accessibility: sticky holds).

    Runs the plan up to its last key-down and returns the keys still held, in the order
    they went down. The caller lets go of them later. If anything stops it part way,
    whatever went down is let go straight away and nothing is returned as held.
    """
    steps = list(plan.steps)
    last_down = max((i for i, s in enumerate(steps) if s.op == DOWN), default=-1)
    if last_down < 0:
        return play(plan, sender, guard=guard, abort=abort), []
    pressed: list[KeyInfo] = []
    skipped: set[str] = set()
    result = PlayResult(OK)
    for step in steps[: last_down + 1]:
        if abort is not None and abort.is_set():
            result = PlayResult(ABORTED, "Aborted.")
            break
        if step.op == WAIT:
            if not precise_sleep(step.ms / 1000.0, abort):
                result = PlayResult(ABORTED, "Aborted.")
                break
            continue
        if step.op == DOWN:
            if guard is not None:
                reason = guard()
                if reason:
                    result = PlayResult(GUARD_FAILED, reason)
                    break
            if sender.is_physically_down(step.key):
                skipped.add(step.key.token)
                continue
            sender.press(step.key)
            pressed.append(step.key)
        elif step.op == UP and any(p.token == step.key.token for p in pressed):
            sender.release(step.key)
            pressed[:] = [p for p in pressed if p.token != step.key.token]
    result.skipped_held = sorted(skipped)
    if result.status != OK:
        for k in reversed(pressed):
            sender.release(k)
        return result, []
    return result, pressed
