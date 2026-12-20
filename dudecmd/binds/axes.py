"""Stick axes by moving them (B4, the confirm-by-input rule).

The player is asked to move an axis the way that should make, say, the nose rise. The
axis that moves furthest is the one, and the way it went says whether it needs
inverting: the game reads an axis's positive end as up, right or forward (nose up, yaw
right, roll right, throttle forward), so an axis that went negative for that gets
invert="1". That covers both habits: pull back for nose up, or push forward for it.

SDL numbers a device's axes; the game names them. For HID sticks and vJoy the order is
the same (x, y, z, rotx, roty, rotz, slider1, slider2); that's assumed, and said.
"""

from __future__ import annotations

from dataclasses import dataclass, field

AXIS_NAMES = ("x", "y", "z", "rotx", "roty", "rotz", "slider1", "slider2")
MOVED = 0.5  # of the full -1..1 travel, away from where it rested
SETTLED = 0.2  # back within this of its rest: free to be heard again


def axis_token(index: int) -> str | None:
    return AXIS_NAMES[index] if 0 <= index < len(AXIS_NAMES) else None


@dataclass(frozen=True)
class AxisIntent:
    action: str  # action id
    name: str  # "Pitch"
    toward: str  # the positive end, to finish "Move it the way that should ..."
    relative: str = ""  # the action for a spring-centred axis, where the game has one
    buttons: tuple[str, ...] = ()  # the same on two buttons or a hat: (up, down)


# Which way a move went, in the player's words, for each sign. SDL reads a stick pushed
# forward (or a throttle lever pushed up) as negative.
WORDS = {
    "x": ("pushed left", "pushed right"),
    "y": ("pushed forward", "pulled back"),
    "z": ("pushed forward", "pulled back"),
    "rotz": ("twisted left", "twisted right"),
    "slider1": ("pushed forward", "pulled back"),
    "slider2": ("pushed forward", "pulled back"),
}


def move_words(token: str, invert: bool) -> str:
    """ "pulled back" for the move that gave this answer, or "" where it can't be said."""
    pair = WORDS.get(token)
    return pair[0 if invert else 1] if pair else ""


@dataclass(frozen=True)
class Moved:
    key: tuple  # (guid, occurrence, name, axis index)
    sign: int  # +1 or -1

    @property
    def token(self) -> str | None:
        return axis_token(self.key[3])

    @property
    def invert(self) -> bool:
        return self.sign < 0


@dataclass
class AxisWatch:
    """Feed it axis values; it says when one has clearly been moved. Each axis's first
    value is its rest. An axis just heard is held until it settles back, so returning a
    stick to the middle isn't heard as the next answer."""

    rest: dict[tuple, float] = field(default_factory=dict)
    held: set[tuple] = field(default_factory=set)

    def feed(self, key: tuple, value: float) -> Moved | None:
        rest = self.rest.setdefault(key, value)
        off = value - rest
        if key in self.held:
            if abs(off) <= SETTLED:
                self.held.discard(key)
            return None
        if abs(off) < MOVED or axis_token(key[3]) is None:
            return None
        self.held.add(key)
        return Moved(key, 1 if off > 0 else -1)
