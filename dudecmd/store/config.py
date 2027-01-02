"""config.json: settings for channels, devices, triggers, recognition, feedback, behavior."""

from __future__ import annotations

import copy
from pathlib import Path

from dudecmd.store.files import data_root, read_json, write_json

DEFAULTS: dict = {
    "schema": 1,
    "channels": [],  # channel folder paths
    "active_channel": None,
    "audio": {"input_device": None, "output_device": None},
    "push_to_talk": {
        "triggers": [],
        "press_click": False,
        "open_mic": False,  # listen all the time; off unless the user turns it on
        "open_mic_ptt": True,  # Voice Activated: an override key skips the wake phrase
        "open_mic_triggers": None,  # its own override key; None = the push-to-talk key
        "open_mic_history": False,  # list what Open Mic heard on the Diagnostics page (memory only)
        "open_mic_history_keep": "session",  # "session": off again at the next start; "always"
        "wake_enabled": False,  # with open_mic: Voice Activated, the wake phrase comes first
        # Open Mic only acts on what follows one ("nova, landing gear").
        "wake_phrases": ["nova", "hey nova"],
        "wake_grace_s": 6.0,  # after the wake phrase or a miss, say a command without it
    },
    "recognition": {
        "tier": "light",
        "sensitivity": "loose",
        "fillers": ["uh", "um", "please", "okay"],
    },
    "feedback": {
        "pack": "Jeeves",  # to start with: setup asks who you want
        "volume": 0.8,
        "repeat_volume": None,  # "didn't catch that" replies; None = same as volume
        "confirmed_on": True,  # a command was recognized
        "aborted_on": True,  # a sequence or hold was aborted
        "repeat_on": True,  # didn't catch that
        "unavailable_on": True,  # the action has no keybind
        # What the voice speaks up about on its own (telemetry.callouts.KINDS).
        "callouts": {
            "quantum": True,
            "landed": True,
            "shields": True,
            "hull": True,
            "targeted": True,
            "missilelock": True,
            "missile": True,
            "falling": True,
            "height": True,
            "gear": True,
            "doors": True,
            "trouble": True,
            "pods": True,
            "gravity": True,
            "armistice": True,
            "fuel": True,
            "vitals": True,
            "oxygen": True,
            "helmet": True,
            "outside": True,
            "contract": True,
            "crime": True,
            "greeting": True,
        },
        # Only what the player changed, by callouts.Notice.key and callouts.Timing.key.
        "callout_notices": {},
        "callout_times": {},  # seconds
    },
    "behavior": {
        "only_when_game_focused": True,
        "tap_ms": 40,
        "abort_hotkeys": [],  # any of these stops a running sequence, releases held keys
        "voice_abort": True,  # saying one of abort_phrases does the same
        "abort_phrases": ["cancel", "abort", "abort sequence"],
        # Settings › Commands › Chain commands: "landing gear and lights" runs both.
        "combine": False,
        # Commands and Sequences run at the same time instead of waiting their turn.
        "concurrent": True,
        # Recording: left clicks and drags become Click At / Slide steps at their spot.
        "record_mouse_spots": True,
        "combine_word": "and",
        "mute_hotkeys": [],  # any of these turns voice commands off and on
        "hide_overlay_hotkeys": [],  # any of these hides every overlay, and brings them back
        "overlay_focus_hotkeys": [],  # notes take the mouse and keys, and give them back
        "contract_board_hotkeys": [],  # open and close the Contract Board
        "price_check_hotkeys": [],  # open and close UEX Lookup
        "overlay_hotkey": None,  # no longer used: the Arrange overlay key was taken out
    },
    # Suggest a Keybind: ship, vehicle, and on-foot keybinds may share a key.
    "binds": {"reuse_across_situations": True},
    # Your own default timings, used wherever a hold or wait hasn't been set by hand.
    "preferences": {
        "hold_ms": 0,  # 0: the shortest hold the game accepts; never less than that
        "wait_ms": 500,  # a new Wait step in a sequence
        "after_press_ms": 150,  # pause after a quick key press in a sequence
        "after_hold_ms": 150,  # pause after a held key in a sequence
        "prefer_device": "keyboard",  # keyboard | mouse, when an action is bound to both
    },
    # Accessibility (Settings › Accessibility). Everything is off until turned on.
    "access": {
        "talk_mode": "hold",  # hold | toggle: press push-to-talk once to start, again to stop
        "auto_stop_s": 0.0,  # stop listening after this much quiet; 0 = off
        "patient": False,  # longer waits and gentler matching for slower or unclear speech
        "stutter": False,  # ignore repeated starts ("l-l-landing") and doubled words
        "voice_control": False,  # phrases that control NOVA itself
        "confirm_risky": False,  # ask "say confirm" before the actions below
        "confirm_actions": ["spaceship_general/v_self_destruct", "seat_general/v_eject"],
        "confirm_phrase": "confirm",  # what you say to run one of them
        "scale": 100,  # percent, whole interface; needs a restart
        "text_size": "normal",  # normal | large | larger
        "high_contrast": "auto",  # auto (follow Windows / the desktop) | on | off
        "big_targets": False,
        "focus_outline": False,  # always show which control has keyboard focus
        "status_symbols": False,  # ✓ ⚠ ✕ next to status colors
        "color_vision": "standard",  # standard | red_green | blue_yellow: the status colors
        "reduce_motion": "auto",  # auto (follow Windows / the desktop) | on | off
        "visual_only": False,  # no spoken replies; the overlay shows everything
        "captions": False,  # the overlay shows what the voice said
        "simple_mode": False,  # hide advanced controls
        "tooltip_delay": "normal",  # quick | normal | slow
        "tooltips_stay": False,  # tooltips stay until the mouse moves away
    },
    # On-screen box over the game showing what was heard and whether it ran.
    "overlay": {
        "enabled": True,
        "font_size": 16,  # pt, the headline: what happened
        "body_size": 12,  # pt, the lines under it: what was heard, and why
        "color": "#ECE8F4",  # text
        "opacity": 0.8,  # background, 0-1
        "linger_s": 4,  # how long a result stays before it fades
        "show": "both",  # both | heard | command
        "name": "NOVA",  # what the assistant is called, over its replies; "" hides it
        "show_listening": True,  # appear while you hold push-to-talk
        "live_words": True,  # ...with the words so far as you talk
        "geometry": None,  # [x, y, w, h] on the desktop; None = top center
    },
    # The second overlay a sequence's message step can choose instead of the one above.
    "message_overlay": {
        "enabled": True,  # off: Sequences' Custom Messages steps show nothing
        "font_size": 22,
        "color": "#ECE8F4",
        "opacity": 0.85,
        "linger_s": 4,
        "geometry": None,  # None = a little below the top center
    },
    # One GET to GitHub Releases on start; nothing is sent about the user.
    "updates": {"check_on_start": True, "skipped": None},
    # Settings › Macro Pad: let the NOVA plug-in press keybinds and run Sequences.
    # on_overlay: a button press shows on the Command Overlay, like a voice command.
    "streamdeck": {"enabled": False, "text_size": 100, "on_overlay": False},
    # Game Link: Star Citizen's own telemetry (5.0 on), read on this PC only (dudecmd/telemetry).
    # On by default: it connects only once Game Telemetry is on in the game.
    # actions: ask the game to do what you say, where it can, instead of pressing the key.
    # actions_told: the player has clicked Got It on the banner about them.
    "game_link": {"enabled": True, "actions": True, "actions_told": False},
    # Keeps each session's ships, places, landings and earnings on this PC (telemetry.flightlog).
    "flight_log": {"enabled": True},
    # Head tracking from a webcam (dudecmd/headtrack). Off until the player turns it on:
    # it uses the camera. profile holds only what differs from the fitted defaults.
    "head_tracking": {
        "enabled": False,
        "set_up": False,
        "camera": 0,
        "camera_name": "",
        "camera_id": "",
        "boost": "auto",
        "far_turns": True,
        "keep_settings": False,
        "overlay_notes": True,
        "follow_game_key": True,
        "profile": {},
    },
    # MrKraken's StarStrings, kept up to date in the LIVE folder (dudecmd/starstrings.py).
    # Off until the player turns it on: it changes files in the game folder.
    "starstrings": {"enabled": False},
    # Notes over the game (spec 7A.6): the phrases, editable like abort_phrases.
    # The Contract Board (spec Epic D). Reads Game.log while on; nothing is sent anywhere.
    "contracts": {
        "enabled": True,
        "pinned": False,  # the board stays on screen while you play
        "read_screen": True,  # read mobiGlas contract pages for exact cargo and SCU
    },
    "notes": {
        "enabled": True,  # off: every note hidden, and its phrases and keys do nothing
        "show_phrases": ["show notes"],
        "hide_phrases": ["hide notes"],
        "edit_phrases": ["edit notes"],
        "dictate_phrases": ["take a note", "note"],  # "note, pick up medpens" adds a line
        "opacity": 0.85,  # a new note's background; Settings › Notes sets every note's
    },
    # UEX Lookup (Epic F): prices from UEX. On to start with, but UEX is only asked when
    # UEX Lookup is open or a price is asked for.
    "prices": {
        "enabled": True,
        "phrases": ["price check", "price of", "going rate for", "how much is"],
        "card": True,  # "price check" opens UEX Lookup small; False opens it full size
    },
    # Optical character recognition: always on, so nothing asks for
    # it. The engine loads only when something needs it, and reads only while Star
    # Citizen is the active window. "scan": identify mining scan signatures.
    "screen": {"enabled": True, "scan": True},
    # The third overlay: what a mining scan's signature means.
    "scan_overlay": {
        "font_size": 18,
        "color": "#ECE8F4",
        "opacity": 0.85,
        "geometry": None,  # None = top right of the main screen
    },
    # Location: the place, what it's in, and the stardate, as you get there. Needs
    # Game Link (dudecmd/telemetry/arrivals.py).
    "location_overlay": {
        "enabled": True,
        "stardate": True,  # the last line: stardate and the time on this PC
        "head_size": 30,
        "body_size": 19,
        "color": "#FFFFFF",
        "opacity": 0.85,  # the text's: there's no background
        "linger_s": 6,
        "geometry": None,  # None = bottom left of the main screen
        "screen": None,  # [geometry, the screen it was placed on]: keeps its corner distance
    },
    # The command-set file in use; None means commands.json in the data folder.
    "command_set": None,
    "ui": {
        "minimize_to_tray": True,
        "start_with_windows": False,
        "theme": "nova",
        "seen_new": [],  # "New" actions the user has looked at
        "whats_new": True,  # offer What's New after an update
        "hidden_columns": [],  # action list columns the player hid (by header name)
        "last_seen_version": None,  # the newest version whose notes were offered
    },
}


