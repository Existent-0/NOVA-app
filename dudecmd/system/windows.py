"""Windows: the platform layer's Windows side. See dudecmd/system/__init__.py."""

from __future__ import annotations

import contextlib
import ctypes
import logging
import os
import string
import subprocess
import sys
import time
from pathlib import Path

log = logging.getLogger(__name__)

NAME = "Windows"
START_AT_LOGIN_LABEL = "Start with Windows"
EXAMPLE_GAME_FOLDER = r"C:\Program Files\Roberts Space Industries\StarCitizen\LIVE"
IN_PLACE_UPDATES = True
DETACHED_FLAGS = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP

BELOW_NORMAL_PRIORITY_CLASS = 0x4000
THREAD_PRIORITY_HIGHEST = 2
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


# -- the process ---------------------------------------------------------------------------


def physical_cores() -> int:
    try:
        return _win_physical_cores()
    except OSError:
        return max(1, (os.cpu_count() or 2) // 2)


def _win_physical_cores() -> int:
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    relation_processor_core = 0
    size = wintypes.DWORD(0)
    kernel32.GetLogicalProcessorInformationEx(relation_processor_core, None, ctypes.byref(size))
    buf = ctypes.create_string_buffer(size.value)
    if not kernel32.GetLogicalProcessorInformationEx(
        relation_processor_core, buf, ctypes.byref(size)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    count, offset = 0, 0
    while offset < size.value:
        # SYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX: Relationship (DWORD), Size (DWORD), ...
        rel, rec_size = (
            ctypes.c_uint32.from_buffer(buf, offset).value,
            ctypes.c_uint32.from_buffer(buf, offset + 4).value,
        )
        if rel == relation_processor_core:
            count += 1
        offset += rec_size
    return max(1, count)


def lower_process_priority() -> None:
    """Keep recognition out of the game's way."""
    k = ctypes.WinDLL("kernel32")
    k.GetCurrentProcess.restype = ctypes.c_void_p
    k.SetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess()), BELOW_NORMAL_PRIORITY_CLASS)


def raise_current_thread_priority() -> None:
    """For time-critical threads (input hooks, the key executor)."""
    k = ctypes.WinDLL("kernel32")
    k.GetCurrentThread.restype = ctypes.c_void_p
    k.SetThreadPriority(ctypes.c_void_p(k.GetCurrentThread()), THREAD_PRIORITY_HIGHEST)


_MUTEX = None


def single_instance(name: str = r"Local\NOVAVoice") -> bool:
    """Only one copy may listen; two would both press keys for the same command.

    Shared by the window and the command-line tool. True when we are the only copy.
    """
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    global _MUTEX
    _MUTEX = kernel32.CreateMutexW(None, False, name)
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


def instance_running(name: str = r"Local\NOVAVoice") -> bool:
    """Another copy holds this name (single_instance), without taking it."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenMutexW.restype = ctypes.c_void_p
    handle = kernel32.OpenMutexW(0x00100000, False, name)  # SYNCHRONIZE
    if not handle:
        return False
    kernel32.CloseHandle(ctypes.c_void_p(handle))
    return True


def release_single_instance() -> None:
    """Let a new copy start (Restart Now in Settings)."""
    global _MUTEX
    if _MUTEX:
        ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(_MUTEX))
        _MUTEX = None


def prepare_process() -> None:
    pass


def app_identity(app) -> None:
    """Own taskbar button and icon, not python.exe's."""
    # The ID the installer's shortcuts carry. It's from before the rename and never shown;
    # shortcuts updated in place keep it, and a new one would split them from the window.
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Existent0.VoidCommand")


# -- folders ------------------------------------------------------------------------------


