"""Windows low-level keyboard/mouse hooks on their own message-loop thread.

Hooks observe: every event is passed on, so input still reaches the game. The one
exception: the keyboard callback may return True to hold a key back, which the trigger
source does only for its own keys while a note of ours is being typed in (so a Caps Lock
push-to-talk doesn't flip caps in the note). Events we injected ourselves carry
INJECTED_TAG in dwExtraInfo.
"""

from __future__ import annotations

import ctypes
import threading
import time
from collections.abc import Callable
from ctypes import wintypes

from dudecmd.system.events import HookEvent
from dudecmd.system.windows_input import INJECTED_TAG

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
WM_QUIT = 0x0012
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x100, 0x101, 0x104, 0x105
LLKHF_EXTENDED = 0x01
LLKHF_INJECTED = 0x10
LLMHF_INJECTED = 0x01
_MOUSE_MSGS = {
    0x201: (1, True),
    0x202: (1, False),
    0x204: (2, True),
    0x205: (2, False),
    0x207: (3, True),
    0x208: (3, False),
    0x20B: (None, True),  # X button: which one is in mouseData
    0x20C: (None, False),
}
WM_MOUSEWHEEL = 0x20A

LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD)
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = (wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = (wintypes.HHOOK,)
user32.GetMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT,
                               wintypes.UINT)  # fmt: skip
user32.PostThreadMessageW.argtypes = (wintypes.DWORD, wintypes.UINT, wintypes.WPARAM,
                                      wintypes.LPARAM)  # fmt: skip
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
user32.SetThreadDpiAwarenessContext.argtypes = (ctypes.c_void_p,)
user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p


__all__ = ["HookEvent", "LowLevelHooks"]


class LowLevelHooks:
    """Start with start(), stop with stop(). Callback runs on the hook thread: keep it fast."""

    def __init__(self, callback: Callable[[HookEvent], None], *, keyboard=True, mouse=True):
        self.callback = callback
        self.keyboard = keyboard
        self.mouse = mouse
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._error: OSError | None = None
        # Keep references so the C callbacks aren't garbage-collected.
        self._kb_proc = HOOKPROC(self._on_keyboard)
        self._ms_proc = HOOKPROC(self._on_mouse)
        self._hooks: list[int] = []

    def _on_keyboard(self, code, wparam, lparam):
        hold = False
        if code >= 0:
            try:
                k = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                hold = (
                    self.callback(
                        HookEvent(
                            "key",
                            wparam in (WM_KEYDOWN, WM_SYSKEYDOWN),
                            time.perf_counter(),
                            scan=k.scanCode,
                            extended=bool(k.flags & LLKHF_EXTENDED),
                            vk=k.vkCode,
                            injected=bool(k.flags & LLKHF_INJECTED),
                            ours=k.dwExtraInfo == INJECTED_TAG,
                        )
                    )
                    is True
                )
            except Exception:  # never let an error break system input
                hold = False
        if hold:
            return 1  # held back: no other app (or the system's Caps Lock) sees it
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _on_mouse(self, code, wparam, lparam):
        if code >= 0:
            try:
                m = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                hi = (m.mouseData >> 16) & 0xFFFF
                common = {
                    "injected": bool(m.flags & LLMHF_INJECTED),
                    "ours": m.dwExtraInfo == INJECTED_TAG,
                }
                if wparam in _MOUSE_MSGS:
                    button, down = _MOUSE_MSGS[wparam]
                    if button is None:
                        button = 3 + hi  # XBUTTON1 -> 4, XBUTTON2 -> 5
                    self.callback(HookEvent("mouse", down, time.perf_counter(), button=button,
                                            x=m.pt.x, y=m.pt.y, **common))  # fmt: skip
                elif wparam == WM_MOUSEWHEEL:
                    delta = hi - 0x10000 if hi & 0x8000 else hi
                    self.callback(HookEvent("wheel", True, time.perf_counter(),
                                            wheel=1 if delta > 0 else -1, **common))  # fmt: skip
            except Exception:
                pass
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _run(self):
        from dudecmd.system.windows import raise_current_thread_priority

        # The process runs below normal priority; Windows silently drops hooks that
        # answer too slowly, so this thread gets top priority.
        raise_current_thread_priority()
        # Pointer positions in real screen pixels, the same ones mouse steps play back to.
        user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        self._thread_id = kernel32.GetCurrentThreadId()
        module = kernel32.GetModuleHandleW(None)
        if self.keyboard:
            h = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kb_proc, module, 0)
            if not h:
                self._error = ctypes.WinError(ctypes.get_last_error())
            self._hooks.append(h)
        if self.mouse:
            h = user32.SetWindowsHookExW(WH_MOUSE_LL, self._ms_proc, module, 0)
            if not h:
                self._error = ctypes.WinError(ctypes.get_last_error())
            self._hooks.append(h)
        self._ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass
        for h in self._hooks:
            if h:
                user32.UnhookWindowsHookEx(h)
        self._hooks.clear()

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="hook-thread", daemon=True)
        self._thread.start()
        self._ready.wait(5)
        if self._error:
            raise self._error

    def stop(self) -> None:
        if self._thread and self._thread.is_alive():
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            self._thread.join(2)
