"""Watches the player's own recenter key or button, and their on/off key.

Star Citizen has a "recenter head tracking" action, and the player already has it on a
key or a stick button. The game can't pass that press on to NOVA (opentrack's DLL
ignores the game's recenter call), so NOVA reads the binding from the game's files, the
way it reads every other bind, and watches for the press itself. One button, and both
the game and NOVA agree where center is.

A voice command for recenter works too, because NOVA presses the same key and this
sees NOVA's own presses.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from dudecmd.input.keymap import KIND_KEY, KIND_MOUSE_BUTTON, lookup

ACTION = "headtrack_recenter_device"
ON_OFF = "headtrack_enabled"  # the game's "Enable Head Tracking (Toggle)"


@dataclass(frozen=True)
class KeyBind:
    key: tuple  # ("key", scan, extended) or ("mouse", button)
    modifiers: tuple[tuple, ...] = ()


@dataclass(frozen=True)
class StickBind:
    instance: int  # the game's stick number (js1, js2...)
    token: str  # "button14", "hat1_up"


def _key_id(token: str) -> tuple | None:
    info = lookup(token)
    if info is None:
        return None
    if info.kind == KIND_MOUSE_BUTTON:
        return ("mouse", info.button)
    if info.kind == KIND_KEY:
        return ("key", info.scan, info.extended)
    return None


def binds_for(index, action: str = ACTION) -> tuple[list[KeyBind], list[StickBind]]:
    """The keys and stick buttons the player has on an action, from NOVA's index of the
    game's binds. Axes and the mouse wheel can't recenter and are left out."""
    keys: list[KeyBind] = []
    sticks: list[StickBind] = []
    for a in getattr(index, "actions", None) or ():
        if a.name != action:
            continue
        for b in a.binds:
            if b.device == "joystick":
                if b.input.startswith(("button", "hat")):
                    sticks.append(StickBind(b.instance, b.input))
                continue
            if b.device not in ("keyboard", "mouse"):
                continue
            key = _key_id(b.input)
            mods = [_key_id(m) for m in b.modifiers]
            if key is not None and all(m is not None for m in mods):
                keys.append(KeyBind(key, tuple(mods)))
    return keys, sticks


class RecenterWatch:
    """Calls on_recenter() when the player's recenter key or button goes down.

    key_event() is fed every keyboard and mouse event; stick_event() every stick button.
    stick_number(stick) says which of the game's sticks a physical one is.
    """

    def __init__(self, on_recenter: Callable[[], None], action: str = ACTION):
        self.on_recenter = on_recenter
        self.action = action
        self.presses = 0  # so setup can say it saw one
        self.keys: list[KeyBind] = []
        self.sticks: list[StickBind] = []
        self.stick_number: Callable[[tuple], int | None] = lambda stick: None
        self._held: set[tuple] = set()

    def set_binds(self, keys: list[KeyBind], sticks: list[StickBind]) -> None:
        self.keys, self.sticks = list(keys), list(sticks)

    def describe(self, index) -> list[str]:
        """The binds as the player would read them, for the page."""
        from dudecmd.binds.builder import bind_text
        from dudecmd.importer.display import badge

        out = []
        for a in getattr(index, "actions", None) or ():
            if a.name != self.action:
                continue
            for b in a.binds:
                try:
                    out.append(badge(b, index.devices) if b.device == "joystick" else bind_text(b))
                except Exception:  # noqa: BLE001 (a label is never worth a crash)
                    out.append(b.input)
        return out

    def key_event(self, e) -> None:
        if e.kind == "key":
            key = ("key", e.scan, e.extended)
        elif e.kind == "mouse":
            key = ("mouse", e.button)
        else:
            return
        if not e.down:
            self._held.discard(key)
            return
        repeat = key in self._held
        self._held.add(key)
        if repeat:
            return  # a held key repeats; one press is one recenter
        for bind in self.keys:
            if bind.key == key and all(m in self._held for m in bind.modifiers):
                self.presses += 1
                self.on_recenter()
                return

    def stick_event(self, stick: tuple, token: str, down: bool) -> None:
        if not down or not any(b.token == token for b in self.sticks):
            return
        number = self.stick_number(stick)
        for bind in self.sticks:
            # A stick the game doesn't list can't be told apart: take the press if the
            # button matches and there's only one stick bind to mean.
            if bind.token == token and (number == bind.instance or number is None):
                self.presses += 1
                self.on_recenter()
                return
