"""Short phrase suggestions that stay true to the in-game label. One or two words is best.

* A toggle gets its plain name and "toggle <name>": "Port Lock Toggle All" -> "ports",
  "toggle ports". It never gets "on" or "off"; those are only suggested for actions that
  really are On or Off ("Set Shields Power On" -> "shields on").
* A one-way action is said the way it reads: "Open All Doors" -> "open doors",
  "Shields - Set to Max (Hold)" -> "shields max".
* Filler is dropped ("set to", "all", "(Tap)", "(Long Press)"); the label's own words and
  order are kept otherwise. Common actions whose labels read badly as speech have
  hand-picked phrases.
"""

from __future__ import annotations

import re

# action name (after the "/") -> suggestions, best first
CURATED: dict[str, list[str]] = {
    # power: toggles get the bare name, explicit on/off actions get on/off
    "v_power_toggle": ["power", "toggle power"],
    "v_power_set_on": ["power on"],
    "v_power_set_off": ["power off"],
    "v_power_toggle_shields": ["shields", "toggle shields"],
    "v_power_set_shields_on": ["shields on"],
    "v_power_set_shields_off": ["shields off"],
    "v_power_toggle_weapons": ["weapons", "toggle weapons"],
    "v_power_set_weapons_on": ["weapons on"],
    "v_power_set_weapons_off": ["weapons off"],
    "v_power_toggle_thrusters": ["thrusters", "toggle thrusters"],
    "v_power_set_thrusters_on": ["thrusters on"],
    "v_power_set_thrusters_off": ["thrusters off"],
    # ship systems
    "v_toggle_landing_system": ["landing gear", "toggle landing gear"],
    "v_deploy_landing_system": ["deploy gear"],
    "v_retract_landing_system": ["retract gear"],
    "v_flightready": ["flight ready", "systems ready"],
    "v_toggle_qdrive_engagement": ["engage quantum", "quantum drive"],
    "v_toggle_all_doors": ["doors", "toggle doors"],
    "v_open_all_doors": ["open doors"],
    "v_close_all_doors": ["close doors"],
    "v_toggle_all_doorlocks": ["door locks", "toggle door locks"],
    "v_lock_all_doors": ["lock doors"],
    "v_unlock_all_doors": ["unlock doors"],
    "v_toggle_all_portlocks": ["ports", "toggle ports"],
    "v_lock_all_ports": ["lock ports"],
    "v_unlock_all_ports": ["unlock ports"],
    "v_lights": ["headlights", "toggle headlights"],
    "v_lights_on": ["headlights on"],
    "v_lights_off": ["headlights off"],
    "v_starmap": ["map"],
    "v_ifcs_throttle_swap_mode": ["cruise mode", "toggle cruise"],
    "v_ifcs_vector_decoupling_toggle": ["decoupled mode", "toggle decoupled"],
    "v_ifcs_speed_limiter_toggle": ["speed limiter", "toggle speed limiter"],
    "v_ifcs_gravity_compensation_toggle": ["gravity compensation"],
    "v_ifcs_wind_compensation_toggle": ["wind compensation"],
    "v_vtol_toggle": ["vtol", "toggle vtol"],
    "v_master_mode_set_nav": ["nav mode", "quantum mode"],
    "v_master_mode_set_scm": ["scm mode", "combat mode"],
    "v_master_mode_cycle_long": ["master mode"],
    "v_toggle_jump_request": ["request jump"],
    "v_toggle_docking_request": ["request docking", "initiate docking", "undock"],
    "v_atc_request": ["request landing", "request hangar"],
    "v_atc_loading_area_request": ["request cargo", "request loading"],
    "v_power_throttle_max": ["throttle max"],
    "v_power_throttle_min": ["throttle min"],
    "v_power_throttle_up": ["throttle up"],
    "v_power_throttle_down": ["throttle down"],
    "v_space_brake": ["space brake"],
    "v_weapon_gimbals_state_toggle": ["gimbals", "toggle gimbals"],
    "v_weapon_staggered_fire_toggle": ["staggered fire", "toggle staggered fire"],
    "v_weapon_pip_toggle_lead_lag": ["lead lag", "toggle lead lag"],
    "v_ads_toggle": ["precision targeting", "precision mode"],
    "v_ads_cycle_tracking": ["camera tracking"],
    "v_ads_stable_max_zoom_hold": ["max zoom"],
    "v_auto_targeting_toggle_short": ["auto targeting", "toggle auto targeting"],
    "v_look_ahead_enable": ["look ahead", "toggle look ahead"],
    "v_toggle_yaw_roll_swap": ["swap yaw roll"],
    "v_lock_rotation": ["lock rotation"],
    "v_toggle_mining_laser_fire": ["mining laser", "fire mining laser"],
    "v_toggle_mining_laser_type": ["switch mining laser"],
    "v_weapon_countermeasure_decoy_launch": ["launch decoys", "flares"],
    "v_weapon_countermeasure_decoy_burst_increase": ["more decoys"],
    "v_weapon_countermeasure_decoy_burst_decrease": ["fewer decoys"],
    "v_weapon_countermeasure_noise_launch": ["launch noise", "deploy noise"],
    "v_weapon_toggle_launch_missile": ["launch missiles", "fire missiles"],
    "v_invoke_ping": ["ping"],
    "v_scanning_trigger_scan": ["scan"],
    "v_jettison_volatile_cargo": ["jettison cargo"],
    "v_self_destruct": ["self destruct"],
    "v_eject": ["eject"],
    "v_emergency_exit": ["emergency exit"],
    "v_engineering_assignment_reset": ["reset power", "balance power"],
    "v_shield_reset_level": ["reset shields"],
    "v_shield_raise_level_forward": ["shields front"],
    "v_shield_raise_level_back": ["shields back"],
    "v_shield_raise_level_left": ["shields left"],
    "v_shield_raise_level_right": ["shields right"],
    # targeting
    "v_target_cycle_all_fwd": ["next target"],
    "v_target_cycle_all_back": ["previous target"],
    "v_target_cycle_all_reset": ["closest target"],
    "v_target_cycle_hostile_fwd": ["next hostile"],
    "v_target_cycle_hostile_back": ["previous hostile"],
    "v_target_cycle_hostile_reset": ["closest hostile"],
    "v_target_cycle_attacker_fwd": ["next attacker"],
    "v_target_cycle_attacker_back": ["previous attacker"],
    "v_target_cycle_attacker_reset": ["closest attacker"],
    "v_target_cycle_friendly_fwd": ["next friendly"],
    "v_target_cycle_friendly_back": ["previous friendly"],
    "v_target_cycle_friendly_reset": ["closest friendly"],
    "v_target_cycle_in_view_fwd": ["next in view"],
    "v_target_cycle_in_view_reset": ["target reticle"],
    "v_target_cycle_subitem_fwd": ["next subtarget"],
    "v_target_cycle_subitem_back": ["previous subtarget"],
    "v_target_cycle_subitem_reset": ["main target"],
    "v_target_under_reticle": ["lock reticle"],
    "v_target_unlock": ["unlock target"],
    "v_target_remove_all_pins": ["clear pins"],
    "v_target_hail": ["hail target"],
    # MFD pages and screens (people say "screen" more than "MFD")
    "v_mfd_select_view_comms_short": ["comms page", "communications"],
    "v_mfd_select_view_diagnostics_short": ["diagnostics", "diagnostics page"],
    "v_mfd_select_view_ifcs_short": ["flight page", "flight controls page"],
    "v_mfd_select_view_resource_network_short": ["power page", "resource network"],
    "v_mfd_select_view_scanning_short": ["scan page", "scanning page"],
    "v_mfd_select_view_self_status_short": ["self status", "status page"],
    "v_mfd_select_view_target_status_short": ["target status", "target page"],
    "v_mfd_select_view_configuration_short": ["config page", "configuration"],
    "v_mfd_interact_cycle_forwards_short": ["next page"],
    "v_mfd_interact_cycle_backwards_short": ["previous page", "page back"],
    "v_mfd_movement_up_short": ["screen up"],
    "v_mfd_movement_down_short": ["screen down"],
    "v_mfd_movement_left_short": ["screen left"],
    "v_mfd_movement_right_short": ["screen right"],
    "pc_screen_focus_left": ["focus screen left"],
    "pc_screen_focus_right": ["focus screen right"],
    "pc_screen_focus_up": ["focus screen up"],
    "pc_screen_focus_down": ["focus screen down"],
    "v_mfd_quick_action_repair_all": ["repair all", "repair ship"],
    # operator modes: people say "mining mode", not "mining operator mode"
    "v_set_mining_mode": ["mining mode"],
    "v_set_salvage_mode": ["salvage mode"],
    "v_set_refuel_mode": ["refueling mode", "refuel mode"],
    "v_set_scan_mode": ["scanning mode", "scan mode"],
    "v_set_quantum_mode": ["quantum operator", "quantum targeting"],
    "v_set_missile_mode": ["missile mode"],
    "v_set_guns_mode": ["gun mode", "guns mode"],
    "v_set_flight_mode": ["flight mode"],
    "v_toggle_mining_mode": ["toggle mining mode"],
    "v_toggle_salvage_mode": ["toggle salvage mode"],
    "v_toggle_refuel_mode": ["toggle refueling"],
    "v_toggle_scan_mode": ["toggle scanning"],
    "v_toggle_quantum_mode": ["toggle quantum targeting"],
    "v_cycle_industrial_mode": ["industrial mode", "cycle industrial"],
    "v_operator_mode_cycle_forward": ["next mode"],
    "v_operator_mode_cycle_back": ["previous mode"],
    "v_light_amplification_toggle": ["light amp", "night vision"],
    # power triangle: what people call out in a fight
    "v_engineering_assignment_shields_max": ["max shields", "shields max"],
    "v_engineering_assignment_shields_min": ["low shields", "shields min"],
    "v_engineering_assignment_shields_increase": ["more shields", "shields up"],
    "v_engineering_assignment_shields_decrease": ["less shields", "shields down"],
    "v_engineering_assignment_weapons_max": ["max weapons", "weapons max"],
    "v_engineering_assignment_weapons_min": ["low weapons", "weapons min"],
    "v_engineering_assignment_weapons_increase": ["more weapons", "weapons up"],
    "v_engineering_assignment_weapons_decrease": ["less weapons", "weapons down"],
    "v_engineering_assignment_engine_max": ["max engines", "engines max"],
    "v_engineering_assignment_engine_min": ["low engines", "engines min"],
    "v_engineering_assignment_engine_increase": ["more engines", "engines up"],
    "v_engineering_assignment_engine_decrease": ["less engines", "engines down"],
    "v_cooler_throttle_up": ["more cooling", "coolers up"],
    "v_cooler_throttle_down": ["less cooling", "coolers down"],
    # turrets
    "turret_remote_exit": ["exit turret"],
    "turret_remote_cycle_next": ["next turret"],
    "turret_remote_cycle_prev": ["previous turret"],
    "turret_recenter": ["recenter turret", "center turret"],
    "turret_gyromode": ["gyro", "turret gyro"],
    "turret_esp_toggle": ["esp", "toggle esp"],
    "turret_change_position": ["change turret position", "switch turret seat"],
    # flight extras
    "v_view_cycle_fwd": ["change view", "cycle view"],
    "v_view_mode": ["orbit mode"],
    "v_dock_toggle_view": ["docking camera"],
    "v_ifcs_reset_gmeter_max": ["reset g meter"],
    "v_accel_range_increment": ["acceleration up"],
    "v_accel_range_decrement": ["acceleration down"],
    "v_inc_scan_focus_level": ["widen scan"],
    "v_dec_scan_focus_level": ["narrow scan"],
    "v_increase_mining_throttle": ["laser power up", "more laser power"],
    "v_decrease_mining_throttle": ["laser power down", "less laser power"],
    "v_weapon_preset_attack": ["fire preset"],
    "v_weapon_aim_type_cycle": ["aim mode", "cycle aim mode"],
    "v_weapon_bombing_toggle_desired_impact_point": ["impact point"],
    "v_hud_open_scoreboard": ["scoreboard"],
    "tractor_beam_vehicle_increase_distance": ["tractor beam out"],
    "tractor_beam_vehicle_decrease_distance": ["tractor beam in"],
    "tractor_beam_increase_distance": ["tractor out", "push it away"],
    "tractor_beam_decrease_distance": ["tractor in", "pull it closer"],
    # salvage
    "v_salvage_focus_all_heads": ["focus all heads"],
    "v_salvage_focus_left": ["focus left head"],
    "v_salvage_focus_right": ["focus right head"],
    "v_salvage_focus_fracture": ["fracture tool"],
    "v_salvage_focus_disintegrate": ["disintegration tool"],
    "v_salvage_toggle_gimbal_mode": ["salvage gimbal"],
    "v_salvage_reset_gimbal": ["reset salvage gimbal"],
    "v_weapon_cycle_missile_fwd": ["next missile"],
    "v_weapon_cycle_missile_back": ["previous missile"],
    "v_weapon_preset_next": ["next preset"],
    "v_weapon_preset_prev": ["previous preset"],
    "v_weapon_preset_emp": ["emp preset"],
    "v_weapon_preset_qid": ["qid preset"],
    "v_weapon_preset_qid_pulse": ["snare preset"],
    "v_weapon_preset_qid_jammer": ["jammer preset", "quantum jammer"],
    "v_weapon_increase_max_missiles": ["more missiles"],
    "v_weapon_decrease_max_missiles": ["fewer missiles"],
    "v_weapon_reset_max_missiles": ["reset missiles"],
    # on foot and social
    "visor_wipe": ["wipe visor"],
    "notification_accept": ["accept prompt", "accept"],
    "notification_decline": ["decline prompt", "decline"],
    "ui_notification_accept": ["accept invite"],
    "ui_notification_decline": ["reject invite"],
    "toggle_chat": ["chat window", "open chat"],
    "toggle_contact": ["commlink", "contacts"],
    "downedRevivalRequest": ["request rescue", "call for help"],
    "select_primary_pit": ["primary weapon"],
    "select_secondary_pit": ["secondary weapon"],
    "select_sidearm_pit": ["sidearm", "pistol"],
    "select_meleeweapon_pit": ["melee weapon", "knife"],
    "select_gadget_pit": ["gadget"],
    "weapon_change_firemode": ["fire mode", "change fire mode"],
    "ammoRepool": ["repool ammo"],
    "thirdperson": ["third person", "toggle third person"],
    "pc_pit_looting": ["loot screen"],
    "hmd_recenter": ["recenter vr"],
    "headtrack_recenter_device": ["recenter head tracking"],
    "foip_cyclechannel": ["next channel", "cycle channel"],
    "pc_personal_thought": ["inner thought"],
    "view_restore_defaults": ["reset view"],
    "view_reset_saved": ["clear saved views"],
    "toggle_flashlight": ["flashlight", "toggle flashlight"],
    "toggleEquipHelmet": ["helmet", "toggle helmet"],
    "holster": ["holster"],
    "pc_pit_inventory": ["inventory"],
    "foip_pushtotalk": [],
    "foip_pushtotalk_proximity": [],
}
for _n in range(1, 4):
    CURATED[f"v_target_toggle_pin_index_{_n}"] = [f"pin {_n}"]
    CURATED[f"v_target_toggle_lock_index_{_n}"] = [f"lock pin {_n}"]
    CURATED[f"v_mining_use_consumable{_n}"] = [f"mining module {_n}"]
