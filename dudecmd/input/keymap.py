"""Star Citizen input tokens -> hardware scan codes and mouse buttons.

Scan codes are PC set 1, by key position (US layout names), which is how the game names
keys; on QWERTZ/AZERTY the same physical key is pressed. Keys flagged ``extended`` are
sent with KEYEVENTF_EXTENDEDKEY (the E0 prefix).
"""

from __future__ import annotations

from dataclasses import dataclass

KIND_KEY = "key"
KIND_MOUSE_BUTTON = "mouse_button"
KIND_WHEEL = "wheel"


@dataclass(frozen=True)
class KeyInfo:
    token: str
    kind: str
    scan: int = 0
    extended: bool = False
    vk: int = 0  # virtual-key code, used only where scan codes can't express the key
    button: int = 0  # mouse button 1-5
    wheel: int = 0  # +1 up / -1 down


def _k(scan: int, extended: bool = False, vk: int = 0) -> tuple[int, bool, int]:
    return scan, extended, vk


_KEYS: dict[str, tuple[int, bool, int]] = {
    "escape": _k(0x01),
    "1": _k(0x02),
    "2": _k(0x03),
    "3": _k(0x04),
    "4": _k(0x05),
    "5": _k(0x06),
    "6": _k(0x07),
    "7": _k(0x08),
    "8": _k(0x09),
    "9": _k(0x0A),
    "0": _k(0x0B),
    "minus": _k(0x0C),
    "equals": _k(0x0D),
    "backspace": _k(0x0E),
    "tab": _k(0x0F),
    "q": _k(0x10),
    "w": _k(0x11),
    "e": _k(0x12),
    "r": _k(0x13),
    "t": _k(0x14),
    "y": _k(0x15),
    "u": _k(0x16),
    "i": _k(0x17),
    "o": _k(0x18),
    "p": _k(0x19),
    "lbracket": _k(0x1A),
    "rbracket": _k(0x1B),
    "enter": _k(0x1C),
    "lctrl": _k(0x1D),
    "a": _k(0x1E),
    "s": _k(0x1F),
    "d": _k(0x20),
    "f": _k(0x21),
    "g": _k(0x22),
    "h": _k(0x23),
    "j": _k(0x24),
    "k": _k(0x25),
    "l": _k(0x26),
    "semicolon": _k(0x27),
    "apostrophe": _k(0x28),
    "grave": _k(0x29),
    "lshift": _k(0x2A),
    "backslash": _k(0x2B),
    "z": _k(0x2C),
    "x": _k(0x2D),
    "c": _k(0x2E),
    "v": _k(0x2F),
    "b": _k(0x30),
    "n": _k(0x31),
    "m": _k(0x32),
    "comma": _k(0x33),
    "period": _k(0x34),
    "slash": _k(0x35),
    "rshift": _k(0x36),
    "np_multiply": _k(0x37),
    "lalt": _k(0x38),
    "space": _k(0x39),
    "capslock": _k(0x3A),
    "f1": _k(0x3B),
    "f2": _k(0x3C),
    "f3": _k(0x3D),
    "f4": _k(0x3E),
    "f5": _k(0x3F),
    "f6": _k(0x40),
    "f7": _k(0x41),
    "f8": _k(0x42),
    "f9": _k(0x43),
    "f10": _k(0x44),
    "numlock": _k(0x45, vk=0x90),
    "scrolllock": _k(0x46),
    "np_7": _k(0x47),
    "np_8": _k(0x48),
    "np_9": _k(0x49),
    "np_subtract": _k(0x4A),
    "np_4": _k(0x4B),
    "np_5": _k(0x4C),
    "np_6": _k(0x4D),
    "np_add": _k(0x4E),
    "np_1": _k(0x4F),
    "np_2": _k(0x50),
    "np_3": _k(0x51),
    "np_0": _k(0x52),
    "np_period": _k(0x53),
    "f11": _k(0x57),
    "f12": _k(0x58),
    # No F13 to F24: Star Citizen can't bind them, so they're left out on purpose.
    # Extended (E0) keys
    "np_enter": _k(0x1C, True),
    "rctrl": _k(0x1D, True),
    "np_divide": _k(0x35, True),
    "print": _k(0x37, True),
    "ralt": _k(0x38, True),
    "home": _k(0x47, True),
    "up": _k(0x48, True),
    "pgup": _k(0x49, True),
    "left": _k(0x4B, True),
    "right": _k(0x4D, True),
    "end": _k(0x4F, True),
    "down": _k(0x50, True),
    "pgdn": _k(0x51, True),
    "insert": _k(0x52, True),
    "delete": _k(0x53, True),
    "lwin": _k(0x5B, True),
    "rwin": _k(0x5C, True),
    "apps": _k(0x5D, True),
    # Pause has no single scan code (it's E1 1D 45); send it as a virtual key.
    "pause": _k(0x45, vk=0x13),
}

