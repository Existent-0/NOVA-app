"""Plan and run a sequence: each action step pressed exactly like a single voice command.

Timing rules:
* Every action step uses the game's own timing for its bind (``build_plan``). A hold
  action is held at least as long as the game needs; a step's ``hold_ms`` can only make
  it longer. That minimum is what the editor shows and what this runner sends.
* "Delay after" and Wait steps start once the previous key has been released.
* A sequence runs once. Over ``MAX_RUNTIME_MS`` (planned) it doesn't start at all, and a
  wall-clock deadline stops it if something makes it run long anyway.
* Abort stops it at once; the player releases any key it is holding.
* If the guard fails (Star Citizen lost focus), the rest of the sequence is canceled.
* A message step shows its line on the overlay and takes no time; it presses nothing.
* A mouse step (Click At, Slide) goes to the fixed points it was made with; see mouse.py.
* A "hold down" step keeps its key down while the next steps run, until a "let go" step
  for the same action, or the end of the sequence (or an abort), lets go.
* A generic step presses its key as it is, a plain tap or hold with no keybind behind it.
* A text step (Click Text, Wait for Text) looks for its text in the game window every
  half second or so, for up to its wait_ms. Click Text then clicks the middle of it; Wait
  for Text carries on. If the text never shows, or Optical Character Recognition is off,
  the sequence stops there: the steps after it were made for that screen.
* A Type Text step types its text, one key after another, into whatever has the keyboard
  (usually a box a Click Text step just clicked); see type_text.py.
"""

from __future__ import annotations

import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from dudecmd.importer.model import Action
from dudecmd.input.activation import Plan, TimingSettings, UnsupportedBind, build_plan
from dudecmd.input.base import InputSender
from dudecmd.input.player import ABORTED, GUARD_FAILED, OK, play, precise_sleep
from dudecmd.store.commands import (
    ACTION_STEP,
    GENERIC,
    HOLD_DOWN,
    LET_GO,
    MAX_RUNTIME_MS,
    MESSAGE_STEP,
    MOUSE_STEPS,
    RUNTIME_LIMIT,
    TEXT_STEPS,
    TYPE_STEP,
    WAIT_STEP,
    Sequence,
    SequenceStep,
    duration_text,
)

TOO_LONG = "too_long"
LOOK_AGAIN_S = 0.25  # rest between looks for a text step's text (a look takes ~0.5 s)
OCR_OFF = "Requires optical character recognition, which is turned off in Settings."
VARIANCE_MS = 20  # gaps between steps vary by 0-20 ms, so runs aren't machine-identical


def _gap(ms: int, rng: random.Random | None = None) -> float:
    """Seconds to wait for a gap of ``ms``, plus a small random variance."""
    return (ms + (rng or random).uniform(0, VARIANCE_MS)) / 1000


@dataclass
class PlannedStep:
    number: int  # 1-based position in the editor
    step: SequenceStep
    label: str
    plan: Plan | None = None  # None: wait step, or an action that can't be pressed
    problem: str = ""  # why an action step will be skipped
    game: bool = False  # it has no key, but the game can do it itself

    @property
    def runnable(self) -> bool:
        if self.step.type in (*TEXT_STEPS, TYPE_STEP):
            return not self.problem
        return self.step.type in (WAIT_STEP, MESSAGE_STEP, *MOUSE_STEPS) or (
            self.plan is not None or self.game
        )

    @property
    def duration_ms(self) -> int:
        """Time this step takes, including its delay after."""
        if self.step.type == WAIT_STEP:
            return self.step.wait_ms
        if self.step.type in MOUSE_STEPS:
            from dudecmd.sequences.mouse import duration_ms

            return duration_ms(self.step) + self.step.delay_after_ms
        if self.step.type in TEXT_STEPS:  # the longest it can take: looking the whole time
            return self.step.wait_ms + self.step.delay_after_ms
        if self.step.type == TYPE_STEP:
            from dudecmd.sequences.type_text import duration_ms

            return duration_ms(self.step) + self.step.delay_after_ms
        if self.step.type == MESSAGE_STEP:
            return 0
        if self.plan is None:
            return self.step.delay_after_ms + (self.step.hold_ms or 0) if self.game else 0
        if self.step.held:  # the key goes down (or up) and the sequence carries on
            return self.step.delay_after_ms
        return self.plan.duration_ms + self.step.delay_after_ms


@dataclass
class SequencePlan:
    sequence: Sequence
    steps: list[PlannedStep]

    @property
    def total_ms(self) -> int:
        return sum(s.duration_ms for s in self.steps)

    @property
    def too_long(self) -> bool:
        return self.total_ms > MAX_RUNTIME_MS

    @property
    def runnable_actions(self) -> int:
        return sum(
            1
            for s in self.steps
            if (s.step.type == ACTION_STEP and s.runnable)
            or s.step.type in MOUSE_STEPS
            or (s.step.type in (*TEXT_STEPS, TYPE_STEP) and s.runnable)
        )

    @property
    def skipped(self) -> list[PlannedStep]:
        return [s for s in self.steps if not s.runnable]


