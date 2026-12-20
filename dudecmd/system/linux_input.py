"""Linux input: a virtual keyboard and mouse through /dev/uinput, and reading the real
keyboards and mice from /dev/input.

Both work below the desktop, so they behave the same on X11 and Wayland, and Star
Citizen under Wine sees our key presses as real ones. Reading needs the user in the
"input" group; pressing needs write access to /dev/uinput (see Linux Setup in the
User Guide).

Linux key codes (linux/input-event-codes.h) equal the PC set 1 scan codes keymap.py
uses for almost every key. The few that differ are mapped below.
"""

from __future__ import annotations

import contextlib
import logging
import os
import select
import struct
import threading
import time
from collections.abc import Callable
from pathlib import Path

from dudecmd.input.base import InputSender
from dudecmd.input.keymap import KIND_KEY, KIND_MOUSE_BUTTON, KeyInfo
from dudecmd.system.events import HookEvent, SystemProblem

log = logging.getLogger(__name__)

VIRTUAL_PREFIX = "NOVA"  # our own devices; the listener skips them

EV_SYN, EV_KEY, EV_REL = 0, 1, 2
SYN_REPORT = 0
REL_X, REL_Y, REL_WHEEL, REL_WHEEL_HI_RES = 0, 1, 8, 11
KEY_A = 30
KEY_PAUSE = 119
BUTTONS = {1: 0x110, 2: 0x111, 3: 0x112, 4: 0x113, 5: 0x114}  # BTN_LEFT .. BTN_EXTRA
BUTTON_OF = {code: n for n, code in BUTTONS.items()}

# (scan code, extended) -> Linux key code, where they differ.
EXTENDED = {
    (0x1C, True): 96,  # numpad Enter
    (0x1D, True): 97,  # right Ctrl
    (0x35, True): 98,  # numpad /
    (0x37, True): 99,  # Print Screen
    (0x38, True): 100,  # right Alt
    (0x47, True): 102,  # Home
    (0x48, True): 103,  # Up
    (0x49, True): 104,  # Page Up
    (0x4B, True): 105,  # Left
    (0x4D, True): 106,  # Right
    (0x4F, True): 107,  # End
    (0x50, True): 108,  # Down
    (0x51, True): 109,  # Page Down
    (0x52, True): 110,  # Insert
    (0x53, True): 111,  # Delete
    (0x5B, True): 125,  # left Windows / Super
    (0x5C, True): 126,  # right Windows / Super
    (0x5D, True): 127,  # Menu
}
_SCAN_OF = {code: key for key, code in EXTENDED.items()}

# struct input_event on 64-bit Linux: timeval (two longs), type, code, value.
EVENT = struct.Struct("llHHi")

# ioctls from linux/uinput.h
UI_DEV_CREATE = 0x5501
UI_DEV_DESTROY = 0x5502
UI_SET_EVBIT = 0x40045564
UI_SET_KEYBIT = 0x40045565
UI_SET_RELBIT = 0x40045566
BUS_USB = 0x03

SETUP_HINT = "See Linux Setup in the User Guide."
NO_UINPUT = f"NOVA can't press keys: /dev/uinput is missing. {SETUP_HINT}"
UINPUT_DENIED = f"NOVA can't press keys until it's allowed to use /dev/uinput. {SETUP_HINT}"
INPUT_DENIED = (
    "NOVA can't read your keyboard or mouse, so push-to-talk keys don't work yet "
    f"(joystick buttons still do). {SETUP_HINT}"
)
NO_DEVICES = "No keyboard or mouse found to listen to."
NOT_FOCUSED = "Star Citizen isn't the active window."


def key_code(key: KeyInfo) -> int | None:
    """The Linux key code for a keymap key, or None if there isn't one."""
    if key.token == "pause":
        return KEY_PAUSE
    if (key.scan, key.extended) in EXTENDED:
        return EXTENDED[(key.scan, key.extended)]
    if key.extended:
        return None
    if 1 <= key.scan <= 0x58:
        return key.scan
    return None


def scan_of(code: int) -> tuple[int, bool] | None:
    """(scan code, extended) for a Linux key code, the way Windows hooks report keys."""
    if code in _SCAN_OF:
        return _SCAN_OF[code]
    if 1 <= code <= 0x58:
        return code, False
    return None


# -- pressing keys --------------------------------------------------------------------------


