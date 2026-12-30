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
    ("quantum", "Quantum travel", "How long the trip is, and when you arrive."),
    ("landed", "Landing", "At a station or city, also if you need repairs or fuel."),
    ("shields", "Shields", "When they're hit, and when they're down."),
    ("hull", "Hull damage", "The first hit, then 75%, 50%, and 25%."),
    (
        "targeted",
        "Target lock",
        "When someone targets your ship. Once, until you're clear for a while.",
    ),
    ("missilelock", "Missile lock", "When someone has a missile lock on you, before they fire."),
    ("missile", "Incoming missile", "When a missile is on its way to you."),
    ("fuel", "Low fuel", "Hydrogen and quantum, at 25% and 10%."),
    ("vitals", "Low food and water", "At 25% and 10%."),
    ("oxygen", "Oxygen dropping", "Repeats until your oxygen holds steady."),
    (
        "helmet",
        "Helmet off",
        "When you leave your seat without it, or can't breathe where you are.",
    ),
    ("outside", "Extreme conditions", "Dangerous heat, cold, or radiation when you step out."),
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
    # As a trip starts: how long it is.
    "qtundertwo": ("quantum", WARNING),
    "qtunderthree": ("quantum", WARNING),
    "qtunderfour": ("quantum", WARNING),
    "qtunderfive": ("quantum", WARNING),
    "qtundersix": ("quantum", WARNING),
    "qtaboutsix": ("quantum", WARNING),
    "qtaboutseven": ("quantum", WARNING),
    "qtabouteight": ("quantum", WARNING),
    "qtaboutnine": ("quantum", WARNING),
    "qtaboutten": ("quantum", WARNING),
    "qtabouteleven": ("quantum", WARNING),
    "qtabouttwelve": ("quantum", WARNING),
    "qtaboutthirteen": ("quantum", WARNING),
    "qtaboutfourteen": ("quantum", WARNING),
    "qtaboutfifteen": ("quantum", WARNING),
    "qtfive": ("quantum", WARNING),
    "qtthree": ("quantum", WARNING),
    "qtone": ("quantum", WARNING),
    "arrived": ("quantum", WARNING),
    "landed": ("landed", ROUTINE),
    "landedport": ("landed", ROUTINE),
    "landedwild": ("landed", ROUTINE),
    "needrepair": ("landed", ROUTINE),
    "needfuel": ("landed", ROUTINE),
    "needboth": ("landed", ROUTINE),
    "backport": ("greeting", ROUTINE),
    "backwild": ("greeting", ROUTINE),
    "shieldhit": ("shields", WARNING),
    "shielddown": ("shields", DANGER),
    "hullhit": ("hull", WARNING),
    "hullthreequarters": ("hull", WARNING),
    "hullhalf": ("hull", DANGER),
    "hullquarter": ("hull", DANGER),
    "targeted": ("targeted", WARNING),
    "missilelock": ("missilelock", WARNING),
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
    "helmetoff": ("helmet", WARNING),
    "helmetair": ("helmet", DANGER),
    "toohot": ("outside", WARNING),
    "toocold": ("outside", WARNING),
    "radiation": ("outside", WARNING),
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

# Said on its own, or as this other line until it has been recorded.
OR_ELSE = {"needrepair": "landedport", "needfuel": "landedport", "needboth": "landedport"}

_TRIP = (
    *("qtundertwo", "qtunderthree", "qtunderfour", "qtunderfive", "qtundersix"),
    *("qtaboutsix", "qtaboutseven", "qtabouteight", "qtaboutnine", "qtaboutten"),
    *("qtabouteleven", "qtabouttwelve", "qtaboutthirteen", "qtaboutfourteen", "qtaboutfifteen"),
)


@dataclass(frozen=True)
class Notice:
    """One notification with a switch of its own, on its callout's page in Settings."""

    key: str
    kind: str
    name: str
    clips: tuple[str, ...]
    hint: str = ""
    on: bool = True  # how it starts out


def _notices(kind: str, *rows) -> list[Notice]:
    return [Notice(key, kind, name, clips or (key,), *more) for key, name, clips, *more in rows]


