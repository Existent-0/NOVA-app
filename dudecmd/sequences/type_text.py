"""Type Text steps: type a line into whatever has the keyboard, one key after another.

Each character is the key that makes it on the player's keyboard layout (system.char_key),
with Shift held for capitals and the like. Keys are pressed the same way as every other
step (scan codes), so the game sees ordinary typing. A character no key types on its own
(one that needs AltGr, an emoji) can't be typed; the editor says which.
"""

from __future__ import annotations

import threading
from collections.abc import Callable

from dudecmd.input.base import InputSender
from dudecmd.input.keymap import lookup
from dudecmd.input.player import ABORTED, GUARD_FAILED, OK, precise_sleep
from dudecmd.store.commands import SequenceStep

KEY_MS = 20  # each key is held this long
GAP_MS = 25  # and the next one goes down this long after
SHIFT = lookup("lshift")

CharKey = Callable[[str], "tuple[str, bool] | None"]


def _char_key() -> CharKey:
    from dudecmd import system

    return system.char_key


def untypable(text: str, char_key: CharKey | None = None) -> list[str]:
    """The characters in ``text`` no key types, each once, in order."""
    char_key = char_key or _char_key()
    out: list[str] = []
    for ch in text:
        if ch not in out and (char_key(ch) is None or lookup(char_key(ch)[0]) is None):
            out.append(ch)
    return out


def duration_ms(step: SequenceStep) -> int:
    """How long typing takes, not counting the wait after."""
    return len(step.text) * (KEY_MS + GAP_MS)


def run_type_step(
    step: SequenceStep,
    sender: InputSender,
    *,
    guard: Callable[[], str | None] | None = None,
    abort: threading.Event | None = None,
    sleep: Callable[[float, threading.Event | None], bool] = precise_sleep,
    char_key: CharKey | None = None,
) -> tuple[str, str]:
    """Type the step's text. Returns (status, reason)."""
    char_key = char_key or _char_key()
    if bad := untypable(step.text, char_key):
        return GUARD_FAILED, f"Can't type {' '.join(bad)} with this keyboard."
    for ch in step.text:
        if guard is not None and (why := guard()):
            return GUARD_FAILED, why
        token, shift = char_key(ch)
        key = lookup(token)
        if shift:
            sender.press(SHIFT)
        sender.press(key)
        went = sleep(KEY_MS / 1000, abort)
        sender.release(key)
        if shift:
            sender.release(SHIFT)
        if not went or not sleep(GAP_MS / 1000, abort):
            return ABORTED, "Aborted."
    return OK, ""
