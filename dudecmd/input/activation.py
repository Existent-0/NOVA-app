"""Turn a bind + its activation mode into an exact, timed list of input events.

Families (spec, "Activation modes"):

=====================  ==========================================================
tap / press            one press, held ``tap_ms`` (40 ms default)
double tap             two ``tap_ms`` presses, ``double_tap_gap_ms`` apart
hold / delayed / long  one press held for the game's pressTriggerThreshold + 100 ms
continuous hold        one press held for the command's duration (default 1 s)
unknown mode           treated as tap, with a warning naming the mode
=====================  ==========================================================

Timing values come from the profile's ActivationModes table, never hard-coded per mode.
Order: modifiers down -> key down -> hold -> key up -> modifiers up, ``gap_ms`` (15 ms)
between consecutive events.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from dudecmd.importer.model import ActivationMode, Bind
from dudecmd.input.keymap import KIND_KEY, KIND_WHEEL, KeyInfo, lookup

TAP = "tap"
DOUBLE_TAP = "double_tap"
HOLD = "hold"
CONTINUOUS = "continuous"

DOWN = "down"
UP = "up"
WHEEL = "wheel"
WAIT = "wait"


@dataclass(frozen=True)
class TimingSettings:
    tap_ms: int = 40
    gap_ms: int = 15
    double_tap_gap_ms: int = 60
    hold_margin_ms: int = 100
    continuous_ms: int = 1000
    default_hold_ms: int = 0  # your preferred hold; 0 = the shortest the game accepts
    prefer_device: str = "keyboard"  # keyboard | mouse: which bind to use when both exist
    # Keep taps safely under a mode's releaseTriggerThreshold.
    release_safety_ms: int = 30

    @property
    def continuous_hold_ms(self) -> int:
        """How long to hold a keep-holding action nobody set a time for."""
        return self.default_hold_ms or self.continuous_ms

    @classmethod
    def from_config(cls, config: dict) -> TimingSettings:
        prefs = config.get("preferences", {})
        return cls(
            tap_ms=config["behavior"]["tap_ms"],
            default_hold_ms=max(0, int(prefs.get("hold_ms", 0) or 0)),
            prefer_device="mouse" if prefs.get("prefer_device") == "mouse" else "keyboard",
        )


@dataclass(frozen=True)
class Step:
    op: str  # down | up | wheel | wait
    key: KeyInfo | None = None
    ms: int = 0

    def describe(self) -> str:
        if self.op == WAIT:
            return f"wait {self.ms}"
        return f"{self.op} {self.key.token}"


@dataclass
class Plan:
    steps: list[Step]
    family: str
    mode: str | None
    warnings: list[str] = field(default_factory=list)
    press_ms: int = 0  # how long the main key is held
    game_hold_ms: int | None = None  # hold actions: the game's own minimum

    @property
    def is_wheel(self) -> bool:
        """A mouse wheel notch: there's no key to hold."""
        return any(s.op == WHEEL for s in self.steps)

    def press_text(self) -> str:
        """Plain description of how the key is pressed, for the editor and sequences."""
        if self.family == HOLD:
            return (
                f"Held for {self.press_ms} ms. Star Citizen only registers a hold after "
                f"{self.game_hold_ms} ms, so a little extra time is added to be safe."
            )
        if self.family == CONTINUOUS:
            return f"Held down for {self.press_ms} ms. You can change this below."
        if self.family == DOUBLE_TAP:
            return f"A double tap, {self.press_ms} ms each."
        return f"A quick tap of {self.press_ms} ms."

    @property
    def duration_ms(self) -> int:
        return sum(s.ms for s in self.steps if s.op == WAIT)

    def describe(self) -> list[str]:
        return [s.describe() for s in self.steps]


class UnsupportedBind(Exception):
    """The bind can't be pressed by voice (joystick, axis, unknown key)."""


