"""What a telemetry frame says, in the words NOVA uses.

summary() gives the short lines Diagnostics shows. states() gives each on/off the game
reports, by a stable name, for keys and voice replies that show the current state. Both
only read: what they return changes what's shown, never what's pressed.
"""

from __future__ import annotations

import time
from dataclasses import dataclass


def _enum(msg, field: str, prefix: str) -> str:
    """An enum field's value as a word: VEHICLE_MASTER_MODE_SCM -> 'scm'."""
    desc = msg.DESCRIPTOR.fields_by_name[field].enum_type
    value = desc.values_by_number.get(getattr(msg, field))
    if value is None:  # newer than the list NOVA has
        return "unknown"
    return value.name.removeprefix(prefix).lower()


def tidy(name: str) -> str:
    """ "RSI_Perseus_Pilot_990900679575" without the number the game adds, and with spaces
    so it can wrap."""
    head, _, tail = name.rpartition("_")
    text = head if head and tail.isdigit() and len(tail) > 6 else name
    return text.replace("_", " ").strip()


def place(frame) -> str:
    """'Stanton › Hurston › Lorville', or ''."""
    if not frame.HasField("actor") or not frame.actor.state.HasField("location"):
        return ""
    return " › ".join(n.display_name or n.id for n in frame.actor.state.location.hierarchy)


def game_state(frame) -> str:
    """front_end, loading, in_game, or unspecified."""
    return _enum(frame.game, "state", "GAME_STATE_")


def quantum_traveling(frame) -> bool:
    """The ship is in quantum travel right now."""
    if not frame.HasField("vehicle") or not frame.vehicle.state.HasField("quantum_travel"):
        return False
    return _enum(frame.vehicle.state.quantum_travel, "state", "QUANTUM_TRAVEL_STATE_") == (
        "traveling"
    )


def summary(frame) -> list[tuple[str, str]]:
    """(name, value) lines for Diagnostics. The player's handle and balance are left out."""
    if frame is None:
        return []
    rows: list[tuple[str, str]] = []
    g = frame.game
    words = {"front_end": "Main menu", "loading": "Loading", "in_game": "In the game"}
    state = words.get(game_state(frame), "Unknown")
    rows.append(("Game", state + (", pause menu open" if g.menu_open else "")))
    if g.game_mode:
        rows.append(("Mode", g.game_mode))
    if frame.HasField("actor"):
        a = frame.actor.state
        where = place(frame)
        if where:
            law = ""
            if a.location.HasField("jurisdiction"):
                j = a.location.jurisdiction
                law = f" ({j.display_name or j.id})"
            rows.append(("Location", where + law))
        moving = _enum(a, "locomotion", "ACTOR_LOCOMOTION_STATE_")
        on = {"on_foot": "On foot", "eva": "EVA", "seated": "Seated"}.get(moving, "")
        if moving == "seated":
            role = _enum(a, "crew_role", "ACTOR_CREW_ROLE_")
            seat = tidy(a.seat_name) or role.title()
            on = f"Seated: {seat}"
            if a.HasField("operator_mode"):
                mode = _enum(a, "operator_mode", "ACTOR_OPERATOR_MODE_").replace("_", " ")
                on += f", {mode} mode"
        if on:
            rows.append(("Player", on))
        if a.HasField("tracked_contract") and a.tracked_contract.HasField("details"):
            rows.append(("Contract", a.tracked_contract.details.title))
    if frame.HasField("vehicle"):
        v = frame.vehicle.state
        rows.append(("Vehicle", v.name or v.class_name))
        if v.HasField("quantum_travel"):
            q = _enum(v.quantum_travel, "state", "QUANTUM_TRAVEL_STATE_")
            rows.append(("Quantum", q.replace("_", " ").capitalize()))
    if g.HasField("debug"):
        d = g.debug
        perf = f"{d.fps:.0f} fps"
        if d.HasField("network"):
            perf += f", {d.network.ping_ms:.0f} ms ping"
        rows.append(("Performance", perf))
    return rows


# Every on/off state the stream reports, by the name NOVA keys use. Where the game
# has a toggle action for it, the toggle's action name is noted in roadmap §3.

_POWER = (
    "powerplants",
    "engines",
    "weapons",
    "coolers",
    "life_support",
    "gravity_generators",
    "sensors",
    "shield_generators",
    "shield_emitters",
)
_FLIGHT = {
    "coupled": "ifcs_coupled",
    "esp": "ifcs_esp",
    "gravity_compensation": "ifcs_gravity_compensation",
    "g_safe": "ifcs_g_safe",
    "cruise": "ifcs_cruise_mode",
    "speed_limiter": "ifcs_speed_limiter",
    "proximity_assist": "ifcs_proximity_assist",
    "proximity_assist_landing": "ifcs_proximity_assist_landing",
    "stability": "ifcs_stability",
    "wind_compensation": "ifcs_wind_compensation",
    "command_behaviour": "ifcs_command_behaviour",
}
_FLIGHT_FLAGS = {
    "advanced_hud_scm": "advanced_hud_enabled_scm",
    "advanced_hud_nav": "advanced_hud_enabled_nav",
    "advanced_hud_labels": "advanced_hud_labels",
    "course_prediction": "course_prediction",
    "night_vision": "flight_light_amplification",
}
_WEAPONS = (
    "gimbals_locked",
    "staggered_fire",
    "magnified_ui",
    "precision_lines",
    "fallback_convergence_distance",
    "use_lag_pips",
    "use_single_pips",
    "use_fading_pips",
)


