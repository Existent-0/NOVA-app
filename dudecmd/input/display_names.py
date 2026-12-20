"""Readable labels for raw input events (used by logs and the input test window)."""

from __future__ import annotations

from dudecmd.input.keymap import KIND_KEY, known_tokens, lookup

_BY_SCAN = {}
for _t in known_tokens():
    _k = lookup(_t)
    if _k.kind == KIND_KEY and _t != "pause":
        _BY_SCAN.setdefault((_k.scan, _k.extended), _t)


def step_label(sig: tuple | None) -> str:
    """sig: ("key", scan, extended, down) | ("mouse", button, down) | ("wheel", dir, True)."""
    if sig is None:
        return "nothing"
    if sig[0] == "key":
        _, scan, ext, down = sig
        name = _BY_SCAN.get((scan, ext), "?")
        return f"{'down' if down else 'up  '} {name} (scan 0x{scan:02X}{' E0' if ext else ''})"
    if sig[0] == "mouse":
        _, button, down = sig
        return f"{'down' if down else 'up  '} mouse{button}"
    return f"wheel {'up' if sig[1] > 0 else 'down'}"
