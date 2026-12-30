"""Windows input: SendInput with hardware scan codes, focus and elevation checks."""

from __future__ import annotations

import ctypes
import os
import threading
import time
from ctypes import wintypes

from dudecmd.input.base import InputSender
from dudecmd.input.keymap import KIND_KEY, KIND_MOUSE_BUTTON, KeyInfo

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
winmm = ctypes.WinDLL("winmm")

# Marks every event we inject, so our own hooks can tell them from the user's.
INJECTED_TAG = 0x44554445  # "DUDE"

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_XDOWN = 0x0080
MOUSEEVENTF_XUP = 0x0100
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79
# Real screen pixels on every monitor, whatever the display scaling.
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)
WHEEL_DELTA = 120
XBUTTON1 = 1
XBUTTON2 = 2
MAPVK_VSC_TO_VK_EX = 3
VK_MOUSE = {1: 0x01, 2: 0x02, 3: 0x04, 4: 0x05, 5: 0x06}
_MOUSE_FLAGS = {
    1: (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, 0),
    2: (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP, 0),
    3: (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP, 0),
    4: (MOUSEEVENTF_XDOWN, MOUSEEVENTF_XUP, XBUTTON1),
    5: (MOUSEEVENTF_XDOWN, MOUSEEVENTF_XUP, XBUTTON2),
}

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wintypes.UINT
user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
user32.MapVirtualKeyW.restype = wintypes.UINT
user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetWindowThreadProcessId.restype = wintypes.DWORD


user32.GetSystemMetrics.argtypes = (ctypes.c_int,)
user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetCursorPos.argtypes = (ctypes.POINTER(wintypes.POINT),)
user32.SetCursorPos.argtypes = (ctypes.c_int, ctypes.c_int)
user32.SetThreadDpiAwarenessContext.argtypes = (ctypes.c_void_p,)
user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p


def _real_pixels() -> None:
    user32.SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)


user32.VkKeyScanW.argtypes = (wintypes.WCHAR,)
user32.VkKeyScanW.restype = ctypes.c_short
MAPVK_VK_TO_VSC = 0


def char_key(ch: str) -> tuple[str, bool] | None:
    """(token, shift) that types ``ch`` with the keyboard layout in use, or None if it
    takes more than Shift (AltGr, a dead key) or no key types it."""
    from dudecmd.input.keymap import token_for_scan

    if len(ch) != 1 or ord(ch) > 0xFFFF:
        return None
    res = user32.VkKeyScanW(ch)
    if res == -1:
        return None
    vk, mods = res & 0xFF, (res >> 8) & 0xFF
    if mods & ~1:  # Ctrl, Alt or more: not something to type into a text box
        return None
    scan = user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC)
    token = token_for_scan(scan, False) if scan else None
    return (token, bool(mods & 1)) if token else None


def cursor_position() -> tuple[int, int] | None:
    """Where the pointer is, in screen pixels."""
    _real_pixels()
    pt = wintypes.POINT()
    if not user32.GetCursorPos(ctypes.byref(pt)):
        return None
    return pt.x, pt.y


def move_pointer(x: int, y: int) -> None:
    """Move the pointer as a mouse would (the game sees a mouse move), then make sure it
    landed on the exact pixel."""
    _real_pixels()
    left = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    top = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    width = max(2, user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
    height = max(2, user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
    inp = INPUT(type=INPUT_MOUSE)
    inp.mi = MOUSEINPUT(
        round((x - left) * 65535 / (width - 1)),
        round((y - top) * 65535 / (height - 1)),
        0,
        MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
        0,
        INJECTED_TAG,
    )
    _send(inp)
    if cursor_position() != (x, y):
        user32.SetCursorPos(x, y)  # the scaling above can round one pixel off


class SendInputError(OSError):
    pass


def _send(inp: INPUT) -> None:
    if user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) != 1:
        err = ctypes.get_last_error()
        raise SendInputError(
            err,
            "SendInput was blocked. If Star Citizen runs as administrator, "
            "run NOVA as administrator too.",
        )


def _key_input(key: KeyInfo, up: bool) -> INPUT:
    inp = INPUT(type=INPUT_KEYBOARD)
    if key.vk and key.token == "pause":
        inp.ki = KEYBDINPUT(key.vk, 0, KEYEVENTF_KEYUP if up else 0, 0, INJECTED_TAG)
        return inp
    flags = KEYEVENTF_SCANCODE
    if key.extended:
        flags |= KEYEVENTF_EXTENDEDKEY
    if up:
        flags |= KEYEVENTF_KEYUP
    inp.ki = KEYBDINPUT(0, key.scan, flags, 0, INJECTED_TAG)
    return inp


def _mouse_input(flags: int, data: int = 0) -> INPUT:
    inp = INPUT(type=INPUT_MOUSE)
    inp.mi = MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, INJECTED_TAG)
    return inp


def vk_for(key: KeyInfo) -> int:
    if key.kind == KIND_MOUSE_BUTTON:
        return VK_MOUSE[key.button]
    if key.vk:
        return key.vk
    code = key.scan | (0xE000 if key.extended else 0)
    return user32.MapVirtualKeyW(code, MAPVK_VSC_TO_VK_EX)


