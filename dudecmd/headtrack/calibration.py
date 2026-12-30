"""What the setup wizard measures, turned into a profile.

The wizard records the raw head angles while the player looks as far each way as is
comfortable. Each direction gets its own range, because a camera or a monitor off to one
side gives uneven ones.
"""

from __future__ import annotations

from dataclasses import dataclass

from dudecmd.headtrack import shape

# A range outside these isn't a head turn someone can hold while reading a screen: it's
# a stretch, a glance at the keyboard, or a bad reading.
YAW_LIMITS = (15.0, 60.0)
PITCH_LIMITS = (10.0, 40.0)
# The view reaches its edge a little before the head reaches its own, so the far end of
# the range is comfortable to hold.
REACH = 0.9


@dataclass
class Ranges:
    left: float = 0.0
    right: float = 0.0
    up: float = 0.0
    down: float = 0.0

    def add(self, yaw: float, pitch: float) -> None:
        """One raw reading while the player looks around."""
        self.right, self.left = max(self.right, yaw), max(self.left, -yaw)
        self.up, self.down = max(self.up, pitch), max(self.down, -pitch)

    def measured(self) -> dict[str, bool]:
        """Which directions have been turned far enough to count."""
        return {
            "left": self.left >= YAW_LIMITS[0],
            "right": self.right >= YAW_LIMITS[0],
            "up": self.up >= PITCH_LIMITS[0],
            "down": self.down >= PITCH_LIMITS[0],
        }

    def complete(self) -> bool:
        return all(self.measured().values())


def _fit(value: float, limits: tuple[float, float], default: float) -> float:
    if value < limits[0]:
        return default  # never turned that way: keep the usual range
    return round(min(limits[1], value) * REACH, 1)


def profile_from(ranges: Ranges, noise: float | None = None) -> dict:
    """The profile fields a measurement sets. Only these are saved; everything else stays
    at its default until the player moves a slider."""
    d = shape.Profile()
    out = {
        "range_left": _fit(ranges.left, YAW_LIMITS, d.range_left),
        "range_right": _fit(ranges.right, YAW_LIMITS, d.range_right),
        "range_up": _fit(ranges.up, PITCH_LIMITS, d.range_up),
        "range_down": _fit(ranges.down, PITCH_LIMITS, d.range_down),
    }
    if noise is not None:
        out["noise"] = round(min(0.8, max(0.1, noise)), 2)
    return out


COVER_LIMITS = (6.0, 40.0)


def cover_from(talking: float, covered: float) -> float | None:
    """How much the lower face must change to count as covered, from two things the
    player did in the wizard: said a command out loud, and took a sip. Both numbers are
    the most the lower face changed while they did it. None when the two can't be told
    apart, so the usual setting stays."""
    if covered < 1.5 * max(talking, 1.0) or covered < COVER_LIMITS[0]:
        return None
    middle = (max(talking, 1.0) * covered) ** 0.5  # between them, nearer the smaller
    return round(min(COVER_LIMITS[1], max(COVER_LIMITS[0], middle)), 1)


def peak(samples: list[tuple[float, float]], share: float, eyes_moved: float = 6.0) -> float:
    """How much the lower face changed in one part of the Habits page. samples are
    (eye region, lower face). When the eyes changed too, the whole head moved, and that
    says nothing about talking or a cup, so those are left out. share is how much of the
    rest to look under: 0.95 leaves out a stray flicker."""
    still = sorted(lower for eyes, lower in samples if eyes < eyes_moved)
    return still[min(len(still) - 1, int(share * len(still)))] if still else 0.0


def advice(status: dict) -> str:
    """What would most improve the camera picture, in the player's words, or ""."""
    fps, light = status.get("fps", 0.0), status.get("light")
    if light is not None and light < 45:
        return (
            "The picture is very dark. Light on your face helps more than anything else: "
            "a lamp behind the monitor works well."
        )
    if fps and fps < 20:
        return (
            f"The camera is running at {fps:.0f} fps. Many webcams slow down in "
            "a dim room. More light on your face brings it back up."
        )
    if light is not None and light > 200:
        return "The picture is very bright. If a window is behind you, turn so it's in front."
    return ""


def changed_from_defaults(profile: dict) -> dict:
    """Only the fields that differ from the fitted defaults, which is what's saved."""
    d = shape.Profile()
    return {
        k: v for k, v in profile.items() if hasattr(d, k) and getattr(d, k) != v and v is not None
    }