NOTICES: tuple[Notice, ...] = (
    *_notices(
        "quantum",
        ("trip", "Trip length", _TRIP, "As you leave, for trips of 1 to 15 minutes."),
        ("qtfive", "5 minutes left", (), "", False),
        ("qtthree", "3 minutes left", (), "", False),
        ("qtone", "1 minute left", (), "", False),
        ("arrived", "Arrival", ()),
    ),
    *_notices(
        "landed",
        ("landedport", "At a station or city", ()),
        ("landed", "Anywhere else", ("landed", "landedwild")),
        ("needrepair", "Repairs needed", (), "At a station or city, with the hull under 95%."),
        ("needfuel", "Fuel needed", (), "At a station or city, with either fuel under half."),
    ),
    *_notices(
        "shields",
        ("shieldhit", "Shields hit", (), "The first hit of a fight."),
        ("shielddown", "Shields down", ()),
    ),
    *_notices(
        "hull",
        ("hullhit", "Hull hit", (), "The first hit of a fight."),
        ("hullthreequarters", "Hull at 75%", ()),
        ("hullhalf", "Hull at 50%", ()),
        ("hullquarter", "Hull at 25%", ()),
    ),
    *_notices("targeted", ("targeted", "Target lock", ())),
    *_notices("missilelock", ("missilelock", "Missile lock", ())),
    *_notices("missile", ("missile", "Incoming missile", ())),
    *_notices(
        "fuel",
        ("fuellow", "Hydrogen at 25%", ()),
        ("fuelcritical", "Hydrogen at 10%", ()),
        ("qfuellow", "Quantum fuel at 25%", ()),
        ("qfuelcritical", "Quantum fuel at 10%", ()),
    ),
    *_notices(
        "vitals",
        ("foodlow", "Food at 25%", ()),
        ("foodcritical", "Food at 10%", ()),
        ("waterlow", "Water at 25%", ()),
        ("watercritical", "Water at 10%", ()),
    ),
    *_notices(
        "oxygen",
        ("oxygen", "Starts dropping", ()),
        ("oxygenfalling", "Still dropping", ()),
        ("oxygencritical", "Dropping, under 25%", ()),
        ("oxygenstable", "Steady again", ()),
    ),
    *_notices(
        "helmet",
        ("helmetoff", "Leaving your seat", (), "Where there's air to breathe."),
        ("helmetair", "No air to breathe", ()),
    ),
    *_notices(
        "outside",
        ("toohot", "Heat", (), "60 °C or more."),
        ("toocold", "Cold", (), "-50 °C or less."),
        ("radiation", "Radiation", ()),
    ),
    *_notices(
        "crime",
        ("crimeone", "CrimeStat 1", ()),
        ("crimetwo", "CrimeStat 2", ()),
        ("crimethree", "CrimeStat 3", ()),
        ("crimefour", "CrimeStat 4", ()),
        ("crimefive", "CrimeStat 5", ()),
        ("crimeclear", "CrimeStat cleared", ()),
    ),
    *_notices(
        "greeting",
        ("hello", "Boarding a ship", ("morning", "afternoon", "evening", "night")),
        ("welcomeback", "Coming back", ("welcomeback", "backport", "backwild")),
        ("respawn", "Waking up after you die", ()),
    ),
)
_NOTICE = {clip: n for n in NOTICES for clip in n.clips}
# Two notices in one line: with either switched off, only the other one is said.
_BOTH = {"needboth": ("needrepair", "needfuel")}


@dataclass(frozen=True)
class Timing:
    """A time the player can set, in seconds."""

    key: str
    kind: str
    name: str
    hint: str
    default: int
    most: int
    minutes: bool = False  # shown in minutes
    least: int = 0


