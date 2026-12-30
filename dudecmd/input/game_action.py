"""Doing what the player asked by asking the game, instead of pressing its key.

Star Citizen performs a list of actions itself when Game Telemetry Actions is on, whatever
they're bound to, or with nothing bound. A command, a Macro Pad button, or a Sequence step
goes this way when it can, and presses the key when it can't.

This is the only place that calls Link.trigger(), and only the pipeline calls this, for
something the player just said or pressed. What a telemetry frame says never leads here.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass

from dudecmd.input.activation import CONTINUOUS, HOLD, TAP, Plan
from dudecmd.input.player import ABORTED, GUARD_FAILED, OK, PlayResult, precise_sleep

ANSWER_S = 0.5  # how long the game gets to answer
AGAIN_S = 0.21  # the game ignores the same action twice within 200 ms
MAX_SILENT = 2  # unanswered this many times in a row: keys, until the next connection

REFUSED = {
    "FILTERED": "The game is blocking that right now.",
    "MAP_INACTIVE": "The game can't do that from where you are.",
    "RATE_LIMITED": "The game was still doing the last one.",
}
NO_ANSWER = "The game didn't answer, so it may not have happened."
NO_WAY = "It has no key, and the game can't do it right now."


@dataclass(frozen=True)
class Call:
    name: str
    hold_ms: int | None = None


class GameActions:
    def __init__(self, link: Callable, on: Callable[[], bool]) -> None:
        """link: the Game Link connection, or None. on: the player's setting."""
        self._link, self._on = link, on
        self._session = None  # the connection the next two are about
        self._works = False  # it has performed one, so its refusals can be believed
        self._silent = 0

    def _ready(self):
        link = self._link()
        if link is None or not self._on():
            return None
        session = (id(link), link.connected_at)
        if session != self._session:
            self._session, self._works, self._silent = session, False, 0
        return link if self._silent < MAX_SILENT else None

    def call(
        self, action_id: str, plan: Plan | None, hold_ms: int | None = None, kept: bool = False
    ) -> Call | None:
        """How to ask the game for this, or None to press its key. plan: the key press, if
        it has a key. kept: the key stays down until it's let go."""
        link = self._ready()
        name = action_id.rpartition("/")[2]
        if link is None or kept or not link.can_trigger(name):
            return None
        holdable = any(a.action_name == name and a.holdable for a in link.actions)
        if plan is None:
            return Call(name, hold_ms if holdable and hold_ms else None)
        # A held key can be let go early by Abort. The game's own holds can't.
        if holdable and plan.family in (HOLD, CONTINUOUS):
            return None
        if hold_ms and plan.family == TAP:
            return None
        return Call(name)

    def perform(
        self,
        call: Call,
        guard: Callable[[], str | None] | None = None,
        abort: threading.Event | None = None,
        has_key: bool = True,
        sleep=precise_sleep,
    ) -> PlayResult | None:
        """Ask the game. None: it didn't happen, and pressing the key instead is safe."""
        link = self._ready()
        if link is None:
            return None
        if abort is not None and abort.is_set():
            return PlayResult(ABORTED, "Aborted.")
        if guard is not None and (why := guard()):
            return PlayResult(GUARD_FAILED, why)
        r = link.trigger(call.name, call.hold_ms, timeout=ANSWER_S)
        if r.status == "RATE_LIMITED":
            if not sleep(AGAIN_S, abort):
                return PlayResult(ABORTED, "Aborted.")
            if guard is not None and (why := guard()):
                return PlayResult(GUARD_FAILED, why)
            r = link.trigger(call.name, call.hold_ms, timeout=ANSWER_S)
        if r.ok:
            self._works, self._silent = True, 0
            if call.hold_ms and not sleep(call.hold_ms / 1000, abort):
                return PlayResult(ABORTED, "Aborted.")
            return PlayResult(OK, via=f"game action {call.name}")
        if r.status == "TIMEOUT":  # it may have happened: a key as well could undo it
            self._silent += 1
            return PlayResult("no_answer", NO_ANSWER)
        if r.reached_game:
            self._silent = 0
        if r.status in REFUSED and (self._works or not has_key):
            return PlayResult("refused", REFUSED[r.status])
        return None

    def status(self) -> str:
        """For Diagnostics."""
        link = self._link()
        if link is None or not self._on():
            return "Off"
        if self._ready() is None:
            return "Pressing keys: the game isn't answering"
        if not link.actions:
            return "Pressing keys: the game hasn't listed any"
        return "Working" if self._works else "Ready"