def _merge(defaults: dict, data: dict) -> dict:
    out = copy.deepcopy(defaults)
    for k, v in (data or {}).items():
        if isinstance(out.get(k), dict):
            if isinstance(v, dict):
                out[k] = _merge(out[k], v)
            # A section that isn't a section any more (damaged file): keep the defaults.
        else:
            out[k] = v
    return out


def config_path() -> Path:
    return data_root() / "config.json"


# Voices that were replaced, and the closest voice in the new cast.
RETIRED_VOICES = {"Commander": "Jeeves", "Deckhand": "Joe", "Ops": "Officer"}


def load_config(path: Path | None = None) -> dict:
    saved = read_json(path or config_path()) or {}
    config = _merge(DEFAULTS, saved)
    # "When to Speak" used to be two switches; each now splits in two, starting the same.
    fb, fb_saved = config["feedback"], saved.get("feedback") or {}
    for new, old_key in (("aborted_on", "confirmed_on"), ("unavailable_on", "repeat_on")):
        if new not in fb_saved:
            fb[new] = fb[old_key]
    fb["pack"] = RETIRED_VOICES.get(fb.get("pack"), fb.get("pack"))
    rec = config["recognition"]
    if rec.get("sensitivity") not in ("strict", "normal", "loose"):
        rec["sensitivity"] = DEFAULTS["recognition"]["sensitivity"]
    if not isinstance(rec.get("fillers"), list):
        rec["fillers"] = list(DEFAULTS["recognition"]["fillers"])
    # NOVA (0.16): one look. The old built-in themes, and the preview's second look, move to
    # it. A theme of the player's own (in the themes folder) keeps its name.
    if config["ui"].get("theme") in ("void", "dude", "nova-pill"):
        config["ui"]["theme"] = "nova"
    b = config["behavior"]
    old = b.pop("abort_hotkey", None)  # one abort key before; a list now
    if old and old not in b["abort_hotkeys"]:
        b["abort_hotkeys"].append(old)
    old = b.pop("mute_hotkey", None)  # one mute key before; a list now
    if old and old not in b["mute_hotkeys"]:
        b["mute_hotkeys"].append(old)
    config["screen"]["enabled"] = True  # OCR is always on now; no switch turns it off
    if not config["ui"].get("features_on_2026_12"):
        # Features started off before; they start on now. Turn them on once, for
        # players who set up before, and after that their choice stands.
        config["ui"]["features_on_2026_12"] = True
        config["prices"]["enabled"] = True
        config["screen"]["scan"] = True
    if not config["ui"].get("armistice_on_2027_01"):
        # It started off in 0.18.0, and a saved "off" can't be told from one the player chose.
        # On once; after that their choice stands.
        config["ui"]["armistice_on_2027_01"] = True
        fb["callouts"]["armistice"] = True
    # Gone: the box breakdown (the log says how much, not which boxes) and the strip
    # (pin the board instead).
    for gone in ("show_boxes", "box_sizes", "strip_on", "strip"):
        config["contracts"].pop(gone, None)
    p = config["push_to_talk"]
    old = p.pop("wake_phrase", None)  # one wake phrase before; a list now
    if old and "wake_phrases" not in (saved.get("push_to_talk") or {}):
        p["wake_phrases"] = clean_wake_phrases([old])
    return config