def config_root() -> Path:
    return Path(os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming"))


def cache_root() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local"))


def documents_dir() -> Path:
    """The user's Documents folder (wherever Windows has moved it, e.g. into OneDrive)."""
    try:
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [
                ("d1", wintypes.DWORD),
                ("d2", wintypes.WORD),
                ("d3", wintypes.WORD),
                ("d4", ctypes.c_ubyte * 8),
            ]

        # FOLDERID_Documents {FDD39AD0-238F-46AF-ADB4-6C85480369C7}
        fid = GUID(
            0xFDD39AD0,
            0x238F,
            0x46AF,
            (ctypes.c_ubyte * 8)(0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7),
        )
        out = ctypes.c_wchar_p()
        shell32 = ctypes.windll.shell32
        if shell32.SHGetKnownFolderPath(ctypes.byref(fid), 0, None, ctypes.byref(out)) == 0:
            path = out.value
            ctypes.windll.ole32.CoTaskMemFree(out)
            if path:
                return Path(path)
    except Exception:  # noqa: S110 - fall back to the usual place
        pass
    return Path.home() / "Documents"


GAME_FOLDERS = (
    r"Program Files\Roberts Space Industries\StarCitizen\LIVE",
    r"Roberts Space Industries\StarCitizen\LIVE",
    r"StarCitizen\LIVE",
    r"Games\StarCitizen\LIVE",
    r"Games\Roberts Space Industries\StarCitizen\LIVE",
)


def game_folder_candidates() -> list[Path]:
    """Common install locations on every drive."""
    return [Path(f"{d}:\\") / rel for d in string.ascii_uppercase[2:] for rel in GAME_FOLDERS]


RUN_NAME = "NOVA"  # the "Start with Windows" entry
OLD_RUN_NAME = "VoidCommand"  # its name until 0.16.1


def set_start_at_login(on: bool) -> None:
    """HKCU Run entry for this user only."""
    import winreg

    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE)
    with key:
        if on:
            exe = sys.executable if getattr(sys, "frozen", False) else sys.argv[0]
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, f'"{exe}" --minimized')
        for name in [OLD_RUN_NAME] if on else [RUN_NAME, OLD_RUN_NAME]:
            try:
                winreg.DeleteValue(key, name)
            except FileNotFoundError:
                pass


def after_rename(old_name: str) -> None:
    """Move the "Start with Windows" entry to the new name."""
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE
        ) as key:
            try:
                value, kind = winreg.QueryValueEx(key, old_name)
            except FileNotFoundError:
                return
            winreg.SetValueEx(key, RUN_NAME, 0, kind, value)
            winreg.DeleteValue(key, old_name)
    except OSError:
        pass


# The installer's AppId (packaging/installer.iss), as Windows' list of apps keys it.
UNINSTALL_KEY = (
    r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    r"\{9BDE8A4A-24B9-4567-863D-9044E42D030E}_is1"
)


def _desktop() -> Path | None:
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders",
        ) as key:
            return Path(winreg.QueryValueEx(key, "Desktop")[0])
    except OSError:
        return None


def show_new_name(
    version: str,
    programs: Path | None = None,
    desktop: Path | None = None,
    uninstall_key: str | None = UNINSTALL_KEY,
) -> list[str]:
    """NOVA was called Void Command until 0.16. An update in place doesn't run the
    installer, so rename what it made: the Start menu shortcut and its folder, the desktop
    shortcut, and the name and version in Windows' list of apps. Pinned taskbar shortcuts
    are left alone (renaming one unpins it). Safe to call every start. Returns what moved."""
    done: list[str] = []
    if programs is None:
        appdata = os.environ.get("APPDATA")
        programs = Path(appdata) / "Microsoft/Windows/Start Menu/Programs" if appdata else None
    if desktop is None:
        desktop = _desktop()
    moves = []
    if programs is not None:
        moves.append(
            (programs / "Void Command" / "Void Command.lnk", programs / "NOVA" / "NOVA.lnk")
        )
    if desktop is not None:
        moves.append((desktop / "Void Command.lnk", desktop / "NOVA.lnk"))
    for old, new in moves:
        try:
            if not old.is_file():
                continue
            if new.exists():
                old.unlink()  # the installer already made the new one
            else:
                new.parent.mkdir(parents=True, exist_ok=True)
                old.replace(new)
            done.append(new.name)
            if old.parent.name == "Void Command" and not any(old.parent.iterdir()):
                old.parent.rmdir()
        except OSError:
            log.debug("Couldn't rename %s", old, exc_info=True)
    if uninstall_key:
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, uninstall_key, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE
            ) as key:
                try:  # only the entry for this copy, not one installed somewhere else
                    where = winreg.QueryValueEx(key, "InstallLocation")[0]
                except FileNotFoundError:
                    where = ""
                if where and getattr(sys, "frozen", False):
                    here = Path(sys.executable).parent
                    if Path(where.rstrip("\\")).resolve() != here.resolve():
                        raise FileNotFoundError(where)
                name = f"NOVA {version}"
                if winreg.QueryValueEx(key, "DisplayName")[0] != name:
                    winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, name)
                    winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, version)
                    done.append("Apps list")
                try:
                    icon = winreg.QueryValueEx(key, "DisplayIcon")[0]
                except FileNotFoundError:
                    icon = ""
                if (
                    getattr(sys, "frozen", False)
                    and icon.lower().strip('"')
                    == str(Path(sys.executable).with_name(OLD_EXE)).lower()
                ):
                    winreg.SetValueEx(key, "DisplayIcon", 0, winreg.REG_SZ, sys.executable)
        except OSError:
            pass  # not installed with the installer (a portable copy, or a dev run)
    done += _onto_new_exe(programs, desktop)
    return done