for _n in range(1, 5):
    CURATED[f"v_mfd_soft_select_mfd_{_n}_short"] = [f"screen {_n}", f"mfd {_n}"]
for _n in range(0, 8):
    # "Fire Guns Group 1" is fire_guns0: people count from one.
    CURATED[f"v_weapon_preset_fire_guns{_n}"] = [f"fire group {_n + 1}"]
for _n in range(1, 7):
    CURATED[f"v_enter_remote_turret_{_n}"] = [f"enter turret {_n}" if _n > 1 else "enter turret"]
for _n in range(1, 10):
    CURATED[f"view_load_view_{_n}"] = [f"view {_n}", f"load view {_n}"]

_PAREN = re.compile(r"\(([^)]*)\)")
# Words in brackets that change what the action does: "Landing System (Deploy)".
_MEANING = {"deploy", "retract", "enable", "disable", "on", "off", "open", "close"}
# "Open/Close", "On / Off", "Enable / Disable": the choice a toggle makes, not part of
# the name, so the pair is dropped. Any other "A / B" keeps both words ("Yaw / Roll").
_OPPOSITES = {
    frozenset(p)
    for p in (
        ("on", "off"),
        ("open", "close"),
        ("lock", "unlock"),
        ("locked", "unlocked"),
        ("enable", "disable"),
        ("up", "down"),
        ("left", "right"),
        ("forward", "back"),
        ("forward", "backward"),
        ("increase", "decrease"),
        ("pin", "unpin"),
        ("show", "hide"),
        ("toggle", "hold"),
        ("deploy", "retract"),
        ("high", "low"),
    )
}
_TOGGLE_PAIRS = {frozenset(p) for p in (("on", "off"), ("enable", "disable"), ("open", "close"))}
_SLASH = re.compile(r"\b(\w+)\s*/\s*(\w+)\b")
_DROP = {"toggle", "set", "to", "the", "a", "an", "of", "all", "through", "step", "number"}
MAX_WORDS = 4
SHORT = 2  # a toggle also gets "toggle <name>" when the name is this short