def _create_device(name: str, keys, rels=()) -> int:
    import fcntl

    try:
        fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
    except FileNotFoundError as exc:
        raise SystemProblem(NO_UINPUT) from exc
    except PermissionError as exc:
        raise SystemProblem(UINPUT_DENIED) from exc
    try:
        fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
        for code in keys:
            fcntl.ioctl(fd, UI_SET_KEYBIT, code)
        if rels:
            fcntl.ioctl(fd, UI_SET_EVBIT, EV_REL)
            for rel in rels:
                fcntl.ioctl(fd, UI_SET_RELBIT, rel)
        # struct uinput_user_dev: name, input_id, ff_effects_max, then four abs arrays.
        setup = struct.pack("=80sHHHHI", name.encode(), BUS_USB, 0x1209, 0x5643, 1, 0)
        os.write(fd, setup + bytes(4 * 64 * 4))
        fcntl.ioctl(fd, UI_DEV_CREATE)
    except OSError:
        os.close(fd)
        raise
    return fd


class UInputSender(InputSender):
    """Presses keys and mouse buttons through two virtual devices, a keyboard and a mouse
    (desktops treat a device that's both as odd)."""

    def __init__(self) -> None:
        self.keyboard = _create_device(f"{VIRTUAL_PREFIX} keyboard", range(1, 256))
        try:
            self.mouse = _create_device(
                f"{VIRTUAL_PREFIX} mouse",
                BUTTONS.values(),
                (REL_X, REL_Y, REL_WHEEL, REL_WHEEL_HI_RES),
            )
        except Exception:
            self._destroy(self.keyboard)
            raise
        time.sleep(0.3)  # give the desktop a moment to notice the new devices

    @staticmethod
    def _emit(fd: int, kind: int, code: int, value: int) -> None:
        os.write(fd, EVENT.pack(0, 0, kind, code, value) + EVENT.pack(0, 0, EV_SYN, SYN_REPORT, 0))

    def press(self, key: KeyInfo) -> None:
        self._key(key, 1)

    def release(self, key: KeyInfo) -> None:
        self._key(key, 0)

    def _key(self, key: KeyInfo, value: int) -> None:
        if key.kind == KIND_KEY:
            code = key_code(key)
            if code is not None:
                self._emit(self.keyboard, EV_KEY, code, value)
        elif key.kind == KIND_MOUSE_BUTTON:
            self._emit(self.mouse, EV_KEY, BUTTONS[key.button], value)

    def wheel(self, key: KeyInfo) -> None:
        events = EVENT.pack(0, 0, EV_REL, REL_WHEEL, key.wheel)
        events += EVENT.pack(0, 0, EV_REL, REL_WHEEL_HI_RES, 120 * key.wheel)
        os.write(self.mouse, events + EVENT.pack(0, 0, EV_SYN, SYN_REPORT, 0))

    def move_mouse(self, x: int, y: int) -> None:
        from dudecmd.input.base import MouseUnavailable
        from dudecmd.system import linux_x11
        from dudecmd.system.linux import cursor_position

        if cursor_position() is None or not linux_x11.warp_pointer(x, y):
            raise MouseUnavailable(
                "Mouse steps need an X11 desktop session; Wayland doesn't let apps move "
                "the pointer."
            )

    def is_physically_down(self, key: KeyInfo) -> bool:
        if key.kind == KIND_MOUSE_BUTTON:
            return BUTTONS[key.button] in PHYSICAL_DOWN
        code = key_code(key)
        return code is not None and code in PHYSICAL_DOWN

    @staticmethod
    def _destroy(fd: int) -> None:
        import fcntl

        with contextlib.suppress(OSError):
            fcntl.ioctl(fd, UI_DEV_DESTROY)
            os.close(fd)

    def close(self) -> None:
        for fd in (self.keyboard, self.mouse):
            self._destroy(fd)


def _pointer() -> tuple[int, int] | None:
    """Where the pointer is (X11 only; Wayland keeps it private)."""
    try:
        from dudecmd.system.linux import cursor_position

        return cursor_position()
    except Exception:
        return None


def focus_guard(game_focused: Callable[[], bool | None]):
    """Guard for player.play: None when it's fine to press keys."""

    def guard() -> str | None:
        return NOT_FOCUSED if game_focused() is False else None

    return guard


# -- reading the real keyboard and mouse ----------------------------------------------------