class WindowsSender(InputSender):
    def press(self, key: KeyInfo) -> None:
        if key.kind == KIND_KEY:
            _send(_key_input(key, up=False))
        elif key.kind == KIND_MOUSE_BUTTON:
            down, _up, data = _MOUSE_FLAGS[key.button]
            _send(_mouse_input(down, data))

    def release(self, key: KeyInfo) -> None:
        if key.kind == KIND_KEY:
            _send(_key_input(key, up=True))
        elif key.kind == KIND_MOUSE_BUTTON:
            _down, up, data = _MOUSE_FLAGS[key.button]
            _send(_mouse_input(up, data))

    def wheel(self, key: KeyInfo) -> None:
        _send(_mouse_input(MOUSEEVENTF_WHEEL, WHEEL_DELTA * key.wheel))

    def is_physically_down(self, key: KeyInfo) -> bool:
        vk = vk_for(key)
        return bool(vk) and bool(user32.GetAsyncKeyState(vk) & 0x8000)

    def move_mouse(self, x: int, y: int) -> None:
        move_pointer(x, y)


class HighResolutionTimer:
    """Ask Windows for 1 ms timer resolution while input is being sent."""

    def __enter__(self):
        winmm.timeBeginPeriod(1)
        return self

    def __exit__(self, *exc):
        winmm.timeEndPeriod(1)
        return False


# -- foreground window and elevation --------------------------------------------

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY = 0x0008
TOKEN_ELEVATION_CLASS = 20
from dudecmd.system import GAME_EXE  # noqa: E402

kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
kernel32.QueryFullProcessImageNameW.argtypes = (
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
)
kernel32.GetCurrentProcess.restype = wintypes.HANDLE
advapi32.OpenProcessToken.argtypes = (
    wintypes.HANDLE,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.HANDLE),
)
advapi32.GetTokenInformation.argtypes = (
    wintypes.HANDLE,
    ctypes.c_int,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
)


VK_LWIN, VK_OEM_PERIOD = 0x5B, 0xBE


def open_emoji_picker() -> bool:
    """Win+. into whichever of our windows has focus (a note the player is typing in).
    A key press the player asked for, by clicking the note's emoji button."""
    try:
        for vk, up in ((VK_LWIN, False), (VK_OEM_PERIOD, False), (VK_OEM_PERIOD, True),
                       (VK_LWIN, True)):  # fmt: skip
            inp = INPUT(type=INPUT_KEYBOARD)
            inp.ki = KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP if up else 0, 0, INJECTED_TAG)
            _send(inp)
    except OSError:
        return False
    return True


def foreground_window() -> int:
    return user32.GetForegroundWindow() or 0


user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.IsWindow.argtypes = (wintypes.HWND,)
user32.IsWindow.restype = wintypes.BOOL


def focus_window(hwnd: int) -> bool:
    """Put a window back in front. Windows allows it while our own window is in front,
    which it is when a note's editing closes."""
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    return bool(user32.SetForegroundWindow(hwnd))


user32.AttachThreadInput.argtypes = (wintypes.DWORD, wintypes.DWORD, wintypes.BOOL)
user32.AttachThreadInput.restype = wintypes.BOOL
user32.BringWindowToTop.argtypes = (wintypes.HWND,)
user32.BringWindowToTop.restype = wintypes.BOOL


def mouse_button_down() -> bool:
    """Is a mouse button (left, right or middle) held down right now, anywhere?"""
    return any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (0x01, 0x02, 0x04))


def take_foreground(hwnd: int) -> bool:
    """Make one of our windows the one that gets the keyboard. Windows refuses a plain
    SetForegroundWindow from an app the player didn't just click (an overlay opened by
    voice, a hotkey or a macro pad button), so join the window in front's input for a
    moment, which lets it through. True only if ours really is in front now: if not,
    keys would still go to the game."""
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    front = foreground_window()
    if front == hwnd:
        return True
    ours = kernel32.GetCurrentThreadId()
    theirs = user32.GetWindowThreadProcessId(front, None) if front else 0
    joined = bool(theirs and theirs != ours and user32.AttachThreadInput(ours, theirs, True))
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if joined:
            user32.AttachThreadInput(ours, theirs, False)
    return foreground_window() == hwnd


def window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def process_image(pid: int) -> str | None:
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return None
    finally:
        kernel32.CloseHandle(h)


def _token_elevated(process_handle) -> bool | None:
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(process_handle, TOKEN_QUERY, ctypes.byref(token)):
        return None
    try:
        elevated = wintypes.DWORD()
        size = wintypes.DWORD()
        ok = advapi32.GetTokenInformation(
            token,
            TOKEN_ELEVATION_CLASS,
            ctypes.byref(elevated),
            ctypes.sizeof(elevated),
            ctypes.byref(size),
        )
        return bool(elevated.value) if ok else None
    finally:
        kernel32.CloseHandle(token)


