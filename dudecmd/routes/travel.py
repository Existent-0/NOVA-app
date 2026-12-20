"""How long a hop takes (spec 4, "Time estimate per hop").

    hop time  = off the pad and onto the next one (by place kind: a city's hangars and
                traffic control take longest)
              + up out of the atmosphere and down into the next one, only when the hop
                leaves the planet or moon (two stops on one body hop across it instead)
              + each quantum jump: alignment, spool, and the jump itself
              + a tunnel for each gateway
    stop time = handling time + time per SCU moved

Ordering comes from the parts that depend on the order: a run that finishes everything
on one planet before moving on climbs out of its atmosphere once, not once per stop.

Quantum time uses the community-measured two-stage model (starcitizen.tools, "Quantum
travel mechanics", 4.10): constant acceleration (stage 1) up to the engage speed, then
acceleration ramping linearly up to stage 2's value at top speed, cruise, and the same in
reverse to slow down. A hop too short to reach top speed accelerates to halfway and
mirrors back. Drives and the fixed times are data in `drives.json`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

DRIVES = Path(__file__).with_name("drives.json")
GM = 1e6  # km in a Gm


@dataclass(frozen=True)
class Drive:
    name: str
    size: int
    top_speed: float  # km/s
    stage1: float  # km/s^2
    stage2: float  # km/s^2
    engage: float  # km/s: where stage 1 hands over to stage 2
    spool: float = 5.0  # s before it goes

    @property
    def t1(self) -> float:
        return self.engage / self.stage1 if self.stage1 else 0.0

    @property
    def t2(self) -> float:
        return 2 * (self.top_speed - self.engage) / (self.stage1 + self.stage2)

    @property
    def accel_time(self) -> float:
        """Seconds from rest to top speed."""
        return self.t1 + self.t2

    def covered(self, t: float) -> float:
        """km covered t seconds into accelerating from rest (t up to accel_time)."""
        t1 = self.t1
        if t <= t1:
            return 0.5 * self.stage1 * t * t
        tau = min(t, self.accel_time) - t1
        d1 = 0.5 * self.stage1 * t1 * t1
        jerk = (self.stage2 - self.stage1) / self.t2 if self.t2 else 0.0
        return d1 + self.engage * tau + 0.5 * self.stage1 * tau**2 + jerk * tau**3 / 6

    @property
    def accel_distance(self) -> float:
        return self.covered(self.accel_time)

    def quantum_s(self, gm: float) -> float:
        """Seconds in quantum for a hop of `gm` Gm, spool not included."""
        km = max(0.0, gm) * GM
        if km <= 0:
            return 0.0
        d = self.accel_distance
        if km >= 2 * d:
            return 2 * self.accel_time + (km - 2 * d) / self.top_speed
        lo, hi = 0.0, self.accel_time  # covered() only grows: halve the gap
        for _ in range(60):
            mid = (lo + hi) / 2
            if self.covered(mid) < km / 2:
                lo = mid
            else:
                hi = mid
        return 2 * hi


SURFACE = ("city", "outpost", "poi")  # places on a planet or moon, below its atmosphere


@dataclass(frozen=True)
class Times:
    dock: dict[str, float] = field(default_factory=dict)  # by place kind
    climb: dict[str, float] = field(default_factory=dict)  # by body: planet | moon
    surface: float = 120
    orbital: float = 60
    quantum: float = 30
    jump: float = 150
    stop: float = 90
    per_scu: float = 2

    def dock_s(self, kind: str) -> float:
        return float(self.dock.get(kind, self.dock.get("", 60)))

    def climb_s(self, spot) -> float:
        """Up out of (or down into) the body a surface place is on; 0 for a station."""
        if getattr(spot, "kind", "") not in SURFACE:
            return 0.0
        body = "moon" if getattr(spot, "moon", "") else "planet" if spot.orbit else ""
        return float(self.climb.get(body, self.climb.get("", 90)))


def same_body(a, b) -> bool:
    """Both on the surface of one planet or moon: hop across it, no climb out."""
    return (
        a.kind in SURFACE
        and b.kind in SURFACE
        and bool(a.orbit)
        and a.orbit == b.orbit
        and a.moon == b.moon
    )


@dataclass(frozen=True)
class Table:
    drives: dict[str, Drive]
    default: str
    times: Times
    version: str = ""

    def drive(self, name: str | None) -> Drive:
        return self.drives.get(name or "") or self.drives[self.default]


@lru_cache(maxsize=1)
def table(path: Path = DRIVES) -> Table:
    data = json.loads(path.read_text("utf-8"))
    drives = {
        name: Drive(
            name,
            int(d["size"]),
            float(d["top_speed"]),
            float(d["stage1"]),
            float(d["stage2"]),
            float(d.get("engage") or 0),
            float(d.get("spool") or 5.0),
        )
        for name, d in data["drives"].items()
    }
    t = data.get("times") or {}
    times = Times(
        dict(t.get("dock") or {}),
        dict(t.get("climb") or {}),
        float(t.get("surface", 120)),
        float(t.get("orbital", 60)),
        float(t.get("quantum", 30)),
        float(t.get("jump", 150)),
        float(t.get("stop", 90)),
        float(t.get("per_scu", 2)),
    )
    default = data.get("default") if data.get("default") in drives else sorted(drives)[0]
    return Table(drives, default, times, str(data.get("version") or ""))


def hop_s(hop, drive: Drive, times: Times, a, b) -> float:
    """Seconds for one hop (distance.Hop) from place `a` to place `b` (places.Spot, or
    anything with kind, orbit, and moon): off the pad, up out of the atmosphere if you're
    leaving that planet or moon, every quantum jump with its alignment and spool, any
    gateway tunnel, down again, and onto the pad."""
    if hop.same_place:
        return 0.0
    out = times.dock_s(a.kind) + times.dock_s(b.kind)
    if same_body(a, b):
        return out + times.surface
    out += times.climb_s(a) + times.climb_s(b)
    legs = [g for g in hop.legs if g > 0]
    if not legs:
        return out + times.orbital  # a station and its own planet, or two around it
    out += sum(drive.quantum_s(g) + drive.spool + times.quantum for g in legs)
    return out + hop.jumps * times.jump


def stop_s(times: Times, scu_moved: int) -> float:
    return times.stop + times.per_scu * max(0, scu_moved)


def about(seconds: float) -> str:
    """ "about 18 min", "about 1 h 25 min": never to the second."""
    minutes = max(1, round(seconds / 60))
    if minutes < 60:
        return f"about {minutes} min"
    h, m = divmod(minutes, 60)
    return f"about {h} h {m} min" if m else f"about {h} h"


def short(seconds: float) -> str:
    """ "18 min", "1 h 25 min", for a hop."""
    return about(seconds).removeprefix("about ")
