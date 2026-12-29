"""When the reply voice speaks up about the game on its own: arrivals, damage, low fuel, air.

Fed the newest telemetry frame a few times a second, Callouts returns the moments worth a
line, once each. feedback.speaker decides when they're said. It only reads: what it returns
is spoken, never pressed.

The game's numbers need some care, and the recordings show where:
- Shields drain to zero every time the ship goes to NAV, and fill up again after.
- Fuel reads zero until a cold ship has power.
- A landing can bounce.
- CrimeStat is the one for the space you're in, so crossing a border changes it.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import datetime

from dudecmd.telemetry.situation import _enum, game_state

ROUTINE, WARNING, DANGER = 0, 1, 2

# The switches in Settings › Sound › Callouts: (key, name, hint).
KINDS = (
    ("quantum", "Quantum travel", "Time left, and arrival. Fewer on short trips."),
    ("landed", "Landing", ""),
    ("shields", "Shields", "When they're hit, and when they're down."),
    ("hull", "Hull damage", "The first hit, then 75%, 50%, and 25%."),
    ("missile", "Incoming missile", ""),
    ("fuel", "Low fuel", "Hydrogen and quantum, at 25% and 10%."),
    ("vitals", "Low food and water", "At 25% and 10%."),
    ("oxygen", "Oxygen dropping", "Repeats until your oxygen holds steady."),
    ("crime", "CrimeStat", "When it goes up, and when it's cleared."),
    ("greeting", "Greetings", "When you board a ship, and after you die."),
)

# Every moment: clip name in the voice -> (its switch, how urgent it is). In the order the
# recording script lists them.
MOMENTS: dict[str, tuple[str, int]] = {
    "morning": ("greeting", ROUTINE),
    "afternoon": ("greeting", ROUTINE),
    "evening": ("greeting", ROUTINE),
    "night": ("greeting", ROUTINE),
    "welcomeback": ("greeting", ROUTINE),
    "respawn": ("greeting", ROUTINE),
    "qtundertwo": ("quantum", WARNING),
    "qtunderthree": ("quantum", WARNING),
    "qtunderfour": ("quantum", WARNING),
    "qtundersix": ("quantum", WARNING),
    "qtfive": ("quantum", WARNING),
    "qtthree": ("quantum", WARNING),
    "qtone": ("quantum", WARNING),
    "arrived": ("quantum", WARNING),
    "landed": ("landed", ROUTINE),
    "landedport": ("landed", ROUTINE),
    "landedwild": ("landed", ROUTINE),
    "backport": ("greeting", ROUTINE),
    "backwild": ("greeting", ROUTINE),
    "shieldhit": ("shields", WARNING),
    "shielddown": ("shields", DANGER),
    "hullhit": ("hull", WARNING),
    "hullthreequarters": ("hull", WARNING),
    "hullhalf": ("hull", DANGER),
    "hullquarter": ("hull", DANGER),
    "missile": ("missile", DANGER),
    "fuellow": ("fuel", WARNING),
    "fuelcritical": ("fuel", WARNING),
    "qfuellow": ("fuel", WARNING),
    "qfuelcritical": ("fuel", WARNING),
    "foodlow": ("vitals", WARNING),
    "foodcritical": ("vitals", WARNING),
    "waterlow": ("vitals", WARNING),
    "watercritical": ("vitals", WARNING),
    "oxygen": ("oxygen", DANGER),
    "oxygenfalling": ("oxygen", DANGER),
    "oxygencritical": ("oxygen", DANGER),
    "oxygenstable": ("oxygen", WARNING),
    "crimeone": ("crime", WARNING),
    "crimetwo": ("crime", WARNING),
    "crimethree": ("crime", WARNING),
    "crimefour": ("crime", WARNING),
    "crimefive": ("crime", WARNING),
    "crimeclear": ("crime", ROUTINE),
}

# Lines for one kind of place are mixed with the ordinary ones, which are true anywhere.
ALSO = {
    "landedport": "landed",
    "landedwild": "landed",
    "backport": "welcomeback",
    "backwild": "welcomeback",
}

GUIDE_VOICE = "C-H4L"  # the one voice that makes callouts

LOW, CRITICAL = 0.25, 0.10
REARM = 0.10  # a low warning can come again once the level is this far back above it
SETTLE_S = 1.0  # a level or a landing counts once it's held this long
LANDED_S = 3.0  # a landing can bounce
FLOWN_S = 10.0  # in the air this long before a touchdown is a landing
# Quantum travel. Nothing is said within a minute of leaving or of the last line, so a 3:30
# trip skips "three minutes". It gets a line as it leaves instead: "less than four minutes".
QT_MARKS = ((60.0, "qtone"), (180.0, "qtthree"), (300.0, "qtfive"))
QT_APART_S = 59.0  # a minute, less the time between two reports
# As you leave: (from, up to, line). In the gaps the first mark is soon enough, and under
# 1:15 there's only the arrival.
QT_LEAVING = (
    (75.0, 120.0, "qtundertwo"),
    (120.0, 180.0, "qtunderthree"),
    (180.0, 240.0, "qtunderfour"),
    (300.0, 360.0, "qtundersix"),
)
AT_STOP_S = 3.0  # travel that ends with more than this to go was cut short
SHIELD_HIT = 0.03  # a drop this big within a second is a hit
SHIELD_BACK = 0.5  # back up this far: they can go down again
HULL_HIT = 0.005
QUIET_S = 30.0  # no damage this long: the next hit is a new fight
OXYGEN_DROP = 0.01
OXYGEN_AGAIN_S = 4.0  # between repeats while it falls
OXYGEN_HOLD_S = 1.5  # no fall this long: it has steadied
OXYGEN_CRITICAL = 0.25
MISSILE_AGAIN_S = 6.0
CRIME_SETTLE_S = 2.0  # crossing a border, the level can lag behind the name
AWAY_S = 15 * 60.0  # out of a ship this long before another greeting
DAY_AWAY_S = 4 * 3600.0  # and this long before it's a "good morning" again
GREET_S = 2.0  # sat down this long
RESPAWN_S = 3.0

CRIMES = ("crimeone", "crimetwo", "crimethree", "crimefour", "crimefive")
_QUIET_LIGHTS = ("unspecified", "nominal", "off")


@dataclass(frozen=True)
class Callout:
    clip: str

    @property
    def kind(self) -> str:
        return MOMENTS[self.clip][0]

    @property
    def urgency(self) -> int:
        return MOMENTS[self.clip][1]


def time_of_day(when: datetime) -> str:
    h = when.hour
    if 5 <= h < 12:
        return "morning"
    if 12 <= h < 17:
        return "afternoon"
    return "evening" if 17 <= h < 22 else "night"


PORT, WILD = "port", "wild"
_PORTS = {"lorville", "area18", "newbabbage", "orison", "levski", "grimhex"}
_REST_STOP = "RR_"  # how the game names every station and gateway: RR_P2_L4, RR_JP_PyroNyx
_PLANET = re.compile(r"^(Stanton|Pyro|Nyx)\d+[a-z]?$")  # a planet or moon: Nyx1, Stanton2b


def kind_of_place(location) -> str:
    """PORT: a station or a city. WILD: out on a planet or moon with nothing named around.
    Empty when it could be either, like an outpost.

    An armistice zone is no sign of a port: Checkmate's pads are outside it. But one out on a
    planet hints at a port the game leaves unnamed, so that isn't called the wild."""
    nodes = list(location.hierarchy)
    for n in nodes:
        names = {re.sub(r"[^a-z0-9]", "", x.lower()) for x in (n.id, n.display_name)}
        if n.id.startswith(_REST_STOP) or names & _PORTS:
            return PORT
    if nodes and _PLANET.match(nodes[-1].id) and not location.armistice_zone:
        return WILD
    return ""