def is_self_elevated() -> bool:
    return bool(_token_elevated(kernel32.GetCurrentProcess()))


def is_process_elevated(pid: int) -> bool:
    """A non-elevated app can't read an elevated process's token; treat that as elevated."""
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return True
    try:
        result = _token_elevated(h)
        return True if result is None else result
    finally:
        kernel32.CloseHandle(h)


def game_window_pid() -> int | None:
    """PID of the foreground window if it belongs to Star Citizen."""
    hwnd = foreground_window()
    if not hwnd:
        return None
    pid = window_pid(hwnd)
    image = process_image(pid)
    if image is None:
        # Can't even read the name: an elevated process. Check by window class/title.
        return pid if _looks_like_game_window(hwnd) else None
    return pid if os.path.basename(image).lower() == GAME_EXE else None


def _looks_like_game_window(hwnd: int) -> bool:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(hwnd, buf, 256)
    return buf.value.strip().lower().startswith("star citizen")


ADMIN_MESSAGE = "Run NOVA as administrator to match the game."
NOT_FOCUSED = "Star Citizen isn't the active window."


def game_focus_guard() -> str | None:
    """Guard for player.play: None when it's safe to send input to the game."""
    pid = game_window_pid()
    if pid is None:
        return NOT_FOCUSED
    if is_process_elevated(pid) and not is_self_elevated():
        return ADMIN_MESSAGE
    return None


def window_focus_guard(hwnd: int):
    """Guard that only allows input while a specific window (e.g. a test window) is focused."""

    def guard() -> str | None:
        return None if foreground_window() == hwnd else "Test window isn't focused."

    return guard


# -- is a process running, and the keyboard layout (Keybind Writer, Suggest a Keybind) --
TH32CS_SNAPPROCESS = 0x00000002


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = (
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_wchar * 260),
    )


kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
kernel32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
kernel32.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
kernel32.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
kernel32.K32EnumProcesses.argtypes = (
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
)
user32.GetKeyboardLayout.restype = ctypes.c_void_p
user32.GetKeyboardLayout.argtypes = (wintypes.DWORD,)
user32.VkKeyScanExW.restype = ctypes.c_short
user32.VkKeyScanExW.argtypes = (ctypes.c_wchar, ctypes.c_void_p)


def process_names() -> list[str]:
    """The file name of every running process ("StarCitizen.exe")."""
    return [name for _pid, name in _processes()]


def _processes() -> list[tuple[int, str]]:
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == wintypes.HANDLE(-1).value:
        return []
    names = []
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            names.append((entry.th32ProcessID, entry.szExeFile))
            ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snap)
    return names


def process_ids() -> list[int]:
    size = 4096
    while True:
        ids, got = (wintypes.DWORD * size)(), wintypes.DWORD()
        if not kernel32.K32EnumProcesses(ids, ctypes.sizeof(ids), ctypes.byref(got)):
            return []
        n = got.value // ctypes.sizeof(wintypes.DWORD)
        if n < size:
            return list(ids[:n])
        size *= 2


class ProcessWatch:
    """process_names() for a check that repeats. On a PC with 570 processes one of those
    took 85 ms of processor time, and this takes 5: Windows lists the IDs quickly, and only
    a new one has its name looked up. An ID can be used again for another process, so the
    whole list is read afresh every FRESH_S. Before writing to the game's files, ask
    process_names(), which is never out of date."""

    FRESH_S = 60.0

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._names: dict[int, str] = {}
        self._fresh_at: float | None = None

    def names(self) -> list[str]:
        now = time.monotonic()
        with self._lock:
            ids = process_ids()
            stale = self._fresh_at is None or now - self._fresh_at >= self.FRESH_S
            if not stale and ids:
                known = {i: self._names[i] for i in ids if i in self._names}
                for i in ids:
                    if i not in known:
                        image = process_image(i)
                        if image is None:  # not ours to open: only the full list names it
                            stale = True
                            break
                        known[i] = image.rpartition("\\")[2]
                self._names = known
            if stale or not ids:
                self._names = dict(_processes())
                for i in ids:  # gone by the time the list was read: don't ask again
                    self._names.setdefault(i, "")
                self._fresh_at = now
            return [n for n in self._names.values() if n]


processes = ProcessWatch()


# Characters that need AltGr (Ctrl + Alt) on layouts that have it: @ on German, € on
# French, { on Polish programmer's... A US layout types none of them with Ctrl + Alt.
_ALTGR_PROBES = "@€{}[]\\|~"


def keyboard_has_altgr() -> bool:
    """Does the keyboard layout in use have AltGr, so Right Alt sends Ctrl + Alt?"""
    thread = user32.GetWindowThreadProcessId(foreground_window(), None)
    hkl = user32.GetKeyboardLayout(thread) or user32.GetKeyboardLayout(0)
    for ch in _ALTGR_PROBES:
        r = user32.VkKeyScanExW(ch, hkl)
        if r != -1 and (r >> 8) & 0x06 == 0x06:  # needs Ctrl and Alt together
            return True
    return False
