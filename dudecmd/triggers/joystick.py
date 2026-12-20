"""Joystick and HOTAS buttons through SDL2, read in the background while the game has focus.

A button is identified by the device's GUID + name + which of the devices with that GUID it
is (two vJoy devices share one GUID) + the button number, so a trigger survives a USB port
change. Trigger text: ``joy:<guid>:<occurrence>:<button>:<name>`` (name last; it may
contain colons). Buttons are numbered from 1, like Star Citizen's ``button12``.

SDL's event queue is global, so one thread (``JoystickHub``) owns SDL and fans events out
to every listener: push-to-talk, the hotkeys, and the "press a button" capture dialog.
"""

from __future__ import annotations

import ctypes
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

log = logging.getLogger(__name__)

POLL_S = 0.008  # ~125 Hz while something listens: a press within 8 ms, half the CPU of 250
IDLE_S = 0.1  # nothing listening: just keep SDL's device list current
# Right after a stick opens, Windows reports where each hat rests (vJoy can rest on up):
# that is never a press.
HAT_SETTLE_S = 0.5


@dataclass(frozen=True)
class JoyButton:
    guid: str
    occurrence: int  # 1 = first connected device with this GUID
    button: int  # 1-based
    name: str = ""

    def text(self) -> str:
        return f"joy:{self.guid}:{self.occurrence}:{self.button}:{self.name}"

    @property
    def key_id(self) -> tuple:
        return ("joy", self.guid, self.occurrence, self.button)

    def label(self) -> str:
        dev = self.name or "Joystick"
        if self.occurrence > 1:
            dev += f" #{self.occurrence}"
        return f"[{dev}] Button {self.button}"

    @classmethod
    def parse(cls, text: str) -> JoyButton:
        parts = text.split(":", 4)
        if len(parts) < 4 or parts[0] != "joy":
            raise ValueError(f"Not a joystick trigger: {text!r}")
        try:
            occurrence, button = int(parts[2]), int(parts[3])
        except ValueError as exc:
            raise ValueError(f"Bad joystick trigger: {text!r}") from exc
        if occurrence < 1 or button < 1:
            raise ValueError(f"Bad joystick trigger: {text!r}")
        return cls(parts[1].lower(), occurrence, button, parts[4] if len(parts) > 4 else "")


def is_joystick_text(text: str) -> bool:
    return text.startswith("joy:")


def trigger_label(text: str) -> str:
    """What the user sees for a stored trigger: "capslock", "[vJoy Device #2] Button 12"."""
    if is_joystick_text(text):
        try:
            return JoyButton.parse(text).label()
        except ValueError:
            return text
    from dudecmd.importer.display import key_name

    parts = []
    for tok in text.split("+"):
        tok = tok.strip()
        if tok.lower().startswith("mouse") and tok[5:].isdigit():
            parts.append(f"Mouse {tok[5:]}")
        else:
            parts.append(key_name(tok))
    return " + ".join(parts)


class DeviceTable:
    """SDL instance id -> (guid, occurrence, name). Pure logic, testable without SDL.

    Devices sharing a GUID are numbered by their device path (stable across restarts and
    replugs), falling back to the order they were connected.
    """

    def __init__(self) -> None:
        self.devices: dict[int, tuple[str, str, str]] = {}  # id -> (guid, name, path)
        self.axes: dict[int, int] = {}  # id -> how many axes it has
        self.pads: set[int] = set()  # ids SDL knows as gamepads (an Xbox controller)
        self.sizes: dict[int, tuple[int, int]] = {}  # id -> (buttons, hats)
        self.order: list[int] = []  # instance ids in the order they were added

    def add(
        self,
        instance_id: int,
        guid: str,
        name: str,
        path: str = "",
        axes: int = -1,
        pad: bool = False,
        buttons: int = -1,
        hats: int = -1,
    ) -> None:
        if instance_id not in self.order:
            self.order.append(instance_id)
        self.devices[instance_id] = (guid.lower(), name, path)
        self.axes[instance_id] = axes
        if pad:
            self.pads.add(instance_id)
        self.sizes[instance_id] = (buttons, hats)

    def remove(self, instance_id: int) -> None:
        self.devices.pop(instance_id, None)
        self.axes.pop(instance_id, None)
        self.pads.discard(instance_id)
        self.sizes.pop(instance_id, None)
        if instance_id in self.order:
            self.order.remove(instance_id)

    def occurrence(self, instance_id: int) -> int:
        guid = self.devices[instance_id][0]
        same = [i for i in self.order if self.devices[i][0] == guid]
        same.sort(key=lambda i: (self.devices[i][2] or "￿", self.order.index(i)))
        return same.index(instance_id) + 1

    def button(self, instance_id: int, button_index: int) -> JoyButton | None:
        info = self.devices.get(instance_id)
        if info is None:
            return None
        guid, name, _ = info
        return JoyButton(guid, self.occurrence(instance_id), button_index + 1, name)

    def connected(self) -> list[tuple[str, int, str]]:
        """(guid, occurrence, name) for each connected device."""
        return [(self.devices[i][0], self.occurrence(i), self.devices[i][1]) for i in self.order]

    def size(self, guid: str, occurrence: int) -> tuple[int, int, int]:
        """(axes, buttons, hats) of a connected device; -1 where unknown."""
        for i in self.order:
            if self.devices[i][0] == guid.lower() and self.occurrence(i) == occurrence:
                return (self.axes.get(i, -1), *self.sizes.get(i, (-1, -1)))
        return (-1, -1, -1)

    def with_axes(self, pads: bool = True) -> list[tuple[str, int, str, int]]:
        """(guid, occurrence, name, axes) for each connected device; axes -1: unknown.
        pads=False leaves out gamepads."""
        return [
            (*c, self.axes.get(i, -1))
            for c, i in zip(self.connected(), self.order, strict=True)
            if pads or i not in self.pads
        ]


