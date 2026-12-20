"""Capture the next key, mouse button or joystick button the user presses (push-to-talk,
abort and mute hotkeys)."""

from __future__ import annotations

from collections.abc import Callable

from dudecmd.importer.model import MODIFIER_TOKENS
from dudecmd.input.keymap import token_for_scan

CAPTURABLE_BUTTONS = {3: "mouse3", 4: "mouse4", 5: "mouse5"}  # left/right click stay free


class CaptureState:
    """Turns raw presses into a trigger: "lalt+v", "capslock", "mouse4".

    A normal key finishes the capture with the modifiers held at that moment. A modifier
    pressed and released alone becomes the trigger itself (e.g. "rctrl"). Escape cancels,
    unless escape_cancels is off.
    """

    def __init__(self, on_done: Callable[[str | None], None], escape_cancels: bool = True) -> None:
        self.on_done = on_done
        self.escape_cancels = escape_cancels  # off: Esc is captured like any other key
        self.mods: list[str] = []
        self.done = False

    def _finish(self, value: str | None) -> None:
        if not self.done:
            self.done = True
            self.on_done(value)

    def key(self, scan: int, extended: bool, down: bool) -> None:
        if self.done:
            return
        token = token_for_scan(scan, extended)
        if token is None:
            return
        if token == "escape" and down and self.escape_cancels:
            self._finish(None)
            return
        if token in MODIFIER_TOKENS:
            if down:
                if token not in self.mods:
                    self.mods.append(token)
            elif token in self.mods:
                # Released without another key: the modifier alone is the trigger.
                others = [m for m in self.mods if m != token]
                self._finish("+".join([*others, token]))
            return
        if down:
            self._finish("+".join([*self.mods, token]))

    def mouse(self, button: int, down: bool) -> None:
        if self.done or not down or button not in CAPTURABLE_BUTTONS:
            return
        self._finish("+".join([*self.mods, CAPTURABLE_BUTTONS[button]]))

    def joystick(self, button, down: bool) -> None:
        """A joystick/HOTAS button (a JoyButton). Keyboard modifiers don't combine with it."""
        if self.done or not down:
            return
        self._finish(button.text())


class TriggerCapture:
    """Listen to the keyboard, mouse and joysticks until one trigger is captured."""

    def __init__(
        self,
        on_done: Callable[[str | None], None],
        joystick: bool = True,
        escape_cancels: bool = True,
    ) -> None:
        from dudecmd import system

        self.state = CaptureState(on_done, escape_cancels)
        self.hooks = system.input_hooks(self._on_event)
        self.hub = None
        if joystick:
            from dudecmd.triggers.joystick import JoystickHub

            self.hub = JoystickHub.shared()

    def _on_event(self, e) -> None:
        if e.ours:
            return
        if e.kind == "key":
            self.state.key(e.scan, e.extended, e.down)
        elif e.kind == "mouse":
            self.state.mouse(e.button, e.down)

    def start(self) -> None:
        """Raises SystemProblem if the keyboard can't be read; joysticks still work then."""
        if self.hub is not None:
            self.hub.add_listener(self.state.joystick)
        self.hooks.start()

    def stop(self) -> None:
        self.hooks.stop()
        if self.hub is not None:
            self.hub.remove_listener(self.state.joystick)
