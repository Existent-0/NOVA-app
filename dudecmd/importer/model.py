"""Records produced by the importer."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

KEYBOARD = "keyboard"
MOUSE = "mouse"
JOYSTICK = "joystick"
GAMEPAD = "gamepad"

DEVICE_PREFIX = {"kb": KEYBOARD, "mo": MOUSE, "js": JOYSTICK, "gp": GAMEPAD}

MODIFIER_TOKENS = ("lalt", "ralt", "lctrl", "rctrl", "lshift", "rshift")

STATUS_READY = "ready"
STATUS_JOYSTICK_ONLY = "joystick_only"
STATUS_UNBOUND = "unbound"


@dataclass(frozen=True)
class ActivationMode:
    """A named activation mode from the profile's ActivationModes table."""

    name: str
    on_press: bool = False
    on_hold: bool = False
    on_release: bool = False
    multi_tap: int = 1
    multi_tap_block: bool = True
    press_trigger_threshold: float = -1.0
    release_trigger_threshold: float = -1.0
    release_trigger_delay: float = 0.0
    retriggerable: bool = False
    # Seconds a key must be held before an onHold action fires (inline modes such as
    # "Shields - Set to Max (Hold)"), and the repeat interval while it stays held.
    hold_trigger_delay: float = -1.0
    hold_repeat_delay: float = -1.0


@dataclass
class Bind:
    device: str  # keyboard | mouse | joystick | gamepad
    instance: int  # 1-based device instance (kb1, js2...)
    input: str  # main input token: "n", "button12", "mouse4", "mwheel_up"
    modifiers: list[str] = field(default_factory=list)
    activation_mode: str | None = None
    multi_tap: int | None = None
    source: str = "default"  # default | user
    # The profile slot the bind came from (a "mouse1" can sit in the keyboard slot).
    slot: str = ""

    def __post_init__(self) -> None:
        if not self.slot:
            self.slot = self.device

    @property
    def is_voice_usable(self) -> bool:
        """Voice can fire keyboard keys and mouse buttons/wheel, never axes or HMD input."""
        if self.device not in (KEYBOARD, MOUSE):
            return False
        from dudecmd.input.keymap import is_supported

        return is_supported(self.input) and all(is_supported(m) for m in self.modifiers)


@dataclass
class Action:
    id: str  # "<actionmap>/<action>"
    action_map: str
    name: str
    category: str  # readable action map label, e.g. "Flight - Cockpit"
    category_group: str  # readable UICategory, e.g. "Spaceship"
    label: str
    label_key: str
    description: str
    activation_mode: str | None
    binds: list[Bind] = field(default_factory=list)
    status: str = STATUS_UNBOUND
    is_toggle: bool = False
    is_new: bool = False
    option_group: str = ""  # where its invert and curve live (<options>), axes only

    def to_json(self) -> dict:
        d = asdict(self)
        return d


@dataclass
class Device:
    device: str
    instance: int
    product: str


@dataclass
class ActionIndex:
    channel: str
    language: str
    actions: list[Action]
    activation_modes: dict[str, ActivationMode]
    devices: list[Device]
    warnings: list[str] = field(default_factory=list)
    used_custom_binds: bool = False

    def to_json(self) -> dict:
        return {
            "schema": 1,
            "channel": self.channel,
            "language": self.language,
            "used_custom_binds": self.used_custom_binds,
            "warnings": self.warnings,
            "devices": [asdict(d) for d in self.devices],
            "activation_modes": {k: asdict(v) for k, v in self.activation_modes.items()},
            "actions": [a.to_json() for a in self.actions],
        }


def split_input(text: str) -> tuple[list[str], str]:
    """Split "lalt+lshift+q" into (["lalt", "lshift"], "q").

    The game doesn't keep modifiers first ("u+lshift" exists), so modifiers are picked
    out by name. A bind that is only modifiers ("lalt") uses the last one as the key.
    """
    parts = [p.strip().lower() for p in text.strip().split("+") if p.strip()]
    if not parts:
        return [], ""
    keys = [p for p in parts if p not in MODIFIER_TOKENS]
    if not keys:
        return parts[:-1], parts[-1]
    mods = [p for p in parts if p in MODIFIER_TOKENS]
    if len(keys) > 1:
        # Unexpected chord of two normal keys: treat the extras as held keys.
        mods += keys[:-1]
    return mods, keys[-1]


def is_empty_input(text: str | None) -> bool:
    return text is None or text.strip() == ""


def classify_token(device: str, token: str) -> str:
    """Mouse inputs can show up in a keyboard slot ("mouse1"); file them as mouse."""
    if device == KEYBOARD and token.startswith(("mouse", "mwheel", "maxis")):
        return MOUSE
    return device