def plan_sequence(
    seq: Sequence,
    actions: dict[str, Action],
    modes: dict,
    timing: TimingSettings | None = None,
    game=None,
) -> SequencePlan:
    """game: input.game_action.GameActions, which can do some steps that have no key."""
    from dudecmd.pipeline import bind_from_key, choose_bind, key_label

    timing = timing or TimingSettings()
    out: list[PlannedStep] = []
    for i, step in enumerate(seq.steps, 1):
        if not step.enabled:
            continue
        if step.type == WAIT_STEP:
            out.append(PlannedStep(i, step, f"Wait {step.wait_ms} ms"))
            continue
        if step.type == MESSAGE_STEP:
            out.append(PlannedStep(i, step, f"Message: {step.message}"))
            continue
        if step.type in MOUSE_STEPS:
            from dudecmd.sequences.mouse import describe

            out.append(PlannedStep(i, step, describe(step)))
            continue
        if step.type in TEXT_STEPS:
            from dudecmd.sequences.mouse import describe

            problem = "" if step.text.strip() else "no text to look for"
            out.append(PlannedStep(i, step, describe(step), problem=problem))
            continue
        if step.type == TYPE_STEP:
            from dudecmd.sequences.mouse import describe
            from dudecmd.sequences.type_text import untypable

            problem = "" if step.text else "no text to type"
            if bad := untypable(step.text):
                problem = f"can't type {' '.join(bad)}"
            out.append(PlannedStep(i, step, describe(step), problem=problem))
            continue
        if step.action_id == GENERIC:
            label = f"Press {key_label(step.bind_choice)}"
            bind = bind_from_key(step.bind_choice)
            if bind is None:
                out.append(PlannedStep(i, step, label, problem="no key to press"))
                continue
        else:
            action = actions.get(step.action_id or "")
            if action is None:
                out.append(PlannedStep(i, step, step.action_id or "?", problem="action not found"))
                continue
            label = action.label
            bind = choose_bind(action, step.bind_choice, timing.prefer_device)
            if bind is None:
                if game is not None and game.call(action.id, None, step.hold_ms, bool(step.held)):
                    out.append(PlannedStep(i, step, label, game=True))
                else:
                    out.append(PlannedStep(i, step, label, problem="no keyboard or mouse bind"))
                continue
        try:
            plan = build_plan(bind, modes, timing, hold_ms=step.hold_ms)
        except UnsupportedBind as exc:
            out.append(PlannedStep(i, step, label, problem=str(exc)))
            continue
        if step.held == HOLD_DOWN:
            label = f"Hold Down: {label}"
        elif step.held == LET_GO:
            label = f"Let Go: {label}"
        out.append(PlannedStep(i, step, label, plan))
    return SequencePlan(seq, out)


@dataclass
class SequenceResult:
    status: str  # ok | aborted | guard_failed | too_long
    reason: str = ""
    pressed: list[str] = field(default_factory=list)  # labels of actions sent
    skipped: list[str] = field(default_factory=list)  # "3. Label: why"
    skipped_held: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status == OK

    def summary(self) -> str:
        n = len(self.pressed)
        text = f"{n} action{'s' if n != 1 else ''}"
        if self.skipped:
            text += f"; skipped {', '.join(self.skipped)}"
        return text


def run_sequence(
    sp: SequencePlan,
    sender: InputSender,
    *,
    guard: Callable[[], str | None] | None = None,
    abort: threading.Event | None = None,
    sleep: Callable[[float, threading.Event | None], bool] = precise_sleep,
    clock: Callable[[], float] = time.perf_counter,
    on_step: Callable[[PlannedStep], None] | None = None,
    rng: random.Random | None = None,
    on_message: Callable[[SequenceStep], None] | None = None,
    finder=None,
    game: Callable | None = None,
) -> SequenceResult:
    """`game` has the game do an action step itself: called with the step and its key press,
    it returns the result, or None to press the key. `finder` looks for text in the game
    window for text steps (a TextFinder from dudecmd.ocr.find); None while Optical
    Character Recognition is off."""
    result = SequenceResult(OK)
    result.skipped = [f"{s.number}. {s.label}: {s.problem}" for s in sp.skipped]
    if sp.too_long:
        result.status = TOO_LONG
        result.reason = (
            f"Sequence takes {duration_text(sp.total_ms)}; the limit is {RUNTIME_LIMIT}."
        )
        return result
    deadline = clock() + MAX_RUNTIME_MS / 1000 + 1.0  # planned time plus slack
    held: set[str] = set()
    kept: dict[str, list] = {}  # action id -> keys a "hold down" step left down
    try:
        _run_steps(
            sp,
            sender,
            result,
            held,
            kept,
            guard,
            abort,
            sleep,
            clock,
            deadline,
            on_step,
            rng,
            on_message,
            finder,
            game,
        )
    finally:
        for keys in reversed(list(kept.values())):  # never leave a key down
            for k in reversed(keys):
                sender.release(k)
    result.skipped_held = sorted(held)
    return result