def states(frame) -> dict[str, bool]:
    """name -> on, for what this frame reports. A name that's missing isn't known right now
    (not in a ship, or the ship hasn't got it): show it as unknown, not off."""
    out: dict[str, bool] = {}
    if frame is None:
        return out
    if frame.HasField("vehicle"):
        v = frame.vehicle.state
        out["lights"] = v.lights_enabled
        if v.HasField("power"):
            for name in _POWER:
                out[f"power_{name}"] = getattr(v.power, name)
        if v.HasField("doors"):
            out["doors_open"] = v.doors.open_state == v.doors.DOOR_OPEN_STATE_OPENED
            out["doors_locked"] = v.doors.lock_state == v.doors.DOOR_LOCK_STATE_LOCKED
        if v.HasField("master_mode"):
            mode = _enum(v.master_mode, "mode", "VEHICLE_MASTER_MODE_")
            for m in ("navigation", "scm", "stealth"):
                out[f"mode_{m}"] = mode == m
        if v.HasField("flight"):
            st, se = v.flight.state, v.flight.settings
            out["landed"] = st.is_landed
            for name, field in (("gear", "gear"), ("vtol", "vtol")):
                if st.HasField(field):
                    dep = _enum(st, field, "VEHICLE_COMPONENT_DEPLOYMENT_STATE_")
                    if dep in ("deployed", "retracted"):
                        out[f"{name}_down" if name == "gear" else name] = dep == "deployed"
            for name, field in _FLIGHT.items():
                av = getattr(se, field)
                if av.enabled:
                    out[name] = av.active
            for name, field in _FLIGHT_FLAGS.items():
                out[name] = getattr(se, field)
            out["boost"] = v.flight.instruments.boost.engaged
        if v.HasField("quantum_travel"):
            q = _enum(v.quantum_travel, "state", "QUANTUM_TRAVEL_STATE_")
            out["quantum_on"] = q != "off"
            out["quantum_spooling"] = q == "aligning"
            out["quantum_traveling"] = q == "traveling"
    if frame.HasField("weapons"):
        w = frame.weapons.settings
        for name in _WEAPONS:
            out[name] = getattr(w, name)
    if frame.HasField("turret"):
        out["turret_night_vision"] = frame.turret.light_amplification
    if frame.HasField("actor"):
        a = frame.actor.state
        if a.HasField("location"):
            out["armistice"] = a.location.armistice_zone
    out["menu_open"] = frame.game.menu_open
    return out


# What the rest of the app reads: the few facts features act on, or None when the game
# isn't telling right now (Game Link off, the game closed or loading, an old frame). A
# feature gets None and carries on its own way (the game's log, the screen).


def system_name(node) -> str:
    """The game says "Pyro System" (id "PyroSolarSystem"); UEX and the rest of the app say
    "Pyro"."""
    name = (node.display_name or "").strip()
    if name.lower().endswith(" system"):
        return name[: -len(" system")].strip()
    if name:
        return name
    ident = node.id or ""
    for tail in ("SolarSystem", "System"):
        if ident.endswith(tail) and len(ident) > len(tail):
            return ident[: -len(tail)]
    return ident


@dataclass(frozen=True)
class Live:
    # Seated in scanning mode: a mining scan can be on screen. None when you're seated but
    # the game doesn't say in which mode.
    scanning: bool | None
    armistice: bool | None  # None while the location isn't known
    system: str  # star system as UEX names it ("Stanton", not the game's "Stanton System")
    place: str  # the whole location, "Stanton › Hurston › Lorville", or ""
    menu_open: bool


def fresh(link, now: float | None = None):
    """The newest frame while the game is telling, whatever it's doing (menu, loading, in
    the game), or None."""
    from dudecmd.telemetry import client

    if link is None or link.status != client.CONNECTED or link.frame is None:
        return None
    now = time.monotonic() if now is None else now
    if now - link.last_frame_at > client.STALE_S:
        return None
    return link.frame


def live(link, now: float | None = None) -> Live | None:
    f = fresh(link, now)
    if f is None:
        return None
    if game_state(f) != "in_game" or not f.HasField("actor"):
        return None
    a = f.actor.state
    scanning: bool | None = False
    if _enum(a, "locomotion", "ACTOR_LOCOMOTION_STATE_") == "seated":
        mode = _enum(a, "operator_mode", "ACTOR_OPERATOR_MODE_")
        told = a.HasField("operator_mode") and mode not in ("unspecified", "unknown")
        scanning = mode == "scanning" if told else None
    known = a.HasField("location") and len(a.location.hierarchy) > 0
    system = ""
    if known:
        system = system_name(a.location.hierarchy[0])
    return Live(
        scanning=scanning,
        armistice=a.location.armistice_zone if known else None,
        system=system,
        place=place(f),
        menu_open=f.game.menu_open,
    )