OLD_EXE, NEW_EXE = "VoidCommand.exe", "NOVA.exe"  # the program's name until 0.16.1, and now


def _onto_new_exe(programs: Path | None, desktop: Path | None) -> list[str]:
    """NOVA.exe was VoidCommand.exe until 0.16.1. Point what started the old name at the
    new one (the shortcuts, pinned ones too, and the Start with Windows entry), then remove
    the small VoidCommand.exe that bridged the first start. Only for the installed app."""
    if not getattr(sys, "frozen", False):
        return []
    exe = Path(sys.executable)
    if exe.name.lower() != NEW_EXE.lower():
        return []
    done: list[str] = []
    links: list[Path] = []
    for folder in (programs / "NOVA" if programs else None, desktop):
        if folder is not None:
            links.append(folder / "NOVA.lnk")
    appdata = os.environ.get("APPDATA")
    if appdata:
        pinned = Path(appdata) / "Microsoft/Internet Explorer/Quick Launch/User Pinned"
        for sub in ("TaskBar", "StartMenu"):
            with contextlib.suppress(OSError):
                links += sorted((pinned / sub).glob("*.lnk"))
    old = exe.with_name(OLD_EXE)
    for link in links:
        try:
            if link.is_file() and _retarget(link, old, exe):
                done.append(link.name)
        except OSError:
            log.debug("Couldn't point %s at %s", link, exe, exc_info=True)
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE
        ) as key:
            try:
                value = winreg.QueryValueEx(key, OLD_RUN_NAME)[0]
            except FileNotFoundError:
                value = ""
            if str(old).lower() in str(value).lower():  # this install's entry, not another's
                winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, f'"{exe}" --minimized')
                winreg.DeleteValue(key, OLD_RUN_NAME)
                done.append("Start with Windows")
    except OSError:
        pass
    if old.exists():
        for _ in range(20):  # the bridge may still be closing
            try:
                old.unlink()
                done.append(OLD_EXE + " removed")
                break
            except PermissionError:
                time.sleep(0.25)
            except OSError:
                break
    return done


