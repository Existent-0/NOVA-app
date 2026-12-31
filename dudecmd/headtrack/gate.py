"""Keeping false poses and wasted work out: a covered face, a still head, slow learning.

Cover     A cup or a hand over the lower face makes Face Mesh report a head turn that
          didn't happen. The picture itself says what's going on: the lower face
          changed and the eye region didn't. While that's so, the view holds. A real
          turn changes the eye region too, which ends the hold at once, so a hold can
          only last while the head is in fact still.
Idle      While the head is still the models rest. A cheap look at the picture itself
          wakes them within one frame.
Learner   Adjusts the profile a little as the player plays: steadiness follows the light,
          and a range the player keeps running past is widened.

A first design compared the two pose models and held when they stopped agreeing. On test
photos with a block raised over the mouth across ten pictures it caught two of nine, so it
was dropped for this one. Neither has been checked on live video of someone drinking.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from dudecmd.headtrack import shape


@dataclass
class Cover:
    lower: float = 12.0  # brightness steps (of 255) the lower face must change by
    upper: float = 6.0  # while the eye region changes by less than this
    drift_seconds: float = 5.0  # the reference follows slow changes in the light
    give_in: float = 20.0  # seconds covered before this is taken as how the face looks

    def __post_init__(self):
        self._ref: tuple[np.ndarray, np.ndarray] | None = None
        self._t = 0.0
        self._since: float | None = None
        self.covered = False
        self.changed = (0.0, 0.0)  # (eye region, lower face), for the page and the wizard
        self.retake = True  # the caller should cut the next bands at the face's new place

    def check(self, t: float, bands) -> bool:
        """bands: small grayscale pictures of the eye region and of the lower face, cut
        from the same place as last time. True while something covers the lower face."""
        upper, lower = (np.asarray(b, dtype=np.float32) for b in bands)
        dt, self._t = t - self._t, t
        if self._ref is None or self._ref[0].shape != upper.shape:
            self._ref, self.covered, self.retake = (upper, lower), False, False
            return False
        du = float(np.abs(upper - self._ref[0]).mean())
        dl = float(np.abs(lower - self._ref[1]).mean())
        self.changed = (du, dl)
        if du >= self.upper:
            # The eyes moved, so the head did. Whatever the lower face is doing, follow
            # the head, and take this as the new picture to compare with.
            self._ref, self.covered, self._since, self.retake = None, False, None, True
            return False
        if dl > self.lower:
            if self._since is None:
                self._since = t
            if t - self._since > self.give_in:
                # It has looked like this for a long time: a microphone moved, a mask
                # went on. Holding forever would be worse than being a little wrong.
                self._ref, self.covered, self._since, self.retake = None, False, None, True
                return False
            self.covered = True
            return True
        self.covered, self._since = False, None
        k = min(1.0, max(0.0, dt) / self.drift_seconds)
        self._ref = (
            self._ref[0] + (upper - self._ref[0]) * k,
            self._ref[1] + (lower - self._ref[1]) * k,
        )
        return False


def bands(gray, box) -> tuple[np.ndarray, np.ndarray] | None:
    """The eye region and the lower face of a grayscale picture, each averaged down to a
    few cells. box is the face's (left, top, right, bottom) in pixels. Both keep clear
    of the face's edge, where a small turn swaps cheek for background."""
    h, w = gray.shape[:2]
    x0, y0, x1, y1 = box
    width, height = x1 - x0, y1 - y0

    def cut(top: float, bottom: float, rows: int, cols: int = 12):
        a, b = int(max(0, y0 + top * height)), int(min(h, y0 + bottom * height))
        left, right = int(max(0, x0 + 0.15 * width)), int(min(w, x1 - 0.15 * width))
        cell_h, cell_w = (b - a) // rows, (right - left) // cols
        if cell_h < 1 or cell_w < 1:
            return None
        part = np.asarray(gray[a : a + rows * cell_h, left : left + cols * cell_w], np.float32)
        return part.reshape(rows, cell_h, cols, cell_w).mean(axis=(1, 3))

    upper, lower = cut(0.15, 0.5, 4), cut(0.58, 0.97, 5)
    return None if upper is None or lower is None else (upper, lower)


