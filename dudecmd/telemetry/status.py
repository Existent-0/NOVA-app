""" "Status report": what's wrong with your ship and you right now, a part and its state at a
time: "Shields: down. Hydrogen: low."

Each part and each state is one short recording, so a voice can say any mix of them. Parts
that are fine aren't mentioned. It only reads: what it returns is said and shown.
"""

from __future__ import annotations

from dataclasses import dataclass

from dudecmd.telemetry.situation import _enum, game_state

ALL_GOOD = "statusgood"
PARTS = {
    "parthull": "Hull",
    "partpower": "Power plant",
    "partshields": "Shields",
    "partthrusters": "Thrusters",
    "partweapons": "Weapons",
    "partcooling": "Cooling",
    "partlife": "Life support",
    "partquantum": "Quantum drive",
    "parthydrogen": "Hydrogen",
    "partqfuel": "Quantum fuel",
    "partdecoys": "Decoys",
    "partnoise": "Noise",
    "partdoors": "Doors",
    "partoxygen": "Oxygen",
    "partfood": "Food",
    "partwater": "Water",
}
STATES = {
    "isdamaged": "Damaged",
    "iscritical": "Critical",
    "isdown": "Down",
    "isoffline": "Offline",
    "isfault": "Fault",
    "islow": "Low",
    "isout": "Empty",
    "isopen": "Open",
}
STATUS_CLIPS = (ALL_GOOD, *PARTS, *STATES)
GOOD_TEXT = "All systems normal."
NO_GAME = "No reports from the game. Check Diagnostics › Game Link."
MOST = 6  # said and shown at once, the worst first

HULL_DAMAGED, HULL_CRITICAL = 0.95, 0.25
SHIELDS_DOWN = 0.01
LOW, CRITICAL = 0.25, 0.10
_WORST = ("iscritical", "isdown", "isout", "isoffline", "isfault", "isdamaged", "isopen", "islow")


@dataclass(frozen=True)
class Problem:
    part: str
    state: str
    level: float | None = None

    @property
    def text(self) -> str:
        much = "" if self.level is None else f" ({max(0, round(self.level * 100))}%)"
        return f"{PARTS[self.part]}: {STATES[self.state]}{much}"


def _level(out: list[Problem], part: str, level: float | None) -> None:
    if level is not None and level <= LOW:
        out.append(Problem(part, "iscritical" if level <= CRITICAL else "islow", level))


def _ship(frame, most: dict[str, int], steady: bool, out: list[Problem]) -> None:
    v = frame.vehicle.state
    landed = v.flight.state.is_landed
    if v.HasField("health") and v.health < HULL_DAMAGED:
        state = "iscritical" if v.health <= HULL_CRITICAL else "isdamaged"
        out.append(Problem("parthull", state, v.health))
    p = v.power
    if v.HasField("power") and not p.powerplants:
        out.append(Problem("partpower", "isoffline"))  # which is why the rest is off too
    else:
        travel = _enum(v.quantum_travel, "state", "QUANTUM_TRAVEL_STATE_")
        # Lights are red while a ship starts up, and the thrusters' around every quantum trip.
        thrusting = steady and not landed and travel in ("off", "idle", "unspecified")
        for light, part, powered, look in (
            ("pwr", "partpower", True, steady),
            ("thr", "partthrusters", p.engines or landed, thrusting),
            ("wpn", "partweapons", p.weapons, steady),
            ("cool", "partcooling", p.coolers, steady),
            ("qdrv", "partquantum", True, steady),
        ):
            if v.HasField("power") and not powered:
                out.append(Problem(part, "isoffline"))
            elif look and v.HasField("annunciators"):
                if _enum(v.annunciators, light, "ANNUNCIATOR_STATE_").startswith("major"):
                    out.append(Problem(part, "isfault"))
        if v.HasField("power") and not p.life_support:
            out.append(Problem("partlife", "isoffline"))
        if v.HasField("shields"):
            mode = v.master_mode
            nav = _enum(mode, "mode", "VEHICLE_MASTER_MODE_") == "navigation"
            if nav or (v.HasField("master_mode") and not mode.spooled):
                pass  # off in NAV, and on the way in or out of it
            elif v.HasField("power") and not p.shield_generators:
                out.append(Problem("partshields", "isoffline"))
            elif _enum(v.annunciators, "shld", "ANNUNCIATOR_STATE_") == "off":
                pass
            elif v.shields.level <= SHIELDS_DOWN:
                out.append(Problem("partshields", "isdown"))
            else:
                _level(out, "partshields", v.shields.level)
    i = v.flight.instruments
    _level(out, "parthydrogen", i.hydrogen_fuel or None)  # exactly zero: a ship without power
    if i.HasField("quantum_fuel"):
        _level(out, "partqfuel", i.quantum_fuel or None)
    for kind, part in (("decoy", "partdecoys"), ("noise", "partnoise")):
        left = pods(frame, kind)
        full = most.get(kind, 0)
        if left is None or not full:
            continue
        if left == 0:
            out.append(Problem(part, "isout"))
        elif left <= full * LOW:
            out.append(Problem(part, "islow", left / full))
    doors = v.HasField("doors") and _enum(v.doors, "open_state", "DOOR_OPEN_STATE_") == "opened"
    if doors and not landed:
        out.append(Problem("partdoors", "isopen"))


def pods(frame, kind: str) -> int | None:
    """Decoys or noise left in every pod, or None when the ship has none to report."""
    if not frame.HasField("weapons"):
        return None
    found = [
        c.amount
        for c in frame.weapons.countermeasures
        if _enum(c, "type", "COUNTERMEASURE_TYPE_") == kind
    ]
    return sum(found) if found else None


def report(frame, most: dict[str, int] | None = None, steady: bool = True) -> list[Problem] | None:
    """What's wrong, the worst first. None: the game isn't telling. most: the most decoys and
    noise this ship has been seen with. steady: it isn't starting up or just out of a jump, so
    its warning lights mean something (Callouts.steady)."""
    if frame is None or game_state(frame) != "in_game" or not frame.HasField("actor"):
        return None
    out: list[Problem] = []
    if frame.HasField("vehicle"):
        _ship(frame, most or {}, steady, out)
    vitals = frame.actor.vitals
    for part, g in (
        ("partoxygen", vitals.oxygen),
        ("partfood", vitals.hunger),
        ("partwater", vitals.thirst),
    ):
        _level(out, part, g.current / g.max if g.max > 0 else None)
    order = list(PARTS)
    return sorted(out, key=lambda p: (_WORST.index(p.state), order.index(p.part)))


def text(problems: list[Problem] | None) -> str:
    if problems is None:
        return NO_GAME
    lines = [p.text for p in problems[:MOST]]
    if len(problems) > MOST:
        lines.append(f"And {len(problems) - MOST} more")
    return "\n".join(lines) or GOOD_TEXT


def clips(problems: list[Problem] | None) -> list[tuple[str, ...]]:
    """What to say: (part, state) pairs, or the one line for all good."""
    if problems is None:
        return []
    return [(p.part, p.state) for p in problems[:MOST]] or [(ALL_GOOD,)]
