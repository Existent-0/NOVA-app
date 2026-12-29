"""Says callouts one at a time, the urgent ones first.

Danger cuts in on anything else. Warnings and routine lines wait for whatever is playing and
for you to finish talking, and are dropped if they'd come too late to be true. The voice says
only what it has lines for: any other voice stays quiet.
"""

from __future__ import annotations

from dudecmd.telemetry.callouts import DANGER, ROUTINE, Callout

LATE_S = {0: 10.0, 1: 8.0, DANGER: 3.0}  # not said by then: leave it out
GAP_S = 6.0  # quiet before a routine line
# Newer news about these replaces the old: "hull at half", not "hull hit".
LATEST = {"quantum", "shields", "hull", "missile", "oxygen", "crime"}


class Speaker:
    def __init__(self, player) -> None:
        self.player = player
        self.waiting: list[tuple[float, Callout]] = []  # (when it happened, what)

    def add(self, callouts: list[Callout], switches: dict, now: float) -> None:
        for c in callouts:
            if not switches.get(c.kind, True) or not self.player.has(c.clip):
                continue
            if c.kind in LATEST:
                self.waiting = [(t, w) for t, w in self.waiting if w.kind != c.kind]
            self.waiting.append((now, c))

    def tick(self, now: float, listening: bool = False) -> Callout | None:
        """Say the next line if it's time to. Returns what was said."""
        self.waiting = [(t, c) for t, c in self.waiting if now - t <= LATE_S[c.urgency]]
        if not self.waiting:
            return None
        item = max(self.waiting, key=lambda w: (w[1].urgency, -w[0]))
        c = item[1]
        quiet = self.player.quiet_for(now)
        if c.urgency == DANGER:
            ready = quiet > 0 or not self.player.in_danger(now)
        else:
            ready = not listening and quiet > (GAP_S if c.urgency == ROUTINE else 0.3)
        if not ready:
            return None
        self.waiting.remove(item)
        self.player.callout(c.clip, danger=c.urgency == DANGER)
        return c