# Keys and buttons held right now on the real devices, by Linux code. Updated by the
# listener; read by UInputSender.is_physically_down.
PHYSICAL_DOWN: set[int] = set()


def _has_bit(bitmap: str, bit: int) -> bool:
    """sysfs capability bitmaps: hex words, most significant first, 64 bits each."""
    words = bitmap.split()
    index = len(words) - 1 - bit // 64
    return index >= 0 and bool(int(words[index], 16) >> (bit % 64) & 1)


def input_devices(root: Path = Path("/sys/class/input")) -> list[tuple[Path, str]]:
    """(/dev/input/eventN, name) for every keyboard and mouse that isn't ours."""
    found = []
    for ev in sorted(root.glob("event*")):
        try:
            name = (ev / "device" / "name").read_text().strip()
            keys = (ev / "device" / "capabilities" / "key").read_text()
        except OSError:
            continue
        if name.startswith(VIRTUAL_PREFIX):
            continue
        if _has_bit(keys, KEY_A) or _has_bit(keys, BUTTONS[1]):
            found.append((Path("/dev/input") / ev.name, name))
    return found


class EvdevHooks:
    """Watches every keyboard and mouse. Start with start(), stop with stop().
    The callback runs on the listener thread: keep it fast."""

    RESCAN_S = 3.0  # look for newly plugged-in devices this often

    def __init__(self, callback: Callable[[HookEvent], None], devices=input_devices) -> None:
        self.callback = callback
        self.devices = devices
        self._fds: dict[Path, int] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _open_new(self) -> tuple[int, int]:
        """Open devices not open yet. Returns (opened, denied)."""
        opened = denied = 0
        for path, name in self.devices():
            if path in self._fds:
                continue
            try:
                self._fds[path] = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                opened += 1
                log.info("Listening to %s (%s)", name, path)
            except PermissionError:
                denied += 1
            except OSError:
                continue
        return opened, denied

    def start(self) -> None:
        opened, denied = self._open_new()
        if not self._fds:
            raise SystemProblem(INPUT_DENIED if denied else NO_DEVICES)
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="input-listener", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(2)
            self._thread = None
        for fd in self._fds.values():
            with contextlib.suppress(OSError):
                os.close(fd)
        self._fds.clear()
        PHYSICAL_DOWN.clear()

    def _run(self) -> None:
        next_scan = time.monotonic() + self.RESCAN_S
        while not self._stop.is_set():
            fds = list(self._fds.values())
            try:
                ready, _, _ = select.select(fds, [], [], 0.5) if fds else ([], [], [])
            except OSError:
                ready = []
            if not fds:
                time.sleep(0.5)
            for fd in ready:
                self._read(fd)
            if time.monotonic() >= next_scan:
                self._open_new()
                next_scan = time.monotonic() + self.RESCAN_S

    def _read(self, fd: int) -> None:
        try:
            data = os.read(fd, EVENT.size * 64)
        except BlockingIOError:
            return
        except OSError:  # unplugged
            self._forget(fd)
            return
        for offset in range(0, len(data) - EVENT.size + 1, EVENT.size):
            _sec, _usec, kind, code, value = EVENT.unpack_from(data, offset)
            event = self._event(kind, code, value)
            if event is not None:
                try:
                    self.callback(event)
                except Exception:  # never let an error stop the listener
                    log.debug("Input callback failed", exc_info=True)

    def _forget(self, fd: int) -> None:
        for path, f in list(self._fds.items()):
            if f == fd:
                del self._fds[path]
        with contextlib.suppress(OSError):
            os.close(fd)

    @staticmethod
    def _event(kind: int, code: int, value: int) -> HookEvent | None:
        now = time.perf_counter()
        if kind == EV_KEY:
            if value == 2:  # auto-repeat
                return None
            down = value == 1
            if down:
                PHYSICAL_DOWN.add(code)
            else:
                PHYSICAL_DOWN.discard(code)
            if code in BUTTON_OF:
                x, y = _pointer() or (None, None)
                return HookEvent("mouse", down, now, button=BUTTON_OF[code], x=x, y=y)
            key = scan_of(code)
            if key is None:
                return None
            return HookEvent("key", down, now, scan=key[0], extended=key[1])
        if kind == EV_REL and code == REL_WHEEL and value:
            return HookEvent("wheel", True, now, wheel=1 if value > 0 else -1)
        return None
