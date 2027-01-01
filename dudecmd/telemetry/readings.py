"""Everything the game reports, with a name and a unit, for Diagnostics › Show All Readings.

Every field in the game's telemetry has a row here (tests/test_readings.py checks the list
against the schema). One the game isn't giving right now is a dash, never a zero.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime

from dudecmd.telemetry import gauges, situation

DASH = "–"
HIDDEN = "Hidden"
NO_RADAR_M = 1e6  # what the game sends with no ground below is far past this
REAL_CLOCK_MS = 1e12  # below this the game's clock hasn't been set yet

Words = Callable[[object], str]


@dataclass(frozen=True)
class Reading:
    key: str
    name: str
    value: str
    tip: str = ""


@dataclass(frozen=True)
class Row:
    path: str
    name: str
    words: Words
    tip: str = ""
    private: bool = False


# -- how a value reads ------------------------------------------------------------------


def _number(unit: str = "", places: int = 0) -> Words:
    """With two places or more (gravity, air), a number that's tiny but not zero says so:
    0.00 would read as none at all."""
    least = 10.0**-places

    def words(x) -> str:
        if places >= 2 and 0 < x < least / 2:
            return f"Under {least:.{places}f}{unit}"
        return f"{round(x, places) + 0.0:,.{places}f}{unit}"  # + 0.0: never "-0"

    return words


def _percent(x) -> str:
    pct = x * 100
    if 0 < pct < 1:
        return "Under 1%"
    return f"{min(pct, 99) if pct < 100 else pct:.0f}%"


def _on(x) -> str:
    return "On" if x else "Off"


def _yes(x) -> str:
    return "Yes" if x else "No"


def _text(x) -> str:
    return str(x).strip() or DASH


def _distance(m) -> str:
    return f"{m / 1000:,.0f} km" if m >= 10_000 else f"{m:,.0f} m"


def _ground(m) -> str:
    return "No ground below" if m >= NO_RADAR_M else f"{m:,.0f} m"


def _when(ms) -> str:
    if ms < REAL_CLOCK_MS:
        return DASH
    try:
        return datetime.fromtimestamp(ms / 1000, UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
    except (OverflowError, OSError, ValueError):
        return DASH


def _setting(x) -> str:
    """One of the flight settings: on, off, or not something this ship lets you change."""
    return _on(x.active) + ("" if x.enabled else ", locked")


def _part(x) -> str:
    if x.max <= 0:
        return DASH
    return _percent(x.current / x.max)


def _name(x) -> str:
    return (x.display_name or x.id).strip() or DASH


def _named_id(x) -> str:
    return x.id.strip() or DASH


def _tidy(x) -> str:
    return situation.tidy(x) or DASH


def _axis(x) -> str:
    return f"{_percent(x.resistance)} resistance, {_percent(x.damping).lower()} damping"


SOBER = ("Sober", "Mildly intoxicated", "Intoxicated", "Overdosed")


def _sober(x) -> str:
    return SOBER[x] if 0 <= x < len(SOBER) else str(x)


LIGHTS = {
    "nominal": "Normal",
    "off": "Off",
    "minor_flashing": "Minor, flashing",
    "minor_on": "Minor",
    "major_flashing": "Major, flashing",
    "major_on": "Major",
}
WORDS = {"front_end": "Main menu", "in_game": "In the game", "scm": "SCM", "eva": "EVA"}

# -- the list ----------------------------------------------------------------------------

_A, _E, _V = "actor.state.", "actor.environment.", "actor.vitals."
_S = "vehicle.state."
_I, _F = _S + "flight.instruments.", _S + "flight.settings."
_Q, _L = _S + "quantum_travel.", _S + "annunciators."
_W, _D = "weapons.settings.", "game.debug."

_SEAT_G = "Your seat always has the ship's own 1 G, even in open space."
_SEA = "Until about 350 to 500 meters up, this is the height over sea level."

GROUPS: tuple[tuple[str, tuple[Row, ...]], ...] = (
    (
        "Surroundings",
        (
            Row(_V + "gravity", "Gravity on You", _number(" G", 2), _SEAT_G),
            Row(
                _V + "pressure",
                "Air Pressure Around You",
                _number(" atm", 3),
                "Inside a ship, this is the ship's own air.",
            ),
            Row(_I + "atmospheric_density", "Air Density Outside the Ship", _number(" kg/m³", 3)),
            Row(_E + "breathable_atmosphere", "Breathable Air", _yes),
            Row(_E + "external_temperature", "Outside Temperature", _number(" °C", 1)),
            Row(_E + "ambient_radiation_rate", "Radiation", _number("", 2)),
            Row(_A + "location.hierarchy", "Location", lambda x: " › ".join(map(_name, x)) or DASH),
            Row(
                _A + "location.hierarchy",
                "Location ID",
                lambda x: " › ".join(map(_named_id, x)) or DASH,
            ),
            Row(_A + "location.jurisdiction", "Jurisdiction", _name),
            Row(_A + "location.jurisdiction", "Jurisdiction ID", _named_id),
            Row(_A + "location.armistice_zone", "Armistice Zone", _yes),
        ),
    ),
    (
        "You",
        (
            Row(_A + "player_name", "Player Name", _text, private=True),
            Row(_A + "uec_balance", "Balance", lambda x: f"{x:,} aUEC", private=True),
            Row(_V + "health", "Health", _part),
            Row(_V + "oxygen", "Oxygen", _part),
            Row(_V + "hunger", "Food", _part),
            Row(_V + "thirst", "Water", _part),
            Row(
                _V + "body_temperature", "Body Temperature", lambda x: _number(" °C", 1)(x.current)
            ),
            Row(_V + "heart_rate", "Heart Rate", _number(" bpm")),
            Row(_V + "intoxication_level", "Intoxication", _sober),
            Row(_A + "crime_stat", "CrimeStat", str),
            Row(_A + "locomotion", "Moving", _text),
            Row(_A + "seat_name", "Seat", _tidy),
            Row(_A + "crew_role", "Crew Role", _text),
            Row(_A + "operator_mode", "Seat Mode", _text),
        ),
    ),
    (
        "Flight",
        (
            Row(_I + "speed", "Speed", _number(" m/s")),
            Row(
                _I + "vertical_speed_indicator",
                "Climb",
                _number(" m/s"),
                "Negative while you're going down.",
            ),
            Row(_I + "altitude", "Altitude Above Sea Level", _distance, "Only near a planet."),
            Row(_I + "radar_altitude", "Height Above Ground", _ground, _SEA),
            Row(_I + "heading", "Heading", _number("°")),
            Row(_I + "g_meter", "G-Force", lambda x: _number(" G", 1)(x.current)),
            Row(_I + "g_meter", "Highest G-Force", lambda x: _number(" G", 1)(x.max)),
            Row(_S + "flight.state.is_landed", "Landed", _yes),
            Row(_S + "flight.state.gear", "Landing Gear", _text),
            Row(_S + "flight.state.vtol", "VTOL", _text),
            Row(_S + "flight.state.transformation", "Transformation", _text),
            Row(_S + "master_mode.mode", "Master Mode", _text),
            Row(_S + "master_mode.spooled", "Master Mode Ready", _yes),
            Row(_I + "boost.engaged", "Boost", _on),
            Row(_I + "boost.output", "Boost Output", _percent),
            Row(_I + "boost.reserves", "Boost Left", _percent),
            Row(_I + "boost.critical", "Boost Critical", _yes),
        ),
    ),
    (
        "Ship",
        (
            Row(_S + "name", "Name", _text),
            Row(_S + "manufacturer", "Manufacturer", _text),
            Row(_S + "class_name", "Class Name", _text),
            Row(_S + "type", "Type", _text),
            Row(_S + "health", "Hull", _percent),
            Row(_S + "shields.level", "Shields", _percent),
            Row(
                _S + "shields.faces",
                "Shield Faces",
                lambda x: ", ".join(map(_percent, x)) or DASH,
                "Front, back, left, right.",
            ),
            Row(_I + "hydrogen_fuel", "Hydrogen Fuel", _percent),
            Row(_I + "quantum_fuel", "Quantum Fuel", _percent),
            Row(_S + "lights_enabled", "Lights", _on),
            Row(_S + "doors.open_state", "Doors", _text),
            Row(_S + "doors.lock_state", "Door Locks", _text),
        ),
    ),
    (
        "Quantum Travel",
        (
            Row(_Q + "state", "Quantum Drive", _text),
            Row(_Q + "destination", "Destination", _name),
            Row(_Q + "destination", "Destination ID", _named_id),
            Row(_Q + "eta_seconds", "Time Left", gauges.clock),
            Row(_Q + "remaining_distance_m", "Distance Left", _distance),
            Row(_Q + "spool_ratio", "Spool", _percent),
            Row(_Q + "calibration_ratio", "Calibration", _percent),
        ),
    ),
    (
        "Power",
        tuple(
            Row(_S + "power." + f, name, _on)
            for f, name in (
                ("powerplants", "Power Plants"),
                ("engines", "Engines"),
                ("weapons", "Weapons"),
                ("coolers", "Coolers"),
                ("life_support", "Life Support"),
                ("gravity_generators", "Gravity Generators"),
                ("sensors", "Sensors"),
                ("shield_generators", "Shield Generators"),
                ("shield_emitters", "Shield Emitters"),
            )
        ),
    ),
    (
        "Warning Lights",
        tuple(
            Row(_L + f, name, _text)
            for f, name in (
                ("pwr", "Power"),
                ("wpn", "Weapons"),
                ("thr", "Thrusters"),
                ("shld", "Shields"),
                ("cool", "Cooling"),
                ("qdrv", "Quantum Drive"),
                ("radr", "Radar"),
                ("prox", "Proximity"),
                ("hit", "Hit"),
                ("misl", "Missile"),
            )
        ),
    ),
    (
        "Flight Settings",
        tuple(
            Row(_F + f, name, _setting, "Locked: not one you can change in this ship right now.")
            for f, name in (
                ("ifcs_coupled", "Coupled"),
                ("ifcs_esp", "Enhanced Stick Precision"),
                ("ifcs_gravity_compensation", "Gravity Compensation"),
                ("ifcs_wind_compensation", "Wind Compensation"),
                ("ifcs_g_safe", "G-Safe"),
                ("ifcs_cruise_mode", "Cruise Control"),
                ("ifcs_speed_limiter", "Speed Limiter"),
                ("ifcs_proximity_assist", "Proximity Assist"),
                ("ifcs_proximity_assist_landing", "Proximity Assist When Landing"),
                ("ifcs_stability", "Stability Assist"),
                ("ifcs_command_behaviour", "Hold Attitude"),
                ("ifcs_core", "Flight Computer"),
            )
        )
        + tuple(
            Row(_F + f, name, _on)
            for f, name in (
                ("ifcs_spacebreak_enables_boost", "Space Brake Uses Boost"),
                ("ifcs_g_safe_disabled_by_boost", "Boost Turns Off G-Safe"),
                ("advanced_hud_enabled_scm", "Advanced HUD in SCM"),
                ("advanced_hud_enabled_nav", "Advanced HUD in NAV"),
                ("advanced_hud_labels", "Advanced HUD Labels"),
                ("course_prediction", "Course Prediction"),
                ("flight_light_amplification", "Night Vision"),
            )
        ),
    ),
    (
        "Weapons",
        (
            Row("weapons.preset_name", "Weapon Group", _text),
            Row("weapons.preset_index", "Weapon Group Number", lambda x: str(x + 1)),
            Row(_W + "gimbals_locked", "Gimbals Locked", _yes),
            Row(_W + "staggered_fire", "Staggered Fire", _on),
            Row(_W + "fallback_convergence_distance", "Fallback Convergence", _on),
            Row(_W + "precision_lines", "Precision Lines", _on),
            Row(_W + "magnified_ui", "Magnified View", _on),
            Row(_W + "use_lag_pips", "Lag Pips", _on),
            Row(_W + "use_single_pips", "Single Pip", _on),
            Row(_W + "use_fading_pips", "Fading Pips", _on),
            Row("turret.light_amplification", "Turret Night Vision", _on),
        ),
    ),
    (
        "Contract",
        (
            Row("contract.title", "Title", _text),
            Row("contract.giver_name", "From", _text),
            Row("contract.current_objective.text", "Objective", _text),
            Row("contract.objectives_completed", "Objectives Done", str),
            Row("contract.objectives_total", "Objectives in All", str),
            Row("contract.ends_at_unix_ms", "Ends", _when),
            Row("contract.contract_id", "Contract ID", _text),
            Row(_A + "tracked_contract.revision", "Times Updated", str),
        ),
    ),
    (
        "Stick Feedback",
        (
            Row("force_feedback.angular.x", "Pitch", _axis),
            Row("force_feedback.angular.y", "Roll", _axis),
            Row("force_feedback.angular.z", "Yaw", _axis),
            Row("force_feedback.linear.x", "Strafe Sideways", _axis),
            Row("force_feedback.linear.y", "Throttle", _axis),
            Row("force_feedback.linear.z", "Strafe Up and Down", _axis),
            Row("force_feedback.gunfire", "Gunfire", _percent),
            Row("force_feedback.stick_shaker", "Stick Shaker", _percent),
        ),
    ),
    (
        "Game",
        (
            Row("game.state", "Game", _text),
            Row("game.menu_open", "Pause Menu", lambda x: "Open" if x else "Closed"),
            Row("game.game_mode", "Mode", _text),
            Row("header.game_time_unix_ms", "Server Clock", _when),
            Row(_D + "universe_time_unix_ms", "Universe Clock", _when),
            Row("header.sequence", "Report Number", lambda x: f"{x:,}"),
        ),
    ),
    (
        "Performance",
        (
            Row(_D + "fps", "Frame Rate", _number(" fps")),
            Row(_D + "frame_time_ms", "Frame Time", _number(" ms", 1)),
            Row(_D + "main_thread_ms", "Main Thread", _number(" ms", 1)),
            Row(_D + "render_thread_ms", "Render Thread", _number(" ms", 1)),
            Row(_D + "gpu_ms", "Graphics Card", _number(" ms", 1)),
            Row(_D + "vram.used_mb", "Video Memory Used", _number(" MB")),
            Row(_D + "vram.budget_mb", "Video Memory Available", _number(" MB")),
            Row(_D + "network.ping_ms", "Ping", _number(" ms")),
            Row(_D + "network.packet_loss_percent", "Packets Lost", _number("%", 1)),
            Row(
                _D + "network.bits_per_second_in",
                "Download",
                lambda x: _number(" kbit/s")(x / 1000),
            ),
            Row(
                _D + "network.bits_per_second_out", "Upload", lambda x: _number(" kbit/s")(x / 1000)
            ),
            Row(_D + "server.fps", "Server Frame Rate", _number(" fps")),
            Row(_D + "server.min_frame_time_ms", "Fastest Server Frame", _number(" ms", 1)),
            Row(_D + "server.max_frame_time_ms", "Slowest Server Frame", _number(" ms", 1)),
            Row(_D + "server.hitch_count", "Server Hitches", _number()),
            Row(_D + "shard_name", "Shard", _text),
            Row(_D + "shard_id", "Shard ID", _text),
        ),
    ),
)
# Lists, read below rather than through a Row. Events come from the client: each is in one
# frame only.
BY_HAND = ("weapons.weapons", "weapons.countermeasures", "events")


def _find(msg, path: str):
    """(the message a field is in, the field, its value), or None when the game left it out."""
    parts = path.split(".")
    for i, part in enumerate(parts):
        f = msg.DESCRIPTOR.fields_by_name[part]
        if f.has_presence and not msg.HasField(part):
            return None
        value = getattr(msg, part)
        if i == len(parts) - 1:
            return msg, f, value
        msg = value
    return None


def _words(row: Row, frame, contract) -> str:
    path, root = row.path, frame
    if path.startswith("contract."):
        root, path = contract, path.removeprefix("contract.")
    found = _find(root, path) if root is not None else None
    if found is None:
        return DASH
    msg, f, value = found
    if f.enum_type is not None:
        none = f.enum_type.values_by_number[0].name
        word = situation._enum(msg, f.name, none.removesuffix("UNSPECIFIED"))
        if word in ("unspecified", "unknown"):
            return DASH
        if f.enum_type.name == "AnnunciatorState":
            return LIGHTS.get(word, word)
        return WORDS.get(word, word.replace("_", " ").capitalize())
    return row.words(value)


def falling(frame) -> str:
    """Whether stepping out would be a fall, in full. Only says zero G when it's certain."""
    g = gauges.read("gravity", frame)
    return {
        "Gravity": "You'd fall if you stepped out",
        "Unsure": "Unsure: the game doesn't say enough here",
    }.get(g.value, g.value)