def _retarget(link: Path, old: Path, new: Path) -> bool:
    """If the shortcut starts `old`, make it start `new` (and take its icon from it).
    Loads and saves the shortcut in place, so everything else in it is kept: its ID for
    the taskbar, its working folder, its pin. True when it changed."""
    from ctypes import (
        HRESULT,
        POINTER,
        WINFUNCTYPE,
        byref,
        c_int,
        c_void_p,
        create_unicode_buffer,
        wintypes,
    )

    ole32 = ctypes.windll.ole32
    started = ole32.CoInitializeEx(None, 2) in (0, 1)  # COINIT_APARTMENTTHREADED

    def guid(text: str):
        g = (ctypes.c_byte * 16)()
        ole32.CLSIDFromString(ctypes.c_wchar_p(text), byref(g))
        return g

    def call(obj, index, argtypes, *values):
        vtbl = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
        fn = WINFUNCTYPE(HRESULT, c_void_p, *argtypes)(vtbl[index])
        return fn(obj, *values)

    link_obj = c_void_p()
    persist = c_void_p()
    try:
        ole32.CoCreateInstance(
            byref(guid("{00021401-0000-0000-C000-000000000046}")), None, 1,
            byref(guid("{000214F9-0000-0000-C000-000000000046}")), byref(link_obj),
        )  # fmt: skip
        if not link_obj:
            return False
        call(link_obj, 0, [c_void_p, c_void_p],
             byref(guid("{0000010b-0000-0000-C000-000000000046}")), byref(persist))  # fmt: skip
        if not persist:
            return False
        call(persist, 5, [wintypes.LPCWSTR, wintypes.DWORD], str(link), 2)  # Load, read/write
        path = create_unicode_buffer(32768)
        call(link_obj, 3, [wintypes.LPWSTR, c_int, c_void_p, wintypes.DWORD],
             path, len(path), None, 0x4)  # GetPath, SLGP_RAWPATH  # fmt: skip
        if path.value.lower() != str(old).lower():
            return False
        call(link_obj, 20, [wintypes.LPCWSTR], str(new))  # SetPath
        icon = create_unicode_buffer(32768)
        index = c_int(0)
        call(link_obj, 16, [wintypes.LPWSTR, c_int, POINTER(c_int)], icon, len(icon), byref(index))
        if icon.value.lower() in ("", str(old).lower()):
            call(link_obj, 17, [wintypes.LPCWSTR, c_int], str(new), index.value)
        call(persist, 6, [wintypes.LPCWSTR, wintypes.BOOL], None, True)  # Save in place
        return True
    finally:
        for obj in (persist, link_obj):
            if obj:
                call(obj, 2, [])  # Release
        if started:
            ole32.CoUninitialize()


# -- what Windows says about the user's preferences -----------------------------------------


def high_contrast_on() -> bool:
    """Windows' own High Contrast (Contrast Themes) is on."""
    try:
        from ctypes import wintypes

        class HIGHCONTRAST(ctypes.Structure):  # noqa: N801 - Windows name
            _fields_ = [
                ("cbSize", wintypes.UINT),
                ("dwFlags", wintypes.DWORD),
                ("lpszDefaultScheme", wintypes.LPWSTR),
            ]

        hc = HIGHCONTRAST()
        hc.cbSize = ctypes.sizeof(HIGHCONTRAST)
        SPI_GETHIGHCONTRAST = 0x0042  # noqa: N806
        if ctypes.windll.user32.SystemParametersInfoW(
            SPI_GETHIGHCONTRAST, hc.cbSize, ctypes.byref(hc), 0
        ):
            return bool(hc.dwFlags & 0x1)  # HCF_HIGHCONTRASTON
    except Exception:
        log.debug("Couldn't ask Windows about high contrast", exc_info=True)
    return False


def animations_on() -> bool:
    """Windows › Accessibility › Visual effects › Animation effects."""
    try:
        on = ctypes.c_int(1)
        SPI_GETCLIENTAREAANIMATION = 0x1042  # noqa: N806
        if ctypes.windll.user32.SystemParametersInfoW(
            SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(on), 0
        ):
            return bool(on.value)
    except Exception:
        log.debug("Couldn't ask Windows about animations", exc_info=True)
    return True


# -- the game window and input ------------------------------------------------------------


def focus_check_available() -> bool:
    return True


def game_focused() -> bool:
    from dudecmd.system import GAME_EXE
    from dudecmd.system import windows_input as ws

    image = ws.process_image(ws.window_pid(ws.foreground_window())) or ""
    return os.path.basename(image).lower() == GAME_EXE


def game_running() -> bool:
    """Is Star Citizen running? (It keeps the binds in memory and writes them back when
    it closes, so the keybind writer waits for it.)"""
    from dudecmd.system import GAME_EXE
    from dudecmd.system import windows_input as ws

    return any(n.lower() == GAME_EXE for n in ws.process_names())


