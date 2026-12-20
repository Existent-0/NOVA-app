"""Which window is in front, on an X11 desktop, through libX11 (no extra packages).

Wayland doesn't let apps see other apps' windows, so this only runs on X11 sessions.
Star Citizen under Wine is an X11 window whose process is StarCitizen.exe.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import logging
import threading
from pathlib import Path

log = logging.getLogger(__name__)

_lock = threading.Lock()
_lib = None
_ERROR_HANDLER = None  # kept alive so the C callback isn't garbage-collected


def _load():
    global _lib, _ERROR_HANDLER
    if _lib is not None:
        return _lib
    lib = ctypes.cdll.LoadLibrary(ctypes.util.find_library("X11") or "libX11.so.6")
    lib.XInitThreads()
    lib.XOpenDisplay.restype = ctypes.c_void_p
    lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
    lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
    lib.XDefaultRootWindow.restype = ctypes.c_ulong
    lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    lib.XInternAtom.restype = ctypes.c_ulong
    lib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    lib.XGetWindowProperty.argtypes = [
        ctypes.c_void_p,  # display
        ctypes.c_ulong,  # window
        ctypes.c_ulong,  # property
        ctypes.c_long,  # offset
        ctypes.c_long,  # length
        ctypes.c_int,  # delete
        ctypes.c_ulong,  # requested type (AnyPropertyType = 0)
        ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    lib.XFree.argtypes = [ctypes.c_void_p]
    lib.XQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_void_p] * 7
    lib.XWarpPointer.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_ulong,
        *[ctypes.c_int] * 2,
        *[ctypes.c_uint] * 2,
        *[ctypes.c_int] * 2,
    ]
    lib.XFlush.argtypes = [ctypes.c_void_p]
    # A window can close between two calls; X's default reaction to that is to exit.
    handler_type = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
    _ERROR_HANDLER = handler_type(lambda _d, _e: 0)
    lib.XSetErrorHandler(_ERROR_HANDLER)
    _lib = lib
    return lib


def available() -> bool:
    try:
        _load()
        return True
    except OSError:
        return False


def _property(lib, display, window: int, name: bytes) -> tuple[int, bytes]:
    """(format, raw bytes) of a window property; (0, b"") if it isn't there."""
    atom = lib.XInternAtom(display, name, True)
    if not atom:
        return 0, b""
    actual_type, fmt = ctypes.c_ulong(), ctypes.c_int()
    count, after, data = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_void_p()
    status = lib.XGetWindowProperty(
        display,
        window,
        atom,
        0,
        1024,
        False,
        0,
        ctypes.byref(actual_type),
        ctypes.byref(fmt),
        ctypes.byref(count),
        ctypes.byref(after),
        ctypes.byref(data),
    )
    if status != 0 or not data.value:
        return 0, b""
    try:
        # Format 32 items are C longs in memory, whatever their size.
        size = {8: 1, 16: 2, 32: ctypes.sizeof(ctypes.c_long)}.get(fmt.value, 1)
        return fmt.value, ctypes.string_at(data.value, count.value * size)
    finally:
        lib.XFree(data)


def _first_long(raw: bytes) -> int:
    n = ctypes.sizeof(ctypes.c_long)
    return int.from_bytes(raw[:n], "little") if len(raw) >= n else 0


def active_window() -> tuple[int, str]:
    """(process id, WM_CLASS) of the window in front; (0, "") if unknown."""
    with _lock:
        lib = _load()
        display = lib.XOpenDisplay(None)
        if not display:
            return 0, ""
        try:
            root = lib.XDefaultRootWindow(display)
            _fmt, raw = _property(lib, display, root, b"_NET_ACTIVE_WINDOW")
            window = _first_long(raw)
            if not window:
                return 0, ""
            _fmt, raw = _property(lib, display, window, b"_NET_WM_PID")
            pid = _first_long(raw)
            _fmt, wm_class = _property(lib, display, window, b"WM_CLASS")
            return pid, wm_class.replace(b"\0", b" ").decode("utf-8", "replace").strip()
        finally:
            lib.XCloseDisplay(display)


def pointer_position() -> tuple[int, int] | None:
    with _lock:
        lib = _load()
        display = lib.XOpenDisplay(None)
        if not display:
            return None
        try:
            root = lib.XDefaultRootWindow(display)
            r, c = ctypes.c_ulong(), ctypes.c_ulong()
            rx, ry, wx, wy = (ctypes.c_int() for _ in range(4))
            mask = ctypes.c_uint()
            ok = lib.XQueryPointer(
                display,
                root,
                ctypes.byref(r),
                ctypes.byref(c),
                ctypes.byref(rx),
                ctypes.byref(ry),
                ctypes.byref(wx),
                ctypes.byref(wy),
                ctypes.byref(mask),
            )
            return (rx.value, ry.value) if ok else None
        finally:
            lib.XCloseDisplay(display)


def warp_pointer(x: int, y: int) -> bool:
    """Put the pointer on (x, y) of the whole X screen."""
    with _lock:
        lib = _load()
        display = lib.XOpenDisplay(None)
        if not display:
            return False
        try:
            root = lib.XDefaultRootWindow(display)
            lib.XWarpPointer(display, 0, root, 0, 0, 0, 0, x, y)
            lib.XFlush(display)
            return True
        finally:
            lib.XCloseDisplay(display)


def process_is_game(pid: int, game_exe: str) -> bool:
    """Wine runs the game as a Linux process whose command line names StarCitizen.exe."""
    if not pid:
        return False
    try:
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ")
    except OSError:
        return False
    return game_exe in cmdline.decode("utf-8", "replace").lower()


def game_in_front(game_exe: str) -> bool:
    pid, wm_class = active_window()
    return game_exe in wm_class.lower() or process_is_game(pid, game_exe)