_AGAIN = "Minimum time before repeating"
TIMINGS: tuple[Timing, ...] = (
    Timing(
        "trip", "quantum", "Minimum travel time", "Trips shorter than this are silent.", 90, 900
    ),
    Timing(
        "quantum",
        "quantum",
        _AGAIN,
        "Each notification stays quiet this long after it plays.",
        0,
        3600,
    ),
    Timing(
        "landed",
        "landed",
        _AGAIN,
        "After a landing callout, new landings are silent this long.",
        90,
        3600,
    ),
    Timing(
        "shields",
        "shields",
        _AGAIN,
        "“Shields hit” plays again after this long without a hit.",
        30,
        600,
    ),
    Timing(
        "hull", "hull", _AGAIN, "“Hull hit” plays again after this long without damage.", 30, 600
    ),
    Timing(
        "targeted",
        "targeted",
        _AGAIN,
        "Plays again after this long with nobody targeting you.",
        30,
        600,
    ),
    Timing(
        "missilelock",
        "missilelock",
        _AGAIN,
        "Plays again after this long with no missile lock.",
        5,
        600,
    ),
    Timing(
        "missile",
        "missile",
        _AGAIN,
        "Repeats this often while a missile is chasing you.",
        6,
        60,
        least=2,
    ),
    Timing(
        "oxygen",
        "oxygen",
        _AGAIN,
        "Repeats this often while your oxygen is dropping.",
        4,
        60,
        least=2,
    ),
    Timing(
        "helmet",
        "helmet",
        _AGAIN,
        "“Leaving your seat” stays quiet this long after it plays.",
        0,
        3600,
    ),
    Timing(
        "outside",
        "outside",
        _AGAIN,
        "Each warning stays quiet this long after it plays.",
        900,
        7200,
        True,
    ),
    Timing(
        "away",
        "greeting",
        "Time away before a greeting",
        "Welcomes you back after this long out of a ship.",
        900,
        14400,
        True,
    ),
)
_DEFAULT_TIMES = {t.key: t.default for t in TIMINGS}


def said_as(clip: str, switches: dict, notices: dict) -> str | None:
    """The clip to say for this moment with the player's switches: itself, a plainer line in
    its place, or None. switches: by callout. notices: the ones changed from how they start."""

    def on(key: str) -> bool:
        n = _NOTICE[key]
        return switches.get(n.kind, True) and notices.get(n.key, n.on)

    wanted = [c for c in _BOTH.get(clip, (clip,)) if on(c)]
    if clip in _BOTH and len(wanted) == len(_BOTH[clip]):
        return clip
    if wanted:
        return wanted[0]
    other = OR_ELSE.get(clip)
    return other if other and on(other) else None


_ABOUT_HELMET = re.compile(r"\b(helmet|mask|seal it)\b", re.IGNORECASE)
_HELMET_ON = re.compile(r"\btake your helmet, sir\b", re.IGNORECASE)  # Jeeves, at the door

UNDOCK = "undock"  # not a callout: a reply to that command, when the ship is docked

GUIDE_VOICE = "C-H4L"  # the voice to suggest when yours has no callouts

NEEDS_REPAIR = 0.95  # hull under this at a port: more than a scratch
NEEDS_FUEL = 0.50  # either fuel under this at a port
TOO_HOT_C, TOO_COLD_C = 60.0, -50.0
RADIATION = 1.0
OUTSIDE_S = 3.0  # out in it this long: a door opening doesn't count
VACUUM_ATM = 0.05  # with no air, the temperature reads absolute zero
STILL_MPS = 1.0  # a docked ship holds this still
STILL_S = 3.0
LOW, CRITICAL = 0.25, 0.10
REARM = 0.10  # a low warning can come again once the level is this far back above it
SETTLE_S = 1.0  # a level or a landing counts once it's held this long
LANDED_S = 3.0  # a landing can bounce
FLOWN_S = 10.0  # in the air this long before a touchdown is a landing
# As a trip starts: under this long, this line. A shorter one than the first, or a longer one
# than the last, has no line.
QT_SHORTEST_S = 60.0
QT_LEAVING = tuple(
    zip((120, 180, 240, 300, 360, *(m * 60 + 30 for m in range(6, 16))), _TRIP, strict=True)
)
QT_MARKS = ((60.0, "qtone"), (180.0, "qtthree"), (300.0, "qtfive"))  # off to start with
QT_APART_S = 30.0  # no countdown this soon after leaving
QT_LATE_S = 0.5  # the first report can come this late
AT_STOP_S = 3.0  # travel that ends with more than this to go was cut short
SHIELD_HIT = 0.03  # a drop this big within a second is a hit
SHIELD_BACK = 0.5  # back up this far: they can go down again
HULL_HIT = 0.005
QUIET_S = 30.0  # no damage this long: the next hit is a new fight
OXYGEN_DROP = 0.01
OXYGEN_HOLD_S = 1.5  # no fall this long: it has steadied
OXYGEN_CRITICAL = 0.25
HELMET_STOOD_S = 1.0  # out of the seat this long: not just changing seats
HELMET_WAIT_S = 8.0  # for the game log to say where it is
HELMET_AIR_S = 1.0  # no air to breathe this long
HELMET_AGAIN_S = 10.0  # between the two helmet warnings
CRIME_SETTLE_S = 2.0  # crossing a border, the level can lag behind the name
DAY_AWAY_S = 4 * 3600.0  # and this long before it's a "good morning" again
GREET_S = 2.0  # sat down this long
RESPAWN_S = 3.0