def classify(mode_name: str | None, mode: ActivationMode | None) -> str:
    """Pick the press family from the mode's own timing flags."""
    if mode is None:
        return TAP
    if mode.multi_tap >= 2:
        return DOUBLE_TAP
    if mode.press_trigger_threshold > 0:
        return HOLD
    if mode.on_hold and mode.hold_trigger_delay > 0:
        if mode.on_press:
            # A short press does one thing and a long hold another (Decoy: tap = launch
            # burst, hold = set burst size). Voice sends the short press.
            return TAP
        if mode.hold_repeat_delay > 0:
            return CONTINUOUS  # repeats while held
        return HOLD  # fires once the key has been held long enough
    if "toggle" in (mode_name or "").lower():
        # hold_toggle / smart_toggle: a short press toggles.
        return TAP
    if mode.on_hold or (mode.on_press and mode.on_release and mode.release_trigger_threshold < 0):
        return CONTINUOUS
    return TAP


def build_plan(
    bind: Bind,
    modes: dict[str, ActivationMode],
    settings: TimingSettings | None = None,
    *,
    hold_ms: int | None = None,
) -> Plan:
    """Build the event plan for one bind.

    ``hold_ms`` is the per-command override (continuous-hold actions, or a macro step).
    """
    s = settings or TimingSettings()
    if bind.device not in ("keyboard", "mouse"):
        raise UnsupportedBind(f"{bind.device} binds can't be pressed by voice.")
    key = lookup(bind.input)
    if key is None:
        raise UnsupportedBind(f"Unsupported input '{bind.input}'.")
    mods: list[KeyInfo] = []
    for m in bind.modifiers:
        info = lookup(m)
        if info is None or info.kind != KIND_KEY:
            raise UnsupportedBind(f"Unsupported modifier '{m}'.")
        mods.append(info)

    warnings: list[str] = []
    mode_name = bind.activation_mode
    mode = modes.get(mode_name) if mode_name else None
    if mode_name and mode is None:
        warnings.append(f"Unknown activation mode '{mode_name}'; sending a tap.")
    family = classify(mode_name, mode)
    if bind.multi_tap and bind.multi_tap >= 2:
        family = DOUBLE_TAP

    tap_ms = s.tap_ms
    if mode and mode.release_trigger_threshold > 0:
        limit = int(mode.release_trigger_threshold * 1000) - s.release_safety_ms
        tap_ms = max(1, min(tap_ms, limit))
    if mode and mode.on_hold and mode.hold_trigger_delay > 0:
        # Stay clear of the hold action that shares this key.
        limit = int(mode.hold_trigger_delay * 1000) - s.release_safety_ms
        tap_ms = max(1, min(tap_ms, limit))

    game_hold = game_hold_ms(mode)
    if family == HOLD:
        press_ms = max(game_hold + s.hold_margin_ms, s.default_hold_ms)
    elif family == CONTINUOUS:
        press_ms = hold_ms if hold_ms is not None else s.continuous_hold_ms
    else:
        press_ms = tap_ms
    if hold_ms is not None and family in (HOLD, TAP):
        # An explicit override wins, but never shortens a hold below the game threshold.
        press_ms = max(press_ms, hold_ms) if family == HOLD else hold_ms

    steps: list[Step] = []

    def gap(ms: int) -> None:
        steps.append(Step(WAIT, ms=ms))

    for m in mods:
        steps.append(Step(DOWN, m))
        gap(s.gap_ms)

    presses = 2 if family == DOUBLE_TAP else 1
    for i in range(presses):
        if i:
            gap(s.double_tap_gap_ms)
        if key.kind == KIND_WHEEL:
            steps.append(Step(WHEEL, key))
        else:
            steps.append(Step(DOWN, key))
            gap(press_ms)
            steps.append(Step(UP, key))

    for m in reversed(mods):
        gap(s.gap_ms)
        steps.append(Step(UP, m))

    return Plan(
        steps=steps,
        family=family,
        mode=mode_name,
        warnings=warnings,
        press_ms=press_ms,
        game_hold_ms=game_hold if family == HOLD else None,
    )


def game_hold_ms(mode: ActivationMode | None) -> int:
    """How long the game needs the key held before a hold action fires (0 if none)."""
    if mode is None:
        return 0
    if mode.press_trigger_threshold > 0:
        return int(round(mode.press_trigger_threshold * 1000))
    if mode.on_hold and mode.hold_trigger_delay > 0:
        return int(round(mode.hold_trigger_delay * 1000))
    return 0