def _held_id(step: SequenceStep) -> str:
    """Which "hold down" a "let go" step ends: the action, or for a generic step its key."""
    if step.action_id == GENERIC:
        return f"{GENERIC}:{step.bind_choice or ''}"
    return step.action_id or ""


def _run_text_step(step, sender, finder, guard, abort, sleep, clock) -> tuple[str, str]:
    """Look for the step's text until it shows or its time is up; Click Text then clicks
    it. Returns (status, reason)."""
    from dudecmd.store.commands import CLICK_STEP, CLICK_TEXT_STEP

    if finder is None or not finder.ready:
        return GUARD_FAILED, OCR_OFF
    end = clock() + step.wait_ms / 1000
    while True:
        if guard is not None and (why := guard()):
            return GUARD_FAILED, why
        at = finder.find(step.text)
        if at is not None:
            break
        if clock() >= end:
            return GUARD_FAILED, f"“{step.text}” didn't show up on screen."
        if not sleep(LOOK_AGAIN_S, abort):
            return ABORTED, "Aborted."
    if step.type != CLICK_TEXT_STEP:
        return OK, ""
    from dudecmd.sequences.mouse import run_mouse_step

    click = SequenceStep(CLICK_STEP, x=at[0], y=at[1])
    return run_mouse_step(click, sender, guard=guard, abort=abort, sleep=sleep)


def _run_steps(
    sp,
    sender,
    result,
    held,
    kept,
    guard,
    abort,
    sleep,
    clock,
    deadline,
    on_step,
    rng,
    on_message,
    finder=None,
    game=None,
) -> None:
    for ps in sp.steps:
        if not ps.runnable:
            continue
        if abort is not None and abort.is_set():
            result.status, result.reason = ABORTED, "Aborted."
            break
        if clock() > deadline:
            result.status, result.reason = (
                ABORTED,
                f"Stopped at the {RUNTIME_LIMIT} limit.",
            )
            break
        if on_step is not None:
            on_step(ps)
        if ps.step.type == WAIT_STEP:
            if not sleep(_gap(ps.step.wait_ms, rng), abort):
                result.status, result.reason = ABORTED, "Aborted."
                break
            continue
        if ps.step.type == MESSAGE_STEP:
            if on_message is not None:
                on_message(ps.step)
            continue
        if ps.step.type in TEXT_STEPS:
            status, reason = _run_text_step(ps.step, sender, finder, guard, abort, sleep, clock)
        elif ps.step.type == TYPE_STEP:
            from dudecmd.sequences.type_text import run_type_step

            status, reason = run_type_step(ps.step, sender, guard=guard, abort=abort, sleep=sleep)
        elif ps.step.type in MOUSE_STEPS:
            from dudecmd.sequences.mouse import run_mouse_step

            status, reason = run_mouse_step(ps.step, sender, guard=guard, abort=abort, sleep=sleep)
        elif ps.step.held == HOLD_DOWN:
            from dudecmd.input.player import press_and_keep

            r, keys = press_and_keep(ps.plan, sender, guard=guard, abort=abort)
            if keys:
                kept.setdefault(_held_id(ps.step), []).extend(keys)
            held.update(r.skipped_held)
            status, reason = r.status, r.reason
        elif ps.step.held == LET_GO:
            for k in reversed(kept.pop(_held_id(ps.step), [])):
                sender.release(k)
            status, reason = OK, ""
        else:
            r = None
            if game is not None and ps.step.action_id != GENERIC:
                r = game(ps.step, ps.plan)
            if r is None and ps.plan is not None:
                r = play(ps.plan, sender, guard=guard, abort=abort, sleep=sleep)
            if r is None or r.status not in (OK, ABORTED, GUARD_FAILED):
                # The game wouldn't do this one. The rest go on, as they do after a key press
                # the game ignores.
                result.skipped.append(f"{ps.number}. {ps.label}: {r.reason if r else 'no key'}")
                if ps.step.delay_after_ms and not sleep(_gap(ps.step.delay_after_ms, rng), abort):
                    result.status, result.reason = ABORTED, "Aborted."
                    break
                continue
            held.update(r.skipped_held)
            status, reason = r.status, r.reason
        if status == GUARD_FAILED:
            result.status = GUARD_FAILED
            result.reason = f"{reason} Stopped at step {ps.number} ({ps.label})."
            break
        if status == ABORTED:
            result.status, result.reason = ABORTED, "Aborted."
            break
        result.pressed.append(ps.label)
        if ps.step.delay_after_ms and not sleep(_gap(ps.step.delay_after_ms, rng), abort):
            result.status, result.reason = ABORTED, "Aborted."
            break