CRIMES = ("crimeone", "crimetwo", "crimethree", "crimefour", "crimefive")
# The one missile light: steady red while someone has a missile lock on you, flashing once a
# missile is in the air (seen live by the sc-cockpit project, Dec 23, 2026).
_MISSILE, _MISSILE_LOCK = "major_flashing", "major_on"
MISSILE_LOCK_S = 0.5  # held this long
# The radar light: steady red while something has the ship targeted. In Wingman AI's recorded
# fight it came on 28 s before the first hit and stayed on. Amber is the radar itself.
_TARGETED = "major_on"
TARGETED_S = 1.0


@dataclass(frozen=True)
class Callout:
    clip: str
    helmet: bool | None = None  # on, off, or not known: see helmet_fits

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
_SAFE_CITIES = {"area18", "newbabbage", "orison", "lorville", "levski", "grimhex"}
_REST_STOP = "RR_"  # how the game names every station and gateway: RR_P2_L4, RR_JP_PyroNyx
_PLANET = re.compile(r"^(Stanton|Pyro|Nyx)\d+[a-z]?$")  # a planet or moon: Nyx1, Stanton2b


def kind_of_place(location) -> str:
    """PORT: a station or a safe city. WILD: out on a planet or moon with nothing named around.
    Empty when it could be either, like an outpost.

    Armistice zones say nothing either way: Checkmate's pads are outside one, and there's one
    out on Nyx I, which isn't safe."""
    nodes = list(location.hierarchy)
    for n in nodes:
        names = {re.sub(r"[^a-z0-9]", "", x.lower()) for x in (n.id, n.display_name)}
        if n.id.startswith(_REST_STOP) or names & _SAFE_CITIES:
            return PORT
    if nodes and _PLANET.match(nodes[-1].id):
        return WILD
    return ""


def helmet_fits(text: str, helmet: bool | None) -> bool:
    """A line that mentions your helmet is only said when it's true. helmet: on, off, or None
    when it isn't known, and then none of them are."""
    if not _ABOUT_HELMET.search(text):
        return True
    return helmet is bool(_HELMET_ON.search(text))


def makes_callouts(pack) -> bool:
    """This voice has something to say on its own."""
    return pack is not None and any(pack.clips.get(c) for c in MOMENTS)


def lines_for(clip: str, recorded) -> tuple[str, ...]:
    """The clips to pick a line for this moment from. recorded(clip): the voice has it."""
    if not recorded(clip) and clip in OR_ELSE:
        clip = OR_ELSE[clip]
    return tuple(c for c in (clip, ALSO.get(clip)) if c and recorded(c))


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


class _Lock:
    """A warning light: said once, when it has held, until it's been out a while."""

    def __init__(self, hold: float) -> None:
        self.hold = hold
        self.since: float | None = None
        self.lit_at = -1e9
        self.said = False

    def skip(self, now: float) -> None:
        self.lit_at, self.since, self.said = now, None, True

    def update(self, lit: bool, now: float, clear: float) -> bool:
        """clear: out this long, and the next time is new."""
        if not lit:
            self.since = None
            if now - self.lit_at >= clear:
                self.said = False
            return False
        self.lit_at = now
        if self.since is None:
            self.since = now
        if self.said or now - self.since < self.hold:
            return False
        self.said = True
        return True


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
        self.lock = _Lock(MISSILE_LOCK_S)
        self.targeted = _Lock(TARGETED_S)
        self.air_since: float | None = None
        self.flown = False
        self.down_at: float | None = None
        self.traveling = False
        self.left_at = 0.0  # when the trip began
        self.trip = 0.0  # how long it is, in seconds
        self.eta: float | None = None
        self.levels: dict[str, float] = {}  # each fuel, as last reported with the power on
        self.still_since: float | None = None


