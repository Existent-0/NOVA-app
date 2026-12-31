"""Turns a raw head rotation into the view the game is given.

The stages, in order (docs/HEAD_TRACKING.md, "Shaping the Pose"):

    neutral frame -> gate -> filter or bridge -> drift -> still zone -> curves
    -> sensitivity

Everything here is plain numpy and takes its time from the caller, so a recording can be
replayed through it exactly.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, fields

import numpy as np

TRACKING, HOLDING, BRIDGING = 1, 2, 3


# -- rotations --


def relative(rotation: np.ndarray, neutral: np.ndarray) -> np.ndarray:
    """The head's rotation measured from its neutral pose. Composing the rotations,
    not subtracting angles, is what keeps an off-center camera from tilting the view."""
    return neutral.T @ rotation


def look_angles(rotation: np.ndarray) -> tuple[float, float, float]:
    """(yaw, pitch, roll) in degrees for a rotation in a frame with x right, y up and
    z out of the face. Yaw and pitch are where the nose points, so they stay level
    whatever the roll is: yaw + is to the right, pitch + is up, roll + tips the right
    ear down."""
    fwd = rotation[:, 2]
    yaw = math.degrees(math.atan2(fwd[0], fwd[2]))
    pitch = math.degrees(math.asin(max(-1.0, min(1.0, float(fwd[1])))))
    # Roll: how far the face's own "right" has tipped out of the horizontal.
    right = rotation[:, 0]
    level = np.cross([0.0, 1.0, 0.0], fwd)
    n = np.linalg.norm(level)
    if n < 1e-6:
        return yaw, pitch, 0.0
    level /= n
    up = np.cross(fwd, level)
    roll = math.degrees(math.atan2(-float(right @ up), float(right @ level)))
    return yaw, pitch, roll


def rotation_from_angles(yaw: float, pitch: float, roll: float = 0.0) -> np.ndarray:
    """The inverse of look_angles, for recorded traces, tests and synthetic heads."""
    y, p, r = (math.radians(a) for a in (yaw, pitch, roll))
    ry = np.array([[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]])
    rx = np.array([[1, 0, 0], [0, math.cos(p), math.sin(p)], [0, -math.sin(p), math.cos(p)]])
    rz = np.array([[math.cos(r), math.sin(r), 0], [-math.sin(r), math.cos(r), 0], [0, 0, 1]])
    return ry @ rx @ rz


# -- the filter --


class OneEuro:
    """Heavy smoothing while the value is slow, almost none while it's fast.
    (Casiez, Roussel and Vogel, 2012.) Also keeps the smoothed rate of change, which
    carries the view across a frame with no face in it."""

    def __init__(self, min_cutoff: float, beta: float, rate_cutoff: float = 1.5):
        self.min_cutoff, self.beta, self.rate_cutoff = min_cutoff, beta, rate_cutoff
        self.value: float | None = None
        self.rate = 0.0

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        tau = 1.0 / (2 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def reset(self, value: float | None = None) -> None:
        self.value, self.rate = value, 0.0

    def coast(self, dt: float, fade: float) -> float:
        """No reading this frame: carry on at the rate it had, fading out over `fade`
        seconds, so a dropped frame mid-turn doesn't stop the view dead."""
        if self.value is None or dt <= 0:
            return self.value or 0.0
        self.rate *= math.exp(-dt / fade) if fade > 0 else 0.0
        self.value += self.rate * dt
        return self.value

    def update(self, x: float, dt: float) -> float:
        if self.value is None or dt <= 0:
            self.value = x
            return x
        raw_rate = (x - self.value) / dt
        self.rate += self._alpha(self.rate_cutoff, dt) * (raw_rate - self.rate)
        cutoff = self.min_cutoff + self.beta * abs(self.rate)
        self.value += self._alpha(cutoff, dt) * (x - self.value)
        return self.value


# -- small pieces --