def gremlin_folder():
    """Joystick Gremlin's own folder (its settings and system.log), or None."""
    from pathlib import Path

    p = Path.home() / "Joystick Gremlin"
    return p if p.is_dir() else None


def gremlin_running() -> bool | None:
    """Is Joystick Gremlin running? (joystick_gremlin.exe, any version)"""
    from dudecmd.system import windows_input as ws

    try:
        return any("gremlin" in n.lower() for n in ws.process_names())
    except OSError:
        return None


def keyboard_has_altgr() -> bool:
    from dudecmd.system import windows_input as ws

    try:
        return ws.keyboard_has_altgr()
    except OSError:
        return False


def active_window() -> int:
    """The window in front, to give focus back to later (an interactive overlay)."""
    from dudecmd.system import windows_input as ws

    return ws.foreground_window()


def open_emoji_picker() -> bool:
    from dudecmd.system import windows_input as ws

    return ws.open_emoji_picker()


def own_window_in_front() -> bool:
    """Is one of NOVA's own windows the active one?"""
    from dudecmd.system import windows_input as ws

    return ws.window_pid(ws.foreground_window()) == os.getpid()


def focus_window(handle: int) -> bool:
    from dudecmd.system import windows_input as ws

    return ws.focus_window(handle)


def mouse_button_down() -> bool:
    from dudecmd.system import windows_input as ws

    return ws.mouse_button_down()


def take_foreground(handle: int) -> bool:
    from dudecmd.system import windows_input as ws

    return ws.take_foreground(handle)


def make_sender(only_when_game_focused: bool):
    from dudecmd.system import windows_input as ws

    guard = ws.game_focus_guard if only_when_game_focused else None
    return ws.WindowsSender(), guard, ws.HighResolutionTimer


def cursor_position() -> tuple[int, int] | None:
    from dudecmd.system import windows_input as ws

    return ws.cursor_position()


def char_key(ch: str) -> tuple[str, bool] | None:
    from dudecmd.input.keymap import us_char_key
    from dudecmd.system import windows_input as ws

    if ch == " ":
        return "space", False
    try:
        return ws.char_key(ch)
    except OSError:
        return us_char_key(ch)


# -- pictures of the game, for screen reading ---------------------------------------------


def screen_capture_available() -> bool:
    return True


def grab_game_window(hide: tuple[int, ...] = (), area=None):
    """(picture, (x, y), (width, height)) of the game window's inside, if the game is the
    active window: where the picture starts on screen, and the whole window's size.

    `area` is (left, top, width, height) as fractions of the window, to grab just part of
    it (less to copy, less to read). The windows in `hide` (the overlays) are painted
    over, so they're never read."""
    from dudecmd.system import windows_capture as wc

    if not game_focused():
        return None
    rect = wc.client_rect(wc.foreground_window())
    if rect is None:
        return None
    x, y, full_w, full_h = rect
    w, h = full_w, full_h
    if area is not None:
        fx, fy, fw, fh = area
        x0, y0 = round(fx * full_w), round(fy * full_h)
        x1, y1 = round((fx + fw) * full_w), round((fy + fh) * full_h)
        x0, y0 = max(0, min(full_w - 1, x0)), max(0, min(full_h - 1, y0))
        x, y, w, h = x + x0, y + y0, max(1, min(full_w, x1) - x0), max(1, min(full_h, y1) - y0)
    image = wc.grab(x, y, w, h)
    if image is None:
        return None
    for hwnd in hide:
        r = wc.window_rect(hwnd)
        if r is None:
            continue
        rx, ry, rw, rh = r
        x0, y0 = max(0, rx - x), max(0, ry - y)
        x1, y1 = min(w, rx - x + rw), min(h, ry - y + rh)
        if x1 > x0 and y1 > y0:
            image[y0:y1, x0:x1] = 0
    return image, (x, y), (full_w, full_h)


def input_hooks(callback):
    from dudecmd.system.windows_hooks import LowLevelHooks

    return LowLevelHooks(callback, keyboard=True, mouse=True)
