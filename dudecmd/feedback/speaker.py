"""Says callouts one at a time, the urgent ones first.

Danger cuts in on anything else. Warnings and routine lines wait for whatever is playing and
for you to finish talking, and are dropped if they'd come too late to be true. The voice says
only what it has lines for: any other voice stays quiet.

A fight can take the shields and most of the hull in a second or two. Then only the worst of
it is worth saying: worse damage replaces a lesser line that's waiting, and cuts off one
that's playing.
"""

from __future__ import annotations

from dataclasses import replace

from dudecmd.telemetry.callouts import DANGER, ROUTINE, Callout, said_as

LATE_S = {0: 10.0, 1: 8.0, DANGER: 3.0}  # not said by then: leave it out
# Old news sooner than the rest.
LATE_CLIP_S = {"targeted": 3.0, "missilelock": 2.0, "sinking": 3.0, "pullup": 1.0, "fall": 5.0}
HEIGHTS = ("heightkilometer", "heightfivehundred", "heightthreehundred", "heighthundred")
LATE_CLIP_S |= dict.fromkeys(HEIGHTS, 1.5)
LATE_CLIP_S["gearup"] = 4.0
LATE_CLIP_S["helmetboard"] = 16.0  # it waits for the greeting, which can take its time
HELMET_THEN_AIR_S = 4.0  # "you can't breathe here" already says why the oxygen falls
GAP_S = 6.0  # quiet before a routine line
# Newer news about these replaces the old: "hull at half", not "hull hit".
LATEST = {
    "quantum",
    "missile",
    "oxygen",
    "crime",
    "gravity",
    "armistice",
    "falling",
    "height",
    "pods",
}
# From least to worst: a missile drops the lock still waiting to be said.
AIMED = {"targeted": 1, "missilelock": 2, "missile": 3}
# Damage to the ship, from least to worst.
DAMAGE = {
    clip: rank
    for rank, clip in enumerate(
        ("shieldhit", "hullhit", "hullthreequarters", "shielddown", "hullhalf", "hullquarter"), 1
    )
}
# Said after a moment, in case worse follows. Shields down and hull at 25% never wait.
SETTLE_S = {"shieldhit": 0.8, "hullhit": 0.8, "hullthreequarters": 0.5, "hullhalf": 0.5}
REPORT_LATE_S = 6.0  # after "status report", it has to start by then
ALMOST_DONE_S = 0.4  # a line this close to its end gets to finish


class Speaker:
    def __init__(self, player) -> None:
        self.player = player
        self.waiting: list[tuple[float, Callout]] = []  # (when it happened, what)
        self.saying: str | None = None  # the last danger callout said
        self.report: list[tuple[str, ...]] = []  # a status report, waiting to be said
        self.report_at = float("-inf")
        self.helmet_at = float("-inf")  # when it last warned about the air with it off

    def add(
        self, callouts: list[Callout], switches: dict, now: float, notices: dict | None = None
    ) -> None:
        """switches: by callout. notices: by notification (callouts.said_as)."""
        for c in callouts:
            clip = said_as(c.clip, switches, notices or {})
            if clip is None or not self.player.has(clip):
                continue
            c = replace(c, clip=clip)
            if c.clip == "helmetair":
                self.helmet_at = now
            elif c.clip == "oxygen" and now - self.helmet_at < HELMET_THEN_AIR_S:
                continue  # it's said again in a few seconds if it keeps falling
            if c.kind in LATEST:
                self.waiting = [(t, w) for t, w in self.waiting if w.kind != c.kind]
            aimed = AIMED.get(c.clip)
            if aimed:
                self.waiting = [x for x in self.waiting if AIMED.get(x[1].clip, 9) >= aimed]
            rank = DAMAGE.get(c.clip)
            if rank:
                ranks = [DAMAGE.get(w.clip, 0) for _t, w in self.waiting]
                if max(ranks, default=0) > rank:
                    continue  # worse is about to be said
                self.waiting = [x for x, r in zip(self.waiting, ranks, strict=True) if r == 0]
            self.waiting.append((now, c))

    def add_report(self, groups: list[tuple[str, ...]], now: float) -> None:
        """A status report (telemetry.status.clips), asked for just now."""
        self.report, self.report_at = list(groups), now

    def _say_report(self, now: float, listening: bool) -> None:
        if now - self.report_at > REPORT_LATE_S:
            self.report = []
        elif not listening and self.player.quiet_for(now) > 0.2:
            groups, self.report = self.report, []
            self.player.say_together(groups)

    def tick(
        self, now: float, listening: bool = False, helmet: bool | None = None
    ) -> Callout | None:
        """Say the next line if it's time to. Returns what was said. helmet: as it is now."""
        if self.report:
            self._say_report(now, listening)
        self.waiting = [
            (t, c) for t, c in self.waiting if now - t <= LATE_CLIP_S.get(c.clip, LATE_S[c.urgency])
        ]
        self.waiting = [w for w in self.waiting if not self.player.asked_lately(w[1].clip, now)]
        if helmet:  # you put it on in the meantime
            self.waiting = [w for w in self.waiting if w[1].kind != "helmet"]
        settled = [w for w in self.waiting if now - w[0] >= SETTLE_S.get(w[1].clip, 0.0)]
        if any(c.kind == "greeting" for _t, c in self.waiting):  # hello comes first
            settled = [w for w in settled if w[1].clip != "helmetboard"]
        if not settled:
            return None
        item = max(settled, key=lambda w: (w[1].urgency, -w[0]))
        c = item[1]
        quiet = self.player.quiet_for(now)
        if c.urgency == DANGER:
            worse = 0 < DAMAGE.get(self.saying, 0) < DAMAGE.get(c.clip, 0)
            ready = (
                quiet > 0 or not self.player.in_danger(now) or (worse and quiet < -ALMOST_DONE_S)
            )
        else:
            ready = not listening and quiet > (GAP_S if c.urgency == ROUTINE else 0.3)
        if not ready:
            return None
        self.waiting.remove(item)
        self.player.callout(c.clip, danger=c.urgency == DANGER, helmet=c.helmet)
        if c.urgency == DANGER:
            self.saying = c.clip
        return c