TALK_MODES = {"ptt": "Push-to-Talk", "open": "Open Mic", "voice": "Voice Activated"}


def talk_mode(config: dict) -> str:
    """ "ptt", "open" (Open Mic) or "voice" (Voice Activated: Open Mic with a wake phrase)."""
    p = config["push_to_talk"]
    if not p.get("open_mic"):
        return "ptt"
    return "voice" if p.get("wake_enabled") and p.get("wake_phrases") else "open"


def talk_triggers(config: dict) -> list[str]:
    """The push-to-talk keys in use right now. In Push-to-Talk mode, the usual ones. With
    Open Mic: none if push-to-talk is switched off there, else Open Mic's own key if one
    was set, else the usual ones."""
    p = config["push_to_talk"]
    if not p.get("open_mic"):
        return list(p.get("triggers") or [])
    if talk_mode(config) != "voice" or not p.get("open_mic_ptt", True):
        return []  # plain Open Mic has no key; Voice Activated may have an override key
    own = p.get("open_mic_triggers")
    return list(own) if own else list(p.get("triggers") or [])


def save_config(config: dict, path: Path | None = None) -> None:
    write_json(path or config_path(), config)


def clean_wake_phrases(items) -> list[str]:
    """Tidy wake phrases: spaces squeezed, blanks and repeats (any case) dropped."""
    out: list[str] = []
    for item in items or []:
        phrase = " ".join(str(item).split())
        if phrase and phrase.lower() not in {o.lower() for o in out}:
            out.append(phrase)
    return out


def parse_wake_phrases(text: str) -> list[str]:
    """ "computer, hey ship" as typed in Settings."""
    return clean_wake_phrases(text.split(","))


def active_wake_phrases(push_to_talk: dict) -> list[str]:
    """The wake phrases Open Mic should listen for, or [] when the user hasn't opted in."""
    if not push_to_talk.get("wake_enabled"):
        return []
    return clean_wake_phrases(push_to_talk.get("wake_phrases"))