@dataclass
class Idle:
    after: float = 1.0  # seconds without movement before the models rest
    every: float = 0.1  # seconds between looks while resting: the most a slow start waits
    still: float = 0.3  # degrees, plus the noise, that count as not moving
    still_lean: float = 1.0  # centimeters nearer or farther that count as not moving
    wake: float = 1.5  # brightness steps (of 255) the picture must change by, plus noise

    def __post_init__(self):
        self._anchor: tuple[float, float, float] | None = None
        self._still_since: float | None = None
        self._ran = -math.inf
        self._ref = None
        self._floor = 0.0
        self.resting = False

    def pose(
        self,
        t: float,
        raw: tuple[float, float, float] | None,
        noise: float,
        distance: float = 0.0,
    ) -> None:
        """The newest reading from the models (None: no face). distance: centimeters from
        the camera, when leaning matters."""
        if raw is None:
            self._anchor = self._still_since = None
            return
        limit = self.still + 2.0 * noise
        if (
            self._anchor is None
            or math.hypot(raw[0] - self._anchor[0], raw[1] - self._anchor[1]) > limit
            or abs(distance - self._anchor[2]) > self.still_lean
        ):
            self._anchor, self._still_since = (raw[0], raw[1], distance), t

    def skip(self, t: float, thumb) -> bool:
        """thumb: a tiny grayscale copy of the picture. True: leave the models alone
        this frame and use the last reading."""
        thumb = np.asarray(thumb, dtype=np.int16)
        if self._still_since is None or t - self._still_since < self.after:
            self._ref, self._ran, self.resting = thumb, t, False
            return False
        change = float(np.abs(thumb - self._ref).mean()) if self._ref is not None else math.inf
        if change > self.wake + 3.0 * self._floor:
            # Something in the picture moved: back to every frame until it's still again.
            self._still_since, self._ref, self._ran, self.resting = t, thumb, t, False
            return False
        if t - self._ran >= self.every:
            self._floor += 0.1 * (change - self._floor)  # the camera's own flicker
            self._ref, self._ran = thumb, t
            return False
        self.resting = True
        return True


NOISE_LIMITS = (0.1, 0.8)


@dataclass
class Learner:
    profile: shape.Profile = field(default_factory=shape.Profile)
    window: float = 1.0  # seconds of readings per noise measurement
    hits_to_widen: int = 5
    past_edge: float = 3.0  # degrees past the full measured turn that count as a hit
    step: float = 1.0  # degrees a range changes by
    yaw_limits: tuple[float, float] = (13.5, 54.0)
    pitch_limits: tuple[float, float] = (9.0, 36.0)
    reach: float = 0.9
    tighten_after: float = 600.0  # seconds tracked before an unused range is narrowed

    def __post_init__(self):
        self.learned: dict = {}
        self._run: list[tuple[float, float]] = []
        self._run_t = 0.0
        self._told_noise = self.profile.noise
        self._hits = dict.fromkeys(("left", "right", "up", "down"), 0)
        self._out = dict.fromkeys(self._hits, False)
        self._peak = dict.fromkeys(self._hits, 0.0)
        self._tracked = 0.0
        self._last_t: float | None = None

    def _sides(self, raw):
        return {"right": raw[0], "left": -raw[0], "up": raw[1], "down": -raw[1]}

    def add(self, t: float, raw: tuple[float, float, float]) -> str:
        """One trusted reading from the models. Returns a line for the page when
        something changed enough to mention."""
        p, said = self.profile, ""
        if self._last_t is not None and 0 < t - self._last_t < 1.0:
            self._tracked += t - self._last_t
        self._last_t = t
        if not self._run:
            self._run_t = t
        self._run.append((raw[0], raw[1]))
        if t - self._run_t >= self.window:
            run, self._run = np.array(self._run), []
            spread = float(run.std(axis=0).max())
            if len(run) >= 8 and spread < 0.8:  # sitting still: this is the camera's noise
                target = min(NOISE_LIMITS[1], max(NOISE_LIMITS[0], spread))
                p.noise += 0.05 * (target - p.noise)
                if abs(p.noise - self._told_noise) >= 0.1:
                    dimmer = p.noise > self._told_noise
                    self._told_noise = p.noise
                    self.learned["noise"] = round(p.noise, 2)
                    said = (
                        "NOVA raised smoothing for a noisier picture."
                        if dimmer
                        else "NOVA lowered smoothing for a cleaner picture."
                    )
        for side, value in self._sides(raw).items():
            name = f"range_{side}"
            full = getattr(p, name) / self.reach
            self._peak[side] = max(self._peak[side], value)
            if value > full + self.past_edge:
                if not self._out[side]:
                    self._out[side] = True
                    self._hits[side] += 1
                    if self._hits[side] >= self.hits_to_widen:
                        self._hits[side] = 0
                        said = self._change(name, side, +self.step) or said
            elif value < 0.5 * full:
                self._out[side] = False
        return said

    def _change(self, name: str, side: str, by: float) -> str:
        lo, hi = self.yaw_limits if side in ("left", "right") else self.pitch_limits
        new = min(hi, max(lo, getattr(self.profile, name) + by))
        if new == getattr(self.profile, name):
            return ""
        setattr(self.profile, name, new)
        self.learned[name] = round(new, 1)
        way = "widened" if by > 0 else "narrowed"
        return f"NOVA {way} your {side} range a little."

    def finish(self) -> dict:
        """The session is over: narrow a range the player never came near the edge of."""
        if self._tracked >= self.tighten_after:
            for side, peak in self._peak.items():
                name = f"range_{side}"
                if 5.0 < peak < 0.75 * getattr(self.profile, name) / self.reach:
                    self._change(name, side, -self.step)
        return dict(self.learned)