def still_zone(x: float, size: float) -> float:
    """A deadzone with no edge: flat at center, then follows x, offset by `size`."""
    if size <= 0:
        return x
    return math.copysign(math.hypot(x, size) - size, x)


def curve(x: float, real_range: float, view_range: float, bend: float) -> float:
    """Maps a comfortable head turn (real_range) to the view it should give
    (view_range). bend > 1 is gentler near center. Past the range it slows to a stop
    a little beyond view_range instead of hitting a wall."""
    if real_range <= 0:
        return 0.0
    u = abs(x) / real_range
    if u <= 1.0:
        out = view_range * u**bend
    else:
        # carry on at the slope it had, easing out over the next 15% of view
        over = 0.15 * view_range
        slope = bend * view_range
        out = view_range + over * math.tanh((u - 1.0) * slope / over)
    return math.copysign(out, x)


@dataclass
class Profile:
    """One player's fit. The wizard will measure the first block; the rest are the
    sliders and their Advanced relatives. The defaults are the ones that felt right in
    the game (tools/headtrack_spike/results/REPORT.md)."""

    # measured
    noise: float = 0.45  # degrees the raw pose wanders while the head is still
    range_left: float = 45.0  # comfortable turn each way, degrees of real head
    range_right: float = 45.0
    range_up: float = 25.0
    range_down: float = 25.0
    # chosen
    view_yaw: float = 120.0  # how far the view turns at the edge of the range
    view_pitch: float = 80.0
    bend: float = 1.5
    left_right: float = 0.8  # sensitivity, applied to the view after the curves
    up: float = 0.8
    down: float = 0.7
    roll: float = 0.0  # 0 keeps the horizon level; 1 tips the view as far as the head
    roll_zone: float = 2.0  # degrees of head tilt that don't tip the view
    lean: float = 0.0  # 0 ignores leaning; 1 moves the view as far as the head
    lean_zone: float = 1.5  # centimeters of leaning that don't move the view
    steadiness: float = 1.0  # 1 is the fitted amount; higher is steadier and slower
    zone: float | None = None  # still zone in degrees; None sizes it from the noise
    drift_seconds: float = 20.0  # how slowly center follows a player who settles
    max_speed: float = 800.0  # degrees a second; faster than this isn't a head
    ease_seconds: float = 0.15  # blending back in after a hold
    bridge_seconds: float = 0.25  # a face lost for less than this is bridged, not held
    bridge_fade: float = 0.08  # how quickly the bridged motion dies away
    rest_seconds: float = 3.0  # with no face for this long, the view eases to center
    cover_lower: float = 12.0  # how much the lower face must change to count as covered
    cover_upper: float = 6.0  # and how little the eye region (gate.Cover)

    @classmethod
    def saved(cls, values: dict | None) -> Profile:
        """From the settings file. One written by a newer NOVA can hold fields this one
        doesn't have; they're left out."""
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in (values or {}).items() if k in known})

    def filter_settings(self) -> tuple[float, float]:
        """(min_cutoff, beta): steadier for a noisier picture."""
        base = 1.2 / max(self.noise, 0.03) * 0.12
        min_cutoff = min(3.0, max(0.25, base)) / self.steadiness
        return min_cutoff, 0.04 / self.steadiness

    def zone_size(self) -> float:
        return self.zone if self.zone is not None else max(0.4, 3.0 * self.noise)


LEAN_IN, LEAN_BACK = 25.0, 12.0  # centimeters: the furthest the view moves each way
LEAN_FACING = (25.0, 18.0)  # degrees of yaw and pitch within which distance is believed


