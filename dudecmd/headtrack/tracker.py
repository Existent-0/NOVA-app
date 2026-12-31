"""From what the models saw in each picture to the view: finding center, choosing
between the two models at far turns, recentering, and the shaping chain.

No camera and no models in here. Each picture arrives as "Face Mesh's rotation, or
None" and a function that asks the far-turn model, so recordings and made-up heads can
be run through exactly what runs in play.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from dudecmd.headtrack import shape
from dudecmd.headtrack.models import mean_rotation

FINDING_CENTER = 0  # then shape.TRACKING, HOLDING, BRIDGING
MESH, FAR, NONE = "mesh", "far", ""


def angle_between(a: np.ndarray, b: np.ndarray) -> float:
    """Degrees between two rotations."""
    c = (np.trace(a.T @ b) - 1.0) / 2.0
    return math.degrees(math.acos(max(-1.0, min(1.0, float(c)))))


@dataclass
class Centering:
    """Finds the player's resting pose from pictures that have settled.

    A camera's first pictures are no good for this: exposure is still moving and the
    readings wander by degrees. So center is the average of the newest `count` readings,
    taken once they agree with each other. If they never do, the steadiest run so far
    is used when `give_up` seconds have passed, with a typical noise figure."""

    count: int = 12
    min_seconds: float = 1.0  # from the first face, before any center is taken
    settled_below: float = 0.8  # degrees of wander across the run
    give_up: float = 8.0
    typical_noise: float = 0.45

    def __post_init__(self):
        self._recent: deque = deque(maxlen=self.count)
        self._first_t: float | None = None
        self._best: tuple[float, np.ndarray] | None = None

    def add(self, t: float, rotation: np.ndarray | None) -> tuple[np.ndarray, float] | None:
        """One picture. Returns (center, noise in degrees) once there is one."""
        if rotation is None:
            self._recent.clear()  # a run has no gaps in it
        else:
            if self._first_t is None:
                self._first_t = t
            self._recent.append(rotation)
        if self._first_t is None:
            return None
        if len(self._recent) == self.count:
            center = mean_rotation(list(self._recent))
            wander = [shape.look_angles(shape.relative(r, center))[:2] for r in self._recent]
            spread = float(np.std(wander, axis=0).max())
            if self._best is None or spread < self._best[0]:
                self._best = (spread, center)
            if spread < self.settled_below and t - self._first_t >= self.min_seconds:
                return center, max(0.1, spread)
        if t - self._first_t >= self.give_up and self._best is not None:
            return self._best[1], self.typical_noise
        return None


@dataclass
class FarTurns:
    """Chooses between the two models. Face Mesh is used whenever it sees the face.
    When it loses the face while the head was turned far, the far-turn model takes over
    from the place the face last was.

    The two models disagree by a few degrees, so while both can see a far-turned face
    the difference is measured, and the far-turn model's readings are corrected by it.
    That keeps the hand-over from showing as a step.

    The far-turn model can't say "that isn't a face", so it's only trusted where a lost
    face is expected: after a far turn, and for readings that carry on from the last
    one. A cup in front of a face that was looking ahead gets no reading, and holds.

    Nor does a face lost looking down, past the keyboard. What the camera sees then is
    the top of a head, and the far-turn model reads a face into a beanie or hair: the
    view swung sideways or back up. It holds instead, as for any other lost face."""

    use_from_yaw: float = 30.0  # degrees from facing the camera, at the last good reading
    use_from_pitch: float = 20.0  # looking up only
    learn_from_yaw: float = 22.0
    learn_from_pitch: float = 15.0
    learn_every: int = 3  # pictures: measuring the difference costs a model run
    recent: float = 0.4  # seconds a mesh reading stays "the last good reading"
    max_step: float = 30.0  # degrees a far reading may differ from the last pose
    back_within: float = 15.0  # facing the camera again and still no mesh: not a face

    def __post_init__(self):
        self._offset = np.eye(3)
        self._last: np.ndarray | None = None  # the last pose accepted, either model
        self._last_t = -math.inf
        self._using = False
        self._n = 0

    def _far(self, rotation: np.ndarray) -> bool:
        yaw, pitch, _ = shape.look_angles(rotation)
        return abs(yaw) >= self.use_from_yaw or pitch >= self.use_from_pitch

    def update(
        self, t: float, mesh: np.ndarray | None, read_far: Callable[[], np.ndarray | None] | None
    ) -> tuple[np.ndarray | None, str]:
        self._n += 1
        if mesh is not None:
            yaw, pitch, _ = shape.look_angles(mesh)
            turned = abs(yaw) >= self.learn_from_yaw or abs(pitch) >= self.learn_from_pitch
            if read_far is not None and turned and self._n % self.learn_every == 0:
                far = read_far()
                if far is not None and angle_between(self._offset @ far, mesh) < 40.0:
                    # mesh = offset @ far. Follow it quickly: it changes with the pose.
                    self._offset = mean_rotation([self._offset] * 2 + [mesh @ far.T])
            self._last, self._last_t, self._using = mesh, t, False
            return mesh, MESH

        if read_far is None or self._last is None:
            return None, NONE
        carrying_on = self._using and t - self._last_t <= self.recent
        just_lost = t - self._last_t <= self.recent and self._far(self._last)
        if not (carrying_on or just_lost):
            self._using = False
            return None, NONE
        far = read_far()
        if far is None:
            return None, NONE
        rotation = self._offset @ far
        yaw, pitch, _ = shape.look_angles(rotation)
        facing = abs(yaw) < self.back_within and abs(pitch) < self.back_within
        if facing or angle_between(rotation, self._last) > self.max_step:
            self._using = False
            return None, NONE
        self._last, self._last_t, self._using = rotation, t, True
        return rotation, FAR


@dataclass
class Result:
    state: int  # FINDING_CENTER, or one of shape's states
    yaw: float = 0.0
    pitch: float = 0.0
    roll: float = 0.0
    raw: tuple[float, float, float] = (0.0, 0.0, 0.0)
    source: str = NONE  # which model read this picture
    said: str = ""  # something worth telling the player, once
    covered: bool = False  # held because something is over part of the face
    lean: float = 0.0  # centimeters closer than at center, after the slider


@dataclass
class Tracker:
    profile: shape.Profile = field(default_factory=shape.Profile)
    far_turns: FarTurns | None = field(default_factory=FarTurns)
    centering: Centering = field(default_factory=Centering)

    def __post_init__(self):
        self.shaper: shape.Shaper | None = None
        self.lean = shape.Lean(self.profile)
        self._recenter = False

    @property
    def frame_seconds(self) -> float:
        return self.shaper.frame_seconds if self.shaper else 1 / 30

    def recenter(self) -> None:
        """The next picture with a face in it becomes the center."""
        self._recenter = True

    def find_center(self) -> None:
        """Start over: measure the resting pose and the noise from settled pictures."""
        self.shaper = None
        self.centering = type(self.centering)(min_seconds=0.4)

    def frame(
        self,
        t: float,
        mesh: np.ndarray | None,
        read_far: Callable[[], np.ndarray | None] | None = None,
        covered: bool = False,
        distance: float | None = None,
    ) -> Result:
        """One camera picture. covered: something is over part of the face, so the
        reading isn't to be believed (gate.Cover). distance: how far the face is from the
        camera, in centimeters."""
        if self.shaper is None:
            found = self.centering.add(t, mesh)
            if found is None:
                return Result(FINDING_CENTER, source=MESH if mesh is not None else NONE)
            center, noise = found
            self.profile.noise = noise
            self.shaper = shape.Shaper(self.profile, center)
            self.lean.recenter(distance)
            self._recenter = False
            yaw, pitch, tilt = shape.look_angles(center)
            return Result(
                shape.TRACKING,
                source=MESH,
                said=f"Center set. The camera sees your resting head turned {yaw:+.0f}, "
                f"up/down {pitch:+.0f}, tilted {tilt:+.0f} degrees. Noise {noise:.2f}.",
            )

        trust = 0.0 if covered else 1.0
        rotation, source = mesh, MESH if mesh is not None else NONE
        if self.far_turns is not None and not covered:
            rotation, source = self.far_turns.update(t, mesh, read_far)
        said = ""
        if self._recenter and rotation is not None and not covered:
            self.shaper.recenter(rotation)
            self.lean.recenter(distance)
            self._recenter, said = False, "Recentered."
        out = self.shaper.update(rotation, t, trust)
        near = distance if out.state == shape.TRACKING and source == MESH else None
        lean = self.lean.update(near, out.raw, t)
        return Result(out.state, out.yaw, out.pitch, out.roll, out.raw, source, said, covered, lean)
