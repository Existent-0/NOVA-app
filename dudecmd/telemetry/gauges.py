"""The readings the Macro Pad's live keys show: quantum time left, shields, fuel and so on.

Each is a short value, a line under it, how full it is, and a color. A reading the game
isn't giving right now (on foot, or the game closed) is a dash, never a zero.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

from dudecmd.telemetry.situation import _enum, quantum_traveling

# (group, [(id, name, short name for the key)])
LIVE = (
    ("Quantum", [("quantum", "Quantum Time Left", "Quantum")]),
    (
        "Ship",
        [
            ("shields", "Shields", "Shields"),
            ("hull", "Hull", "Hull"),
            ("fuel", "Hydrogen Fuel", "Hydrogen"),
            ("qfuel", "Quantum Fuel", "Qt Fuel"),
            ("decoys", "Decoys Left", "Decoys"),
            ("noise", "Noise Left", "Noise"),
            ("gravity", "Gravity", "Gravity"),
        ],
    ),
    (
        "You",
        [
            ("oxygen", "Oxygen", "Oxygen"),
            ("food", "Food", "Food"),
            ("water", "Water", "Water"),
        ],
    ),
    ("Contract", [("contract", "Contract Time Left", "Contract")]),
)
NAMES = {i: name for _g, items in LIVE for i, name, _s in items}
SHORT = {i: short for _g, items in LIVE for i, _n, short in items}

READY, GOOD, CAUTION, BAD, OFF = "ready", "good", "caution", "danger", "off"


@dataclass(frozen=True)
class Gauge:
    value: str
    sub: str = ""
    level: float | None = None  # 0 to 1, for the bar
    look: str = READY


NONE = Gauge("–", look=OFF)


def clock(seconds: float) -> str:
    s = max(0, math.ceil(seconds))
    if s >= 3600:
        return f"{s // 3600}:{s % 3600 // 60:02}:{s % 60:02}"
    return f"{s // 60}:{s % 60:02}"


def _level(x: float) -> Gauge:
    x = min(max(x, 0.0), 1.0)
    look = BAD if x <= 0.10 else CAUTION if x <= 0.25 else GOOD
    # 99.6% isn't full, and 0.4% isn't empty.
    pct = max(1, min(99, round(x * 100))) if 0 < x < 1 else round(x * 100)
    return Gauge(f"{pct}%", level=round(x, 2), look=look)


def _quantum(v) -> Gauge:
    q = v.quantum_travel
    state = _enum(q, "state", "QUANTUM_TRAVEL_STATE_")
    where = q.destination.display_name if q.HasField("destination") else ""
    if state == "traveling":
        if not q.HasField("eta_seconds"):
            return Gauge("…", where)
        look = CAUTION if q.eta_seconds <= 60 else READY
        return Gauge(clock(q.eta_seconds), where, look=look)
    if state == "aligning":
        return Gauge("Spool", where, level=round(min(q.spool_ratio, 1.0), 2))
    if state == "cooldown":
        return Gauge("Cool", look=OFF)
    if state == "idle":
        return Gauge("Ready", look=GOOD)
    return Gauge("Off", look=OFF)


def _pods(frame, kind: str) -> Gauge:
    pods = [
        p for p in frame.weapons.countermeasures if _enum(p, "type", "COUNTERMEASURE_TYPE_") == kind
    ]
    if not pods:
        return NONE
    n = sum(p.amount for p in pods)
    return Gauge(str(n), look=BAD if n == 0 else CAUTION if n <= 5 else READY)


def _gravity(frame) -> Gauge:
    """Whether you'd fall. "Zero G" only where the game itself says so: outside, with exactly
    none, or in open space. A tiny pull still counts, and never rounds down to zero."""
    from dudecmd.telemetry.callouts import NO_RADAR_M, SHIP_G

    if not frame.HasField("actor") or quantum_traveling(frame):
        return NONE
    a = frame.actor
    if not frame.HasField("vehicle"):
        where = _enum(a.state, "locomotion", "ACTOR_LOCOMOTION_STATE_")
        g = a.vitals.gravity
        if where == "seated" or g >= SHIP_G:  # a ship or a station makes its own
            return NONE
        if g <= 0:
            return Gauge("Zero G", look=GOOD) if where == "eva" else NONE
        return Gauge(f"{g:.2f} G" if g >= 0.01 else "Low G", look=CAUTION)
    flight = frame.vehicle.state.flight
    if flight.state.is_landed:
        return Gauge("Landed", look=GOOD)
    i = flight.instruments
    if i.HasField("altitude"):
        return Gauge("Gravity", "Fall risk", look=CAUTION)
    places = a.state.location.hierarchy
    # The system and its star, and nothing else near: no planet or moon to fall to.
    if 0 < len(places) <= 2 and i.radar_altitude >= NO_RADAR_M:
        return Gauge("Zero G", look=GOOD)
    return Gauge("Unsure", look=OFF)


def read(item: str, frame, contract=None, wall: float | None = None) -> Gauge:
    """What a live key shows for this frame (None: the game isn't telling)."""
    if frame is None:
        return NONE
    if item == "contract":
        if contract is None:
            return NONE
        if not contract.HasField("ends_at_unix_ms"):
            return Gauge("No limit", look=OFF)
        left = contract.ends_at_unix_ms / 1000 - (time.time() if wall is None else wall)
        look = BAD if left <= 60 else CAUTION if left <= 300 else READY
        return Gauge(clock(left), look=look)
    if item in ("oxygen", "food", "water"):
        if not frame.HasField("actor"):
            return NONE
        vitals = frame.actor.vitals
        g = {"oxygen": vitals.oxygen, "food": vitals.hunger, "water": vitals.thirst}[item]
        return _level(g.current / g.max) if g.max > 0 else NONE
    if item == "gravity":
        return _gravity(frame)
    if item in ("decoys", "noise"):
        if not frame.HasField("weapons"):
            return NONE
        return _pods(frame, {"decoys": "decoy", "noise": "noise"}[item])
    if not frame.HasField("vehicle"):
        return NONE
    v = frame.vehicle.state
    if item == "quantum":
        return _quantum(v) if v.HasField("quantum_travel") else NONE
    if item == "shields":
        if not v.HasField("shields"):
            return NONE
        light = _enum(v.annunciators, "shld", "ANNUNCIATOR_STATE_")
        if v.HasField("annunciators") and light == "off":
            return Gauge("Off", look=OFF)
        return _level(v.shields.level)
    if item == "hull":
        return _level(v.health) if v.HasField("health") else NONE
    if item in ("fuel", "qfuel") and v.HasField("flight"):
        i = v.flight.instruments
        x = i.hydrogen_fuel if item == "fuel" else i.quantum_fuel
        return _level(x) if x > 0 else NONE  # exactly zero: the ship has no power
    return NONE