def _paren(m: re.Match) -> str:
    inner = m.group(1).strip().lower()
    if inner in _MEANING:
        return f" {inner} "
    number = re.search(r"\b\d+\b", inner)  # "(Slot 2)" -> "2"
    return f" {number.group(0)} " if number else " "


def _slash(m: re.Match) -> str:
    a, b = m.group(1), m.group(2)
    return " " if frozenset((a.lower(), b.lower())) in _OPPOSITES else f" {a} {b} "


def _is_toggle(label: str) -> bool:
    low = label.lower()
    if re.search(r"\btoggle\b", low):
        return True
    return any(frozenset((a.lower(), b.lower())) in _TOGGLE_PAIRS for a, b in _SLASH.findall(label))


def _words(text: str, toggle: bool = False) -> list[str]:
    text = re.sub(r"\[[^\]]*\]", " ", text)  # "[Experimental] VR ..." -> "VR ..."
    # How people say it: "Mining Operator Mode" -> "mining mode",
    # "Remote Turret" -> "turret".
    text = re.sub(r"\b[Oo]perator ([Mm]odes?)\b", r"\1", text)
    text = re.sub(r"\b[Rr]emote ([Tt]urret)", r"\1", text)
    text = _PAREN.sub(_paren, text)
    text = _SLASH.sub(_slash, text)
    text = re.sub(r"(?<=\w)\.(?=\w)|(?<=\w)\.(?=\s|$)", "", text)  # "E.S.P." -> "ESP"
    text = re.sub(r"[^\w\s'-]", " ", text.replace(" - ", " "))
    words = [w for w in text.lower().split() if w not in _DROP and w != "-"]
    if toggle and words and words[0] in ("enable", "disable"):
        words = words[1:]  # "Enable Head Tracking (Toggle)" -> "head tracking"
    return words


def _from_label(label: str) -> list[str]:
    label = label.replace("\n", " ").strip()
    toggle = _is_toggle(label)
    words = _words(label, toggle)
    out: list[str] = []
    if len(words) > 2 and " - " in label:
        # The part after the last dash usually says what happens:
        # "Melee - Attack Light Left" -> "attack light left",
        # "Weapon Presets - Set Quantum Jammers (short range)" -> "quantum jammers".
        tail = _words(label.split(" - ")[-1], toggle)
        if 2 <= len(tail) <= MAX_WORDS and len(tail) < len(words):
            out.append(" ".join(tail))
    if not words or len(words) > MAX_WORDS:
        return out
    name = " ".join(words)
    out.append(name)
    if toggle and len(words) <= SHORT:
        out.append(f"toggle {name}")
    return out


def suggest(action_name: str, label: str, limit: int = 3) -> list[str]:
    """Up to `limit` short phrases for an action, best first."""
    out: list[str] = []
    picked = CURATED.get(action_name)
    for p in picked if picked is not None else _from_label(label):
        if p not in out:
            out.append(p)
    return out[:limit]
