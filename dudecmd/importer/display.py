"""Human-readable bind badges: "[KB] Right Alt + H", "[JS2 VKB Gladiator] Button 19"."""

from __future__ import annotations

from dudecmd.importer.model import GAMEPAD, JOYSTICK, KEYBOARD, MOUSE, Bind, Device

_KEY_NAMES = {
    "lalt": "Left Alt",
    "ralt": "Right Alt",
    "lctrl": "Left Ctrl",
    "rctrl": "Right Ctrl",
    "lshift": "Left Shift",
    "rshift": "Right Shift",
    "space": "Space",
    "enter": "Enter",
    "escape": "Esc",
    "backspace": "Backspace",
    "tab": "Tab",
    "pgup": "Page Up",
    "pgdn": "Page Down",
    "home": "Home",
    "end": "End",
    "insert": "Insert",
    "delete": "Delete",
    "pause": "Pause",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "comma": ",",
    "period": ".",
    "slash": "/",
    "backslash": "\\",
    "semicolon": ";",
    "apostrophe": "'",
    "minus": "-",
    "equals": "=",
    "lbracket": "[",
    "rbracket": "]",
    "grave": "`",
    "capslock": "Caps Lock",
    "mwheel_up": "Wheel Up",
    "mwheel_down": "Wheel Down",
    "ctrl": "Ctrl",
    "alt": "Alt",
    "shift": "Shift",
    "lwin": "Left Win",
    "rwin": "Right Win",
    "win": "Win",
    "numlock": "Num Lock",
    "scrolllock": "Scroll Lock",
    "print": "Print Screen",
}


def key_name(token: str) -> str:
    t = token.lower()
    if t in _KEY_NAMES:
        return _KEY_NAMES[t]
    if t.startswith("np_"):
        rest = t[3:]
        names = {
            "add": "+",
            "subtract": "-",
            "multiply": "*",
            "divide": "/",
            "period": ".",
            "enter": "Enter",
        }
        return "Num " + names.get(rest, rest.upper())
    if t.startswith("f") and t[1:].isdigit():
        return t.upper()
    if t.startswith("mouse") and t[5:].isdigit():
        return f"Button {t[5:]}"
    if t.startswith("button") and t[6:].isdigit():
        return f"Button {t[6:]}"
    if len(t) == 1:
        return t.upper()
    return token.replace("_", " ").title()


def device_label(bind: Bind, devices: list[Device] | None = None) -> str:
    if bind.device == KEYBOARD:
        return "KB"
    if bind.device == MOUSE:
        return "MOUSE"
    if bind.device == GAMEPAD:
        return "PAD" if bind.instance == 1 else f"PAD{bind.instance}"
    if bind.device == JOYSTICK:
        name = ""
        for d in devices or []:
            if d.device == JOYSTICK and d.instance == bind.instance:
                name = d.product
                break
        return f"JS{bind.instance} {name}".strip()
    return bind.device.upper()


def badge(bind: Bind, devices: list[Device] | None = None) -> str:
    keys = " + ".join(key_name(t) for t in [*bind.modifiers, bind.input])
    return f"[{device_label(bind, devices)}] {keys}"