def _lists(frame) -> dict[str, list[Reading]]:
    guns, pods = [], []
    if frame is not None and frame.HasField("weapons"):
        for n, w in enumerate(frame.weapons.weapons, 1):
            state = ["Ready" if w.ready_to_fire else "Not ready"]
            if not w.is_powered:
                state.append("no power")
            if not w.contained_in_preset:
                state.append("not in this group")
            guns.append(
                Reading(f"weapon{n}", f"Weapon {n}", f"{_tidy(w.name)}: {', '.join(state)}")
            )
        for n, c in enumerate(frame.weapons.countermeasures, 1):
            kind = situation._enum(c, "type", "COUNTERMEASURE_TYPE_")
            name = {"decoy": "Decoys", "noise": "Noise"}.get(kind, "Countermeasures")
            pods.append(Reading(f"pod{n}", f"{name}, Pod {n}", str(c.amount)))
    return {"Weapons": pods + guns}


def readings(
    frame, contract=None, event: str = "", show_private: bool = False
) -> Iterator[tuple[str, list[Reading]]]:
    """(group, its readings) for everything the game can report."""
    extra = _lists(frame)
    for group, rows in GROUPS:
        out = []
        if group == "Surroundings":
            out.append(
                Reading(
                    "falling",
                    "Gravity Outside the Ship",
                    falling(frame),
                    "Worked out by NOVA. It says Zero G only when the game leaves no doubt.",
                )
            )
        for r in rows:
            value = DASH if frame is None else _words(r, frame, contract)
            if r.private and not show_private and value != DASH:
                value = HIDDEN
            out.append(Reading(f"{r.path}/{r.name}", r.name, value, r.tip))
        if group == "Game":
            out.append(Reading("event", "Last Event", event or DASH))
        yield group, out + extra.get(group, [])
