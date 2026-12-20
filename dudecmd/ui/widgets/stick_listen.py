"""Hear which stick the player presses a button on (the confirm-by-input rule: when a
player could mix things up, ask them to do it and let the input answer).

Listens through the shared JoystickHub only while started; presses arrive on SDL's thread
and are handed to Qt's through a signal.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from dudecmd.binds.devices import SdlStick


class StickListener(QObject):
    pressed = Signal(object, str)  # SdlStick, input as the game writes it ("button5")
    moved = Signal(object, int, float)  # SdlStick, SDL axis number, -1..1

    def __init__(self, parent: QObject | None = None, hub=None) -> None:
        super().__init__(parent)
        self._hub = hub
        self.on = False
        self.axes_on = False

    def hub(self):
        if self._hub is None:
            from dudecmd.triggers.joystick import JoystickHub

            self._hub = JoystickHub.shared()
        return self._hub

    def start(self) -> None:
        if not self.on:
            self.on = True
            self.hub().add_input_listener(self._input)

    def stop(self) -> None:
        if self.on:
            self.on = False
            self.hub().remove_input_listener(self._input)

    def start_axes(self) -> None:
        if not self.axes_on:
            self.axes_on = True
            self.hub().add_axis_listener(self._axis)

    def stop_axes(self) -> None:
        if self.axes_on:
            self.axes_on = False
            self.hub().remove_axis_listener(self._axis)

    def _axis(self, dev, axis: int, value: float) -> None:  # SDL's thread
        self.moved.emit(SdlStick(*dev), axis, value)

    def connected(self) -> list[SdlStick]:
        return [SdlStick(g, o, n) for g, o, n in self.hub().table.connected()]

    def error(self) -> str | None:
        return self.hub().error

    def _input(self, dev, token: str, down: bool) -> None:  # SDL's thread
        if down:
            self.pressed.emit(SdlStick(*dev), token)
