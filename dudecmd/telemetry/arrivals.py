"""When the player gets somewhere with a name, for the Location overlay.

Fed the newest telemetry frame a few times a second, Arrivals says a place once: on entering
it, on loading in, and on waking up after dying. Leaving a city for the planet it's on isn't
arriving, and between places (only the system and its star are reported) there's nothing to
say. It only reads: what it returns is shown, never pressed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from dudecmd.telemetry.situation import game_state, quantum_traveling, system_name

SETTLE_S = 0.8  # a place counts once it's been reported this long: borders flicker
REPEAT_S = 60.0  # flying along a station's edge doesn't say it again and again
UEE_YEARS = 930  # the game's calendar runs this far ahead, same month and day


@dataclass(frozen=True)
class Place:
    name: str  # "Everus Harbor"
    within: str  # "Hurston", or the system when it isn't at a planet


def _path(location) -> tuple[str, list[tuple[str, str]]]:
    """(system, [(id, name), ...]) from the outside in. The star every place hangs off is
    left out, and so is anything the game gives no name the player would know."""
    nodes = list(location.hierarchy)
    if not nodes:
        return "", []
    system = system_name(nodes[0])
    inner = nodes[1:]
    if inner and (inner[0].id.endswith("Star") or inner[0].display_name.strip() == system):
        inner = inner[1:]
    named = [(n.id or n.display_name, n.display_name.strip()) for n in inner]
    return system, [(i, name) for i, name in named if name and not name.startswith("@")]


class Arrivals:
    def __init__(self) -> None:
        self.woke = True  # loaded in, or came back from dying: say it even if it's the same
        self.at: tuple[str, ...] = ()  # the place last settled on, outermost first
        self._next: tuple[str, ...] | None = None  # reported now, not settled yet
        self._since = 0.0
        self._said: dict[str, float] = {}

    def _wake(self) -> None:
        self.woke, self.at, self._next = True, (), None

    def update(self, frame, now: float, ready: bool = True) -> Place | None:
        """The place to show now, or None. ready=False: the player can't see it (another
        window or the pause menu is up), so an arrival waits until they can."""
        if frame is None:  # the game stalled or Game Link dropped: pick up where it was
            return None
        if game_state(frame) != "in_game" or not frame.HasField("actor"):
            self._wake()
            return None
        actor = frame.actor
        if actor.vitals.HasField("health"):
            health = actor.vitals.health
            if health.max > 0 and health.current <= 0:
                self._wake()
                return None
        if quantum_traveling(frame):  # passing places by
            self._next = None
            return None
        if not actor.state.HasField("location") or not actor.state.location.hierarchy:
            return None  # not known right now
        system, path = _path(actor.state.location)
        ids = tuple(i for i, _name in path)
        if ids != self._next:
            self._next, self._since = ids, now
        if now - self._since < SETTLE_S:
            return None
        if not ids:  # deep space
            self.woke, self.at = False, ()
            return None
        here = ids[-1]
        if not self.woke and here in self.at:  # still there, or left something inside it
            self.at = ids
            return None
        if not ready:
            return None
        again = now - self._said.get(here, float("-inf")) < REPEAT_S
        show = self.woke or not again
        self.woke, self.at = False, ids
        if not show:
            return None
        self._said[here] = now
        return Place(path[-1][1], path[-2][1] if len(path) > 1 else system)


def stardate(when: datetime) -> str:
    """'Stardate 2956.12.28 · 17:30', from this PC's clock."""
    return f"Stardate {when.year + UEE_YEARS}.{when:%m.%d} · {when:%H:%M}"