class Callouts:
    def __init__(self) -> None:
        self.times: dict = {}  # the timings changed from how they start (TIMINGS)
        self._said_at: dict[str, float] = {}  # notices with a gap of their own
        self.docked = False  # as near as the game tells: there's no report for it
        self._at_port = False
        self._outside: tuple[str, float] | None = None  # (warning due, since when)
        self._outside_said: dict[str, float] = {}
        self.ship: _Ship | None = None
        self.food = _Low("foodlow", "foodcritical")
        self.water = _Low("waterlow", "watercritical")
        self._aboard_since: float | None = None
        self._last_aboard: float | None = None
        self._greeted = False
        self._landed_at = float("-inf")  # the last landing with a line, in any ship
        self._place = ""  # where you are: PORT, WILD, or not sure
        self._parked = ""  # the same, where you last sat in a landed ship
        self._left = ""  # and where that was when you got out
        self._air: float | None = None  # the level the next fall is measured from
        self._air_fell_at = -1e9
        self._air_said_at: float | None = None  # None: no warning is running
        self._seated = False  # in a ship or vehicle
        self._stood_at: float | None = None  # just got up, and the helmet isn't checked yet
        self._no_air_at: float | None = None
        self._no_air_said = False
        self._helmet_said_at = float("-inf")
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
        helmet: bool | None = None,
        times: dict | None = None,
    ) -> list[Callout]:
        """The moments to speak about now. respawns: how many the game has reported so far.
        helmet: on, off, or None when it isn't known (gamelog.helmet). times: the player's own
        timings, by Timing.key."""
        self.times = times or {}
        if frame is None or game_state(frame) != "in_game" or not frame.HasField("actor"):
            self._pause(now)
            return []
        wall = time.time() if wall is None else wall
        out: list[str] = []
        actor = frame.actor
        alive = self._life(actor.vitals, respawns, now, out)
        if alive:
            self._helmet(actor, frame.HasField("vehicle"), helmet, now, out)
            self._oxygen(actor.vitals.oxygen, now, out)
            for low, gauge in ((self.food, actor.vitals.hunger), (self.water, actor.vitals.thirst)):
                self._add(out, low.update(_ratio(gauge), now))
        self._crimestat(actor.state, now, out)
        self._place = kind_of_place(actor.state.location)
        self._at_port = self._place == PORT
        if self._place == PORT and actor.state.crime_stat:
            self._place = ""  # wanted here: no time to freshen up
        if frame.HasField("vehicle"):
            self._vehicle(frame.vehicle.state, now, wall, out)
        else:
            self._leave()
        if alive:
            self._conditions(actor, frame.HasField("vehicle"), now, out)
        return [Callout(c, helmet) for c in out]

    def _time(self, key: str) -> float:
        return float(self.times.get(key, _DEFAULT_TIMES[key]))

    def _again(self, clip: str, gap: str, now: float) -> bool:
        """Long enough since this notice was last due."""
        key = _NOTICE[clip].key
        if now - self._said_at.get(key, float("-inf")) < self._time(gap):
            return False
        self._said_at[key] = now
        return True

    @staticmethod
    def _add(out: list[str], clip: str | None) -> None:
        if clip:
            out.append(clip)

    def _pause(self, now: float) -> None:
        """Loading, the menu, or no reports: nothing carries over a gap."""
        self._leave()
        self._air = self._air_said_at = None
        self._crime_now = None
        self._outside = None
        self._helmet_reset()

    # -- you --

    def _conditions(self, actor, aboard: bool, now: float, out: list[str]) -> None:
        """In a seat the game reports the air in the cockpit, so this waits until you're out."""
        clip = None
        if not aboard and _enum(actor.state, "locomotion", "ACTOR_LOCOMOTION_STATE_") != "seated":
            e = actor.environment
            if e.ambient_radiation_rate >= RADIATION:
                clip = "radiation"
            elif actor.vitals.pressure > VACUUM_ATM:
                if e.external_temperature >= TOO_HOT_C:
                    clip = "toohot"
                elif e.external_temperature <= TOO_COLD_C:
                    clip = "toocold"
        if clip is None:
            self._outside = None
            return
        if self._outside is None or self._outside[0] != clip:
            self._outside = (clip, now)
        if now - self._outside[1] < OUTSIDE_S:
            return
        if now - self._outside_said.get(clip, float("-inf")) >= self._time("outside"):
            self._outside_said[clip] = now
            out.append(clip)

    def _helmet_reset(self) -> None:
        self._seated = False
        self._stood_at = self._no_air_at = None
        self._no_air_said = False

    def _helmet(self, actor, aboard: bool, worn: bool | None, now: float, out: list[str]) -> None:
        """Your helmet is off as you leave your seat, or where there's no air to breathe. Only
        when that's certain."""
        where = _enum(actor.state, "locomotion", "ACTOR_LOCOMOTION_STATE_")
        if where == "seated":
            self._seated = self._seated or aboard
            self._stood_at = None
        elif where in ("on_foot", "eva") and self._seated:
            self._seated, self._stood_at = False, now

        no_air = actor.HasField("environment") and not actor.environment.breathable_atmosphere
        if not no_air or worn:
            self._no_air_at, self._no_air_said = None, False
        elif self._no_air_at is None:
            self._no_air_at = now
        clip = None
        if self._no_air_at is not None and worn is False and not self._no_air_said:
            if now - self._no_air_at >= HELMET_AIR_S:
                self._no_air_said, clip = True, "helmetair"

        if self._stood_at is not None:
            if worn or now - self._stood_at > HELMET_WAIT_S:
                self._stood_at = None
            elif worn is False and now - self._stood_at >= HELMET_STOOD_S:
                self._stood_at = None
                if now - self._helmet_said_at >= HELMET_AGAIN_S or not no_air:
                    clip = "helmetair" if no_air else "helmetoff"
        if clip == "helmetoff" and not self._again(clip, "helmet", now):
            clip = None
        if clip:
            self._helmet_said_at = now
            out.append(clip)

    def _life(self, vitals, respawns: int, now: float, out: list[str]) -> bool:
        if self._respawns is None:
            self._respawns = respawns
        alive = not (vitals.health.max > 0 and vitals.health.current <= 0)
        if not alive:
            self._dead = True
            self._parked = self._left = ""  # you'll wake up somewhere else
            self._woke_at = None
            self._air = self._air_said_at = None
            self._helmet_reset()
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
        elif fell and now - self._air_said_at >= self._time("oxygen"):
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
        self.docked = False
        if self.ship is not None:
            s = self.ship
            s.still_since = None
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
            i = v.flight.instruments
            for fuel in ("hydrogen_fuel", "quantum_fuel"):
                if getattr(i, fuel) > 0:
                    s.levels[fuel] = getattr(i, fuel)
            self._landing(s, v, down, now, out)
            self._parked = self._place if down else ""
            self._dock(s, i.speed, down, traveling, now)
            # Exactly zero is a ship without power, not an empty tank.
            self._add(out, s.fuel.update(i.hydrogen_fuel or None, now))
            quantum = i.quantum_fuel if i.HasField("quantum_fuel") else 0
            self._add(out, s.qfuel.update(quantum or None, now))
        self._shields(s, v, now, out)
        self._hull(s, v, now, out)
        self._missile(s, v, now, out)
        self._locks(s, v, now, out)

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
        elif self._away >= self._time("away"):
            same = self._left if self._left == self._place else ""
            out.append({PORT: "backport", WILD: "backwild"}.get(same, "welcomeback"))

    def _quantum(self, s: _Ship, v, now: float, out: list[str]) -> bool:
        q = v.quantum_travel
        traveling = v.HasField("quantum_travel") and (
            _enum(q, "state", "QUANTUM_TRAVEL_STATE_") == "traveling"
        )
        if not traveling:
            there = s.eta is not None and s.eta <= AT_STOP_S
            if s.traveling and there:
                self._trip_line(s, "arrived", now, out)
            s.traveling, s.eta = False, None
            return False
        if not s.traveling:
            s.traveling, s.eta, s.trip, s.left_at = True, None, 0.0, now
        if q.HasField("eta_seconds"):
            before, s.eta = s.eta, q.eta_seconds
            s.trip = max(s.trip, s.eta)
            clip = None
            if before is None:  # just left: the game knows the whole trip at once
                if s.eta >= QT_SHORTEST_S:
                    clip = next((c for under, c in QT_LEAVING if s.eta < under), None)
            elif now - s.left_at >= QT_APART_S:
                clip = next((c for mark, c in QT_MARKS if before > mark >= s.eta), None)
            if clip:
                self._trip_line(s, clip, now, out)
        s.trip = max(s.trip, now - s.left_at)
        return True

    def _trip_line(self, s: _Ship, clip: str, now: float, out: list[str]) -> None:
        """Say it, unless the whole trip is a short one, or it was said too recently."""
        if s.trip >= self._time("trip") - QT_LATE_S and self._again(clip, "quantum", now):
            out.append(clip)

    def _dock(self, s: _Ship, speed: float, down: bool, traveling: bool, now: float) -> None:
        """Docked, or parked at a port: the ship sits still. Hovering in place looks the same,
        so this only decides how to answer "undock", never whether to run it."""
        if traveling or abs(speed) > STILL_MPS:
            s.still_since = None
        elif s.still_since is None:
            s.still_since = now
        still = s.still_since is not None and now - s.still_since >= STILL_S
        self.docked = still and (self._at_port if down else True)

    def _needs(self, s: _Ship, v) -> str | None:
        """What the ship could use while it's at a port."""
        repair = v.HasField("health") and v.health < NEEDS_REPAIR
        fuel = any(level < NEEDS_FUEL for level in s.levels.values())
        if repair and fuel:
            return "needboth"
        return "needrepair" if repair else "needfuel" if fuel else None

    def _landing(self, s: _Ship, v, landed: bool, now: float, out: list[str]) -> None:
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
            if now - self._landed_at < self._time("landed"):
                return
            self._landed_at = now
            clip = {PORT: "landedport", WILD: "landedwild"}.get(self._place, "landed")
            out.append(self._needs(s, v) or clip if self._place == PORT else clip)

    def _shields(self, s: _Ship, v, now: float, out: list[str]) -> None:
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
            if now - s.shield_hit_at >= self._time("shields"):
                s.shield_said = False
            s.shield_hit_at = now
            if not s.shield_said:
                s.shield_said = True
                out.append("shieldhit")

    def _hull(self, s: _Ship, v, now: float, out: list[str]) -> None:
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
        quiet = now - s.hull_hit_at >= self._time("hull")
        s.hull_hit_at = now
        if passed < s.hull_mark:
            s.hull_mark = passed
            out.append(dict(marks)[passed])
        elif quiet:
            out.append("hullhit")

    def _missile(self, s: _Ship, v, now: float, out: list[str]) -> None:
        if _light(v, "misl") != _MISSILE:  # gone for two seconds is gone
            if s.missile_clear is None:
                s.missile_clear = now
            elif now - s.missile_clear >= 2.0:
                s.missile_at = None
            return
        s.missile_clear = None
        if s.missile_at is None or now - s.missile_at >= self._time("missile"):
            s.missile_at = now
            out.append("missile")

    def _locks(self, s: _Ship, v, now: float, out: list[str]) -> None:
        light = _light(v, "misl")
        if light == _MISSILE:
            s.lock.skip(now)  # the light goes steady again after a missile: no news
        elif s.lock.update(light == _MISSILE_LOCK, now, self._time("missilelock")):
            out.append("missilelock")
        lit = _light(v, "radr") == _TARGETED and not v.flight.state.is_landed
        fighting = now - max(s.shield_hit_at, s.hull_hit_at) < QUIET_S
        if lit and (fighting or light in (_MISSILE, _MISSILE_LOCK)):
            s.targeted.skip(now)  # you already know
        elif s.targeted.update(lit, now, self._time("targeted")):
            out.append("targeted")


def _light(v, name: str) -> str:
    return _enum(v.annunciators, name, "ANNUNCIATOR_STATE_") if v.HasField("annunciators") else ""


def _ratio(gauge) -> float | None:
    return gauge.current / gauge.max if gauge.max > 0 else None