class Lean:
    """How far the player leans in, in centimeters from where they sat at center, for
    the zoom. Positive is closer to the screen.

    A turned head reads as nearer or farther than it is, so past a small turn the last
    good amount is kept: looking at a side panel never zooms by itself."""

    def __init__(self, profile: Profile):
        self.profile = profile
        self._filter = OneEuro(0.8, 0.05)
        self._center: float | None = None
        self._bias = 0.0
        self._t: float | None = None
        self._seen_t: float | None = None
        self.value = 0.0

    def recenter(self, distance: float | None) -> None:
        """Sitting here is not leaning, from now on. None: the next good reading is."""
        self._center, self._bias = distance, 0.0
        self._filter.reset(0.0 if distance is not None else None)

    def update(self, distance: float | None, raw: tuple[float, float, float], t: float) -> float:
        """One picture. distance is None with no face, or one that can't be believed."""
        p = self.profile
        dt = 0.0 if self._t is None else t - self._t
        self._t = t
        if p.lean <= 0:
            self.recenter(None)  # switched on later, it starts from where they sit then
            self.value = 0.0
            return 0.0
        if distance is None:
            if self._seen_t is not None and t - self._seen_t > p.rest_seconds and dt > 0:
                self.value *= 1.0 - min(1.0, dt / 0.5)  # nobody there: ease back
            return self.value
        self._seen_t = t
        if abs(raw[0]) > LEAN_FACING[0] or abs(raw[1]) > LEAN_FACING[1]:
            return self.value
        if self._center is None:
            self.recenter(distance)
        near = self._filter.update(self._center - distance, dt)
        if abs(near - self._bias) < 2 * p.lean_zone and dt > 0 and p.drift_seconds > 0:
            self._bias += (near - self._bias) * min(1.0, dt / p.drift_seconds)
        goal = still_zone(near - self._bias, p.lean_zone) * p.lean
        most = LEAN_IN if goal > 0 else LEAN_BACK
        goal = most * math.tanh(goal / most)  # slows to a stop, with no wall to hit
        # Eased, so coming back from a turn or a covered face doesn't jump.
        self.value += (goal - self.value) * (1.0 - math.exp(-dt / 0.1) if dt > 0 else 0.0)
        return self.value


@dataclass
class Shaped:
    yaw: float
    pitch: float
    roll: float
    state: int
    raw: tuple[float, float, float] = (0.0, 0.0, 0.0)