_ALIASES = {
    "]": "rbracket",
    "[": "lbracket",
    "esc": "escape",
    "return": "enter",
    "pageup": "pgup",
    "pagedown": "pgdn",
    "ins": "insert",
    "del": "delete",
    "printscreen": "print",
    "sysrq": "print",
    "numpad_enter": "np_enter",
}

_MOUSE_BUTTONS = {"mouse1": 1, "mouse2": 2, "mouse3": 3, "mouse4": 4, "mouse5": 5}
_WHEEL = {"mwheel_up": 1, "mwheel_down": -1}


def normalize_token(token: str) -> str:
    t = token.strip().lower()
    return _ALIASES.get(t, t)


def lookup(token: str) -> KeyInfo | None:
    """Return how to press a token, or None if voice can't press it (axes, HMD, unknown)."""
    t = normalize_token(token)
    if t in _KEYS:
        scan, ext, vk = _KEYS[t]
        return KeyInfo(t, KIND_KEY, scan=scan, extended=ext, vk=vk)
    if t in _MOUSE_BUTTONS:
        return KeyInfo(t, KIND_MOUSE_BUTTON, button=_MOUSE_BUTTONS[t])
    if t in _WHEEL:
        return KeyInfo(t, KIND_WHEEL, wheel=_WHEEL[t])
    return None


def is_supported(token: str) -> bool:
    return lookup(token) is not None


def known_tokens() -> list[str]:
    return [*_KEYS, *_MOUSE_BUTTONS, *_WHEEL]


def token_for_scan(scan: int, extended: bool) -> str | None:
    """Reverse lookup for captured key presses: scan code -> token ("capslock")."""
    for token, (s, ext, _vk) in _KEYS.items():
        if s == scan and ext == extended:
            return token
    return None


# Typing text (Type Text steps): which key makes each character on a US keyboard, and
# whether Shift is held for it. The system's own layout is asked first (system.char_key);
# this is the fallback where it can't say.
_US_PLAIN = {
    " ": "space",
    "-": "minus",
    "=": "equals",
    "[": "lbracket",
    "]": "rbracket",
    ";": "semicolon",
    "'": "apostrophe",
    "`": "grave",
    "\\": "backslash",
    ",": "comma",
    ".": "period",
    "/": "slash",
}
_US_SHIFTED = {
    "!": "1",
    "@": "2",
    "#": "3",
    "$": "4",
    "%": "5",
    "^": "6",
    "&": "7",
    "*": "8",
    "(": "9",
    ")": "0",
    "_": "minus",
    "+": "equals",
    "{": "lbracket",
    "}": "rbracket",
    ":": "semicolon",
    '"': "apostrophe",
    "~": "grave",
    "|": "backslash",
    "<": "comma",
    ">": "period",
    "?": "slash",
}


def us_char_key(ch: str) -> tuple[str, bool] | None:
    """(token, shift) that types ``ch`` on a US keyboard, or None if no key does."""
    if len(ch) != 1:
        return None
    if ch.isascii() and ch.isalpha():
        return ch.lower(), ch.isupper()
    if ch.isascii() and ch.isdigit():
        return ch, False
    if ch in _US_PLAIN:
        return _US_PLAIN[ch], False
    if ch in _US_SHIFTED:
        return _US_SHIFTED[ch], True
    return None