Listener = Callable[[JoyButton, bool], None]
# (guid, occurrence, name), the input as Star Citizen writes it ("button5", "hat1_up"), down
InputListener = Callable[[tuple[str, int, str], str, bool], None]
AxisListener = Callable[[tuple[str, int, str], int, float], None]  # device, axis, -1..1

HAT_BITS = ((1, "up"), (2, "right"), (4, "down"), (8, "left"))


def hat_changes(old: int, new: int, hat_index: int) -> list[tuple[str, bool]]:
    """SDL hat values to Star Citizen inputs: [("hat1_up", True), ...]. Diagonals press two."""
    out = []
    for bit, name in HAT_BITS:
        if (old ^ new) & bit:
            out.append((f"hat{hat_index + 1}_{name}", bool(new & bit)))
    return out


class JoystickHub:
    """Background SDL thread. The first ``add_listener`` starts it; it then runs until the
    app exits (``shutdown``).

    It must not be stopped and started again: after SDL's joystick subsystem is shut down
    and re-initialized in the same process, SDL (2.32, Windows) reports no devices at all,
    so every joystick button would go dead after the first capture dialog closed.
    """

    _instance: JoystickHub | None = None

    @classmethod
    def shared(cls) -> JoystickHub:
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def __init__(self) -> None:
        self.listeners: list[Listener] = []
        self.input_listeners: list[InputListener] = []
        self.axis_listeners: list[AxisListener] = []
        self.table = DeviceTable()
        self.error: str | None = None
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._shut = False

    def add_listener(self, fn: Listener) -> None:
        with self._lock:
            if fn not in self.listeners:
                self.listeners.append(fn)
            start = self._thread is None or not self._thread.is_alive()
        if start:
            self._start()

    def remove_listener(self, fn: Listener) -> None:
        with self._lock:
            if fn in self.listeners:
                self.listeners.remove(fn)

    def add_input_listener(self, fn: InputListener) -> None:
        """Buttons and hats, named the game's way (the Keybind Builder's captures)."""
        with self._lock:
            if fn not in self.input_listeners:
                self.input_listeners.append(fn)
            start = self._thread is None or not self._thread.is_alive()
        if start:
            self._start()

    def remove_input_listener(self, fn: InputListener) -> None:
        with self._lock:
            if fn in self.input_listeners:
                self.input_listeners.remove(fn)

    def add_axis_listener(self, fn: AxisListener) -> None:
        """Axis motion, only while someone asks (the Keybind Builder's axis page)."""
        with self._lock:
            if fn not in self.axis_listeners:
                self.axis_listeners.append(fn)
            start = self._thread is None or not self._thread.is_alive()
        if start:
            self._start()

    def remove_axis_listener(self, fn: AxisListener) -> None:
        with self._lock:
            if fn in self.axis_listeners:
                self.axis_listeners.remove(fn)

    def _emit_axis(self, iid: int, axis: int, raw: int) -> None:
        info = self.table.devices.get(iid)
        if info is None:
            return
        dev = (info[0], self.table.occurrence(iid), info[1])
        value = max(-1.0, raw / 32767)
        for fn in list(self.axis_listeners):
            try:
                fn(dev, axis, value)
            except Exception:
                log.exception("joystick axis listener failed")

    def _emit_input(self, iid: int, token: str, down: bool) -> None:
        info = self.table.devices.get(iid)
        if info is None:
            return
        dev = (info[0], self.table.occurrence(iid), info[1])
        for fn in list(self.input_listeners):
            try:
                fn(dev, token, down)
            except Exception:
                log.exception("joystick input listener failed")

    def ensure_started(self) -> None:
        """Keep the device list current without listening for presses (Diagnostics)."""
        with self._lock:
            start = self._thread is None or not self._thread.is_alive()
        if start:
            self._start()

    def _start(self) -> None:
        if self._shut:  # app is exiting; see the class docstring
            return
        self._stop.clear()
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name="joystick-thread", daemon=True)
        self._thread.start()
        self._ready.wait(3)

    def shutdown(self) -> None:
        """App exit only."""
        self._shut = True
        self.stop()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(2)
        self._thread = None

    def _emit(self, b: JoyButton, down: bool) -> None:
        for fn in list(self.listeners):
            try:
                fn(b, down)
            except Exception:
                log.exception("joystick listener failed")

    def _run(self) -> None:
        try:
            import warnings

            with warnings.catch_warnings():
                # pysdl2 says where its SDL2 came from on every start ("Using SDL2
                # binaries from pysdl2-dll ..."): expected, and only noise.
                warnings.filterwarnings(
                    "ignore", message="Using SDL2 binaries", category=UserWarning
                )
                import sdl2
        except Exception as exc:  # pysdl2 or its DLL missing
            self.error = f"Joystick support unavailable: {exc}"
            log.warning(self.error)
            self._ready.set()
            return
        sdl2.SDL_SetHint(sdl2.SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS, b"1")
        if sdl2.SDL_Init(sdl2.SDL_INIT_JOYSTICK) != 0:
            self.error = f"Joystick support unavailable: {sdl2.SDL_GetError().decode()}"
            log.warning(self.error)
            self._ready.set()
            return
        self.error = None
        self.table = DeviceTable()
        handles: dict[int, object] = {}
        hats: dict[tuple[int, int], int] = {}
        opened: dict[int, float] = {}  # instance id -> when it opened

        def open_device(index: int) -> None:
            j = sdl2.SDL_JoystickOpen(index)
            if not j:
                return
            iid = sdl2.SDL_JoystickInstanceID(j)
            buf = ctypes.create_string_buffer(33)
            sdl2.SDL_JoystickGetGUIDString(sdl2.SDL_JoystickGetGUID(j), buf, 33)
            name = (sdl2.SDL_JoystickName(j) or b"").decode("utf-8", "replace")
            path = ""
            if hasattr(sdl2, "SDL_JoystickPath"):
                path = (sdl2.SDL_JoystickPath(j) or b"").decode("utf-8", "replace")
            handles[iid] = j
            pad = bool(sdl2.SDL_IsGameController(index))
            axes = sdl2.SDL_JoystickNumAxes(j)
            buttons, n_hats = sdl2.SDL_JoystickNumButtons(j), sdl2.SDL_JoystickNumHats(j)
            for h in range(n_hats):  # where each hat rests is not a press
                hats[(iid, h)] = sdl2.SDL_JoystickGetHat(j, h)
            opened[iid] = time.monotonic()
            self.table.add(iid, buf.value.decode(), name, path, axes, pad, buttons, n_hats)

        for i in range(sdl2.SDL_NumJoysticks()):
            open_device(i)
        self._ready.set()
        event = sdl2.SDL_Event()
        try:
            while not self._stop.is_set():
                while sdl2.SDL_PollEvent(ctypes.byref(event)):
                    t = event.type
                    if t in (sdl2.SDL_JOYBUTTONDOWN, sdl2.SDL_JOYBUTTONUP):
                        b = self.table.button(event.jbutton.which, event.jbutton.button)
                        if b is not None:
                            self._emit(b, t == sdl2.SDL_JOYBUTTONDOWN)
                            if self.input_listeners:
                                self._emit_input(event.jbutton.which, f"button{b.button}",
                                                 t == sdl2.SDL_JOYBUTTONDOWN)  # fmt: skip
                    elif t == sdl2.SDL_JOYHATMOTION:
                        key = (event.jhat.which, event.jhat.hat)
                        old, hats[key] = hats.get(key, 0), event.jhat.value
                        settling = time.monotonic() - opened.get(key[0], 0.0) < HAT_SETTLE_S
                        if self.input_listeners and not settling:
                            for token, down in hat_changes(old, event.jhat.value, key[1]):
                                self._emit_input(key[0], token, down)
                    elif t == sdl2.SDL_JOYAXISMOTION:
                        if self.axis_listeners:
                            ax = event.jaxis
                            self._emit_axis(ax.which, ax.axis, ax.value)
                    elif t == sdl2.SDL_JOYDEVICEADDED:
                        open_device(event.jdevice.which)  # a device index here
                    elif t == sdl2.SDL_JOYDEVICEREMOVED:
                        iid = event.jdevice.which  # an instance id here
                        j = handles.pop(iid, None)
                        if j is not None:
                            sdl2.SDL_JoystickClose(j)
                        self.table.remove(iid)
                busy = self.listeners or self.input_listeners or self.axis_listeners
                self._stop.wait(POLL_S if busy else IDLE_S)
        finally:
            for j in handles.values():
                sdl2.SDL_JoystickClose(j)
            sdl2.SDL_QuitSubSystem(sdl2.SDL_INIT_JOYSTICK)


class JoystickTriggerSource:
    """Feeds joystick buttons into the same state as the keyboard hooks."""

    def __init__(self, state, hub: JoystickHub | None = None) -> None:
        self.state = state
        self.hub = hub or JoystickHub.shared()

    def _on_button(self, b: JoyButton, down: bool) -> None:
        self.state.event(b.key_id, down)

    def start(self) -> None:
        self.hub.add_listener(self._on_button)

    def stop(self) -> None:
        self.hub.remove_listener(self._on_button)