@dataclass
class Shaper:
    profile: Profile = field(default_factory=Profile)
    neutral: np.ndarray = field(default_factory=lambda: np.eye(3))

    def __post_init__(self):
        cut, beta = self.profile.filter_settings()
        self._fy, self._fp, self._fr = OneEuro(cut, beta), OneEuro(cut, beta), OneEuro(cut, beta)
        self._t: float | None = None
        self._last_raw: tuple[float, float] | None = None
        self._good_t: float | None = None
        self._bias = [0.0, 0.0]
        self._held = False
        self._ease_from: tuple[float, float, float] | None = None
        self._ease_t = 0.0
        self._out = (0.0, 0.0, 0.0)
        # Seconds between camera frames, measured. The output smooths over at least
        # this long, so a slow camera doesn't show as steps in the view.
        self.frame_seconds = 1 / 30

    def retune(self) -> None:
        """The profile changed: take its filter settings. Ranges, sensitivity and the
        still zone are read from the profile on every frame anyway."""
        cut, beta = self.profile.filter_settings()
        for f in (self._fy, self._fp, self._fr):
            f.min_cutoff, f.beta = cut, beta

    def recenter(self, rotation: np.ndarray) -> None:
        """This pose is 'looking at the middle of the screen' from now on."""
        self.neutral = rotation.copy()
        self._bias = [0.0, 0.0]
        for f in (self._fy, self._fp, self._fr):
            f.reset(0.0)
        self._last_raw = None

    def update(self, rotation: np.ndarray | None, t: float, trust: float = 1.0) -> Shaped:
        """One camera frame. rotation is None when no face was found. trust is 0 to 1."""
        dt = 0.0 if self._t is None else t - self._t
        self._t = t
        p = self.profile
        if 0 < dt < 0.5:
            self.frame_seconds += 0.1 * (dt - self.frame_seconds)

        raw = (0.0, 0.0, 0.0)
        ok = rotation is not None and trust >= 0.5
        if ok:
            raw = look_angles(relative(rotation, self.neutral))
            since = t - self._good_t if self._good_t is not None else 0.0
            if self._last_raw is not None and since > 0 and not self._held:
                jump = math.hypot(raw[0] - self._last_raw[0], raw[1] - self._last_raw[1])
                if jump / since > p.max_speed:
                    ok = False  # a head can't move that fast: it's a misread

        if not ok:
            lost = t - self._good_t if self._good_t is not None else math.inf
            covered = rotation is not None and trust < 0.5
            if not self._held and lost <= p.bridge_seconds and not covered:
                # A frame or two missing, usually at the far end of a turn. Carry the
                # motion on and let it fade, so the view glides instead of stopping
                # and then lurching to catch up.
                yaw = self._fy.coast(dt, p.bridge_fade)
                pitch = self._fp.coast(dt, p.bridge_fade)
                roll = self._fr.coast(dt, p.bridge_fade)
                return Shaped(*self._finish(yaw, pitch, roll, dt, drift=False), BRIDGING, raw)
            # Gone for longer, or something is over the face: hold the view where it is.
            self._held = True
            if rotation is None and lost > p.rest_seconds and dt > 0:
                # Nobody in the chair. Ease back to center instead of staring off to
                # one side until they come back.
                k = min(1.0, dt / 0.5)
                self._out = tuple(v * (1.0 - k) for v in self._out)
            return Shaped(*self._out, HOLDING, raw)

        self._last_raw = (raw[0], raw[1])
        self._good_t = t
        if self._held:
            # Back after a hold: start the filters at the new pose and blend from the
            # held view. After a bridge the filters just carry on from where they are.
            self._held = False
            for f, v in zip((self._fy, self._fp, self._fr), raw, strict=True):
                f.reset(v)
            self._ease_from, self._ease_t = self._out, 0.0
            dt = 0.0  # the blend starts on this frame, at the held view

        yaw = self._fy.update(raw[0], dt)
        pitch = self._fp.update(raw[1], dt)
        roll = self._fr.update(raw[2], dt)
        return Shaped(*self._finish(yaw, pitch, roll, dt), TRACKING, raw)

    def _finish(
        self, yaw: float, pitch: float, roll: float, dt: float, drift: bool = True
    ) -> tuple[float, float, float]:
        """Filtered head angles to the view: drift, still zone, curves, sensitivity,
        easing."""
        p = self.profile
        # Drift: center follows the head only while it rests near center, and slowly.
        zone = p.zone_size()
        for i, v in enumerate((yaw, pitch)):
            resting = abs(v - self._bias[i]) < 2.5 * zone
            if drift and resting and dt > 0 and p.drift_seconds > 0:
                self._bias[i] += (v - self._bias[i]) * min(1.0, dt / p.drift_seconds)
        yaw -= self._bias[0]
        pitch -= self._bias[1]

        yaw, pitch = still_zone(yaw, zone), still_zone(pitch, zone)
        out = (
            curve(yaw, p.range_right if yaw >= 0 else p.range_left, p.view_yaw, p.bend)
            * p.left_right,
            curve(pitch, p.range_up if pitch >= 0 else p.range_down, p.view_pitch, p.bend)
            * (p.up if pitch >= 0 else p.down),
            still_zone(roll, p.roll_zone) * p.roll,
        )

        if self._ease_from is not None:
            self._ease_t += dt
            k = min(1.0, self._ease_t / p.ease_seconds) if p.ease_seconds > 0 else 1.0
            k = k * k * (3 - 2 * k)
            out = tuple(a + (b - a) * k for a, b in zip(self._ease_from, out, strict=True))
            if k >= 1.0:
                self._ease_from = None

        self._out = out
        return out