class _Low:
    """One level running down: a warning at 25% and another at 10%, once each."""

    def __init__(self, low: str, critical: str) -> None:
        self.clips = ((CRITICAL, critical), (LOW, low))
        self.said = 1.0  # the lowest mark spoken so far
        self._since: float | None = None

    def update(self, level: float | None, now: float) -> str | None:
        if level is None:
            self._since = None
            return None
        if self.said < 1.0 and level > self.said + REARM:
            self.said = next((m for m, _c in reversed(self.clips) if level <= m), 1.0)
        hit = next(((m, c) for m, c in self.clips if level <= m and m < self.said), None)
        if hit is None:
            self._since = None
            return None
        if self._since is None:
            self._since = now
        if now - self._since < SETTLE_S:
            return None
        self.said, self._since = hit[0], None
        return hit[1]


class _Ship:
    """What's remembered about the ship you're in. A different ship starts fresh."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.fuel = _Low("fuellow", "fuelcritical")
        self.qfuel = _Low("qfuellow", "qfuelcritical")
        self.shields: list[tuple[float, float]] = []  # (when, level) over the last second
        self.shield_hit_at = -1e9
        self.shield_said = False
        self.shield_up = False  # they've been up, so they can go down
        self.down_since: float | None = None
        self.hull: float | None = None
        self.hull_mark = 1.0  # the lowest of 75, 50, 25% spoken or already passed
        self.hull_hit_at = -1e9
        self.missile_at: float | None = None
        self.missile_clear: float | None = None
        self.air_since: float | None = None
        self.flown = False
        self.down_at: float | None = None
        self.traveling = False
        self.trip_said_at = 0.0  # when it left, or the last line about it
        self.eta: float | None = None


class Callouts:
    def __init__(self) -> None:
        self.ship: _Ship | None = None
        self.food = _Low("foodlow", "foodcritical")
        self.water = _Low("waterlow", "watercritical")
        self._aboard_since: float | None = None
        self._last_aboard: float | None = None
        self._greeted = False
        self._place = ""  # where you are: PORT, WILD, or not sure
        self._parked = ""  # the same, where you last sat in a landed ship
        self._left = ""  # and where that was when you got out
        self._air: float | None = None  # the level the next fall is measured from
        self._air_fell_at = -1e9
        self._air_said_at: float | None = None  # None: no warning is running
        self._crime: dict[str, int] = {}  # by jurisdiction
        self._crime_now: tuple[str, int] | None = None
        self._crime_since = 0.0
        self._dead = False
        self._respawns: int | None = None
        self._woke_at: float | None = None

    def update(
        self,
        frame,
        now: float,
        *,
        respawns: int = 0,
        wall: float | None = None,
    ) -> list[Callout]:
        """The moments to speak about now. respawns: how many the game has reported so far."""
        if frame is None or game_state(frame) != "in_game" or not frame.HasField("actor"):
            self._pause(now)
            return []
        wall = time.time() if wall is None else wall
        out: list[str] = []
        actor = frame.actor
        alive = self._life(actor.vitals, respawns, now, out)
        if alive:
            self._oxygen(actor.vitals.oxygen, now, out)
            for low, gauge in ((self.food, actor.vitals.hunger), (self.water, actor.vitals.thirst)):
                self._add(out, low.update(_ratio(gauge), now))
        self._crimestat(actor.state, now, out)
        self._place = kind_of_place(actor.state.location)
        if self._place == PORT and actor.state.crime_stat:
            self._place = ""  # wanted here: no time to freshen up
        if frame.HasField("vehicle"):
            self._vehicle(frame.vehicle.state, now, wall, out)
        else:
            self._leave()
        return [Callout(c) for c in out]

    @staticmethod
    def _add(out: list[str], clip: str | None) -> None:
        if clip:
            out.append(clip)

    def _pause(self, now: float) -> None:
        """Loading, the menu, or no reports: nothing carries over a gap."""
        self._leave()
        self._air = self._air_said_at = None
        self._crime_now = None

    # -- you --

    def _life(self, vitals, respawns: int, now: float, out: list[str]) -> bool:
        if self._respawns is None:
            self._respawns = respawns
        alive = not (vitals.health.max > 0 and vitals.health.current <= 0)
        if not alive:
            self._dead = True
            self._parked = self._left = ""  # you'll wake up somewhere else
            self._woke_at = None
            self._air = self._air_said_at = None
        elif self._dead or respawns > self._respawns:
            self._dead, self._respawns = False, respawns
            self._woke_at = now
        if self._woke_at is not None and now - self._woke_at >= RESPAWN_S:
            self._woke_at = None
            out.append("respawn")
        return alive

    def _oxygen(self, gauge, now: float, out: list[str]) -> None:
        """It doesn't refill, it stops falling: warn while it falls, and stop once it
        has held steady."""
        level = _ratio(gauge)
        if level is None:
            return
        if self._air is None or level > self._air:
            self._air = level
            return
        fell = self._air - level >= OXYGEN_DROP
        if fell:
            self._air, self._air_fell_at = level, now
        if self._air_said_at is None:
            if fell:
                out.append("oxygen" if level > OXYGEN_CRITICAL else "oxygencritical")
                self._air_said_at = now
        elif now - self._air_fell_at >= OXYGEN_HOLD_S:
            out.append("oxygenstable")
            self._air_said_at = None
        elif fell and now - self._air_said_at >= OXYGEN_AGAIN_S:
            out.append("oxygenfalling" if level > OXYGEN_CRITICAL else "oxygencritical")
            self._air_said_at = now

    def _crimestat(self, state, now: float, out: list[str]) -> None:
        law = state.location.jurisdiction if state.location.HasField("jurisdiction") else None
        if law is None:
            self._crime_now = None
            return
        seen = (law.id or law.display_name, int(state.crime_stat))
        if seen != self._crime_now:
            self._crime_now, self._crime_since = seen, now
            return
        if now - self._crime_since < CRIME_SETTLE_S:
            return
        where, level = seen
        before = self._crime.get(where)
        self._crime[where] = level
        if before is None or level == before:
            return
        if level > before:
            out.append(CRIMES[min(level, len(CRIMES)) - 1])
        elif level == 0:
            out.append("crimeclear")

    # -- the ship --

    def _leave(self) -> None:
        self._aboard_since = None
        self._greeted = False
        if self.ship is not None:
            s = self.ship
            s.shields, s.down_since, s.shield_up = [], None, False
            s.traveling, s.air_since, s.down_at = False, None, None
            s.hull = None

    def _vehicle(self, v, now: float, wall: float, out: list[str]) -> None:
        name = v.class_name or v.name
        if self.ship is None or self.ship.name != name:
            self.ship = _Ship(name)
        s = self.ship
        traveling = self._quantum(s, v, now, out)
        if _enum(v, "type", "VEHICLE_TYPE_") in ("spaceship", "unspecified"):
            self._greet(now, wall, traveling, out)
        if v.HasField("flight"):
            down = v.flight.state.is_landed
            self._landing(s, down, now, out)
            self._parked = self._place if down else ""
            i = v.flight.instruments
            # Exactly zero is a ship without power, not an empty tank.
            self._add(out, s.fuel.update(i.hydrogen_fuel or None, now))
            quantum = i.quantum_fuel if i.HasField("quantum_fuel") else 0
            self._add(out, s.qfuel.update(quantum or None, now))
        self._shields(s, v, now, out)
        self._hull(s, v, now, out)
        self._missile(s, v, now, out)

    def _greet(self, now: float, wall: float, traveling: bool, out: list[str]) -> None:
        if self._aboard_since is None:
            self._aboard_since = now
            last = self._last_aboard
            self._away = None if last is None else now - last
            self._left = self._parked  # still from before you got out
        self._last_aboard = now
        if self._greeted or now - self._aboard_since < GREET_S:
            return
        self._greeted = True
        if traveling:
            return
        if self._away is None or self._away >= DAY_AWAY_S:
            out.append(time_of_day(datetime.fromtimestamp(wall)))
        elif self._away >= AWAY_S:
            same = self._left if self._left == self._place else ""
            out.append({PORT: "backport", WILD: "backwild"}.get(same, "welcomeback"))

    @staticmethod
    def _quantum(s: _Ship, v, now: float, out: list[str]) -> bool:
        q = v.quantum_travel
        traveling = v.HasField("quantum_travel") and (
            _enum(q, "state", "QUANTUM_TRAVEL_STATE_") == "traveling"
        )
        if not traveling:
            if s.traveling and s.eta is not None and s.eta <= AT_STOP_S:
                out.append("arrived")
            s.traveling, s.eta = False, None
            return False
        if not s.traveling:
            s.traveling, s.eta, s.trip_said_at = True, None, now
        if q.HasField("eta_seconds"):
            eta = q.eta_seconds
            if s.eta is None:  # just left: the game knows the whole trip at once
                clip = next((c for low, up, c in QT_LEAVING if low <= eta < up), None)
                if clip:
                    out.append(clip)
            elif now - s.trip_said_at >= QT_APART_S:
                clip = next((c for mark, c in QT_MARKS if s.eta > mark >= eta), None)
                if clip:
                    out.append(clip)
                    s.trip_said_at = now
            s.eta = eta
        return True

    def _landing(self, s: _Ship, landed: bool, now: float, out: list[str]) -> None:
        if not landed:
            s.down_at = None
            if s.air_since is None:
                s.air_since = now
            s.flown = s.flown or now - s.air_since >= FLOWN_S
            return
        s.air_since = None
        if s.down_at is None:
            s.down_at = now
        if s.flown and now - s.down_at >= LANDED_S:
            s.flown = False
            out.append({PORT: "landedport", WILD: "landedwild"}.get(self._place, "landed"))

    @staticmethod
    def _shields(s: _Ship, v, now: float, out: list[str]) -> None:
        light = _enum(v.annunciators, "shld", "ANNUNCIATOR_STATE_")
        nav = _enum(v.master_mode, "mode", "VEHICLE_MASTER_MODE_") == "navigation"
        off = v.HasField("annunciators") and light == "off"
        if v.HasField("power") and not v.power.shield_generators:
            off = True
        if not v.HasField("shields") or off or nav:
            s.shields, s.down_since, s.shield_up = [], None, False
            return
        level = v.shields.level
        s.shields = [(t, x) for t, x in s.shields if now - t <= 1.0]
        dropped = bool(s.shields) and max(x for _t, x in s.shields) - level >= SHIELD_HIT
        s.shields.append((now, level))
        if level >= SHIELD_BACK:
            s.shield_up = True
        if level <= 0.01 and s.shield_up:
            if s.down_since is None:
                s.down_since = now
            elif now - s.down_since >= 0.5:
                s.shield_up, s.down_since = False, None
                s.shield_said, s.shield_hit_at = True, now
                out.append("shielddown")
            return
        s.down_since = None
        if dropped:
            if now - s.shield_hit_at >= QUIET_S:
                s.shield_said = False
            s.shield_hit_at = now
            if not s.shield_said:
                s.shield_said = True
                out.append("shieldhit")

    @staticmethod
    def _hull(s: _Ship, v, now: float, out: list[str]) -> None:
        if not v.HasField("health"):
            return
        level, before = v.health, s.hull
        s.hull = level
        marks = ((0.25, "hullquarter"), (0.5, "hullhalf"), (0.75, "hullthreequarters"))
        passed = next((m for m, _c in marks if level <= m), 1.0)
        if before is None or level > before:  # just sat down in it, or it was repaired
            s.hull_mark = passed
            return
        if before - level < HULL_HIT:
            s.hull = before  # too small to count yet: small hits add up
            return
        quiet = now - s.hull_hit_at >= QUIET_S
        s.hull_hit_at = now
        if passed < s.hull_mark:
            s.hull_mark = passed
            out.append(dict(marks)[passed])
        elif quiet:
            out.append("hullhit")

    @staticmethod
    def _missile(s: _Ship, v, now: float, out: list[str]) -> None:
        lit = v.HasField("annunciators") and (
            _enum(v.annunciators, "misl", "ANNUNCIATOR_STATE_") not in _QUIET_LIGHTS
        )
        if not lit:  # the light can flash: gone for two seconds is gone
            if s.missile_clear is None:
                s.missile_clear = now
            elif now - s.missile_clear >= 2.0:
                s.missile_at = None
            return
        s.missile_clear = None
        if s.missile_at is None or now - s.missile_at >= MISSILE_AGAIN_S:
            s.missile_at = now
            out.append("missile")


def _ratio(gauge) -> float | None:
    return gauge.current / gauge.max if gauge.max > 0 else None
