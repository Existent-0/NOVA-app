"""Linux: the platform layer's Linux side. See dudecmd/system/__init__.py.

Star Citizen runs on Linux through Wine/Proton, so the game's files sit inside a Wine
prefix and its window is an X11 window (directly, or through XWayland).
"""

from __future__ import annotations

import contextlib
import logging
import os
import shlex
import subprocess
import sys
from pathlib import Path

log = logging.getLogger(__name__)

NAME = "Linux"
START_AT_LOGIN_LABEL = "Start when I log in"
EXAMPLE_GAME_FOLDER = (
    "~/Games/star-citizen/drive_c/Program Files/Roberts Space Industries/StarCitizen/LIVE"
)
IN_PLACE_UPDATES = False
DETACHED_FLAGS = 0

RSI_LIVE = Path("drive_c/Program Files/Roberts Space Industries/StarCitizen/LIVE")
DESKTOP_ID = "nova"
OLD_DESKTOP_ID = "void-command"  # its name until 0.16.1


# -- the process ---------------------------------------------------------------------------


def physical_cores() -> int:
    """Distinct (package, core) pairs in /proc/cpuinfo."""
    try:
        cores, package = set(), "0"
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            key, _, value = line.partition(":")
            key, value = key.strip(), value.strip()
            if key == "physical id":
                package = value
            elif key == "core id":
                cores.add((package, value))
        if cores:
            return len(cores)
    except OSError:
        pass
    return max(1, (os.cpu_count() or 2) // 2)


def lower_process_priority() -> None:
    """Keep recognition out of the game's way."""
    with contextlib.suppress(OSError):
        os.nice(5)


def raise_current_thread_priority() -> None:
    """Raising priority needs root on Linux; the listener and executor manage without."""


_LOCK_FD: int | None = None


def _runtime_dir() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp")  # noqa: S108


def single_instance(name: str = "nova") -> bool:
    """Only one copy may listen; two would both press keys for the same command."""
    import fcntl

    global _LOCK_FD
    path = _runtime_dir() / f"{name}-{os.getuid()}.lock"
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return False
    _LOCK_FD = fd
    return True


def instance_running(name: str = "nova") -> bool:
    """Another copy holds this name (single_instance), without taking it."""
    import fcntl

    path = _runtime_dir() / f"{name}-{os.getuid()}.lock"
    if not path.exists():
        return False
    fd = os.open(path, os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return True
    finally:
        os.close(fd)  # closing lets go of a lock we just took
    return False


def release_single_instance() -> None:
    global _LOCK_FD
    if _LOCK_FD is not None:
        os.close(_LOCK_FD)
        _LOCK_FD = None


def prepare_process() -> None:
    """Before Qt and the audio library load."""
    # Prefer X11 (XWayland on Wayland desktops) so the overlay can be placed and kept on
    # top, which Wayland doesn't allow apps to do.
    if os.environ.get("DISPLAY") and "QT_QPA_PLATFORM" not in os.environ:
        os.environ["QT_QPA_PLATFORM"] = "xcb"
    # An AppImage isn't installed, so the desktop portal doesn't know its app ID and Qt
    # prints a harmless "Failed to register with host portal" warning. Keep it quiet.
    rules = os.environ.get("QT_LOGGING_RULES", "")
    if "qt.qpa.services" not in rules:
        os.environ["QT_LOGGING_RULES"] = ";".join(filter(None, [rules, "qt.qpa.services=false"]))
    _use_bundled_portaudio()


def _use_bundled_portaudio() -> None:
    """The AppImage carries libportaudio; point the audio library at it."""
    bundle = getattr(sys, "_MEIPASS", None)
    if not bundle:
        return
    lib = next(Path(bundle).glob("libportaudio.so*"), None)
    if lib is None:
        return
    import ctypes.util

    original = ctypes.util.find_library

    def find_library(name):
        return str(lib) if name == "portaudio" else original(name)

    ctypes.util.find_library = find_library


def app_identity(app) -> None:
    """Match the .desktop file, so the dock shows the right name and icon."""
    app.setDesktopFileName(DESKTOP_ID)


# -- folders ------------------------------------------------------------------------------


def config_root() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def cache_root() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")


def documents_dir() -> Path:
    """XDG_DOCUMENTS_DIR from user-dirs.dirs (it's translated on non-English desktops)."""
    try:
        for line in (config_root() / "user-dirs.dirs").read_text().splitlines():
            if line.startswith("XDG_DOCUMENTS_DIR="):
                value = shlex.split(line.partition("=")[2])[0]
                path = Path(value.replace("$HOME", str(Path.home())))
                if path != Path.home():
                    return path
    except (OSError, ValueError, IndexError):
        pass
    return Path.home() / "Documents"


def game_folder_candidates() -> list[Path]:
    """Where the usual Linux setups put Star Citizen's Wine prefix: the LUG helper and
    Lutris (~/Games/star-citizen), plain Wine, and Steam's Proton prefixes."""
    home = Path.home()
    found = [
        home / "Games" / "star-citizen" / RSI_LIVE,
        home / ".wine" / RSI_LIVE,
    ]
    globs = [
        (home / "Games", f"*/{RSI_LIVE}"),
        (home / ".local/share/Steam/steamapps/compatdata", f"*/pfx/{RSI_LIVE}"),
        (home / ".steam/steam/steamapps/compatdata", f"*/pfx/{RSI_LIVE}"),
    ]
    for base, pattern in globs:
        with contextlib.suppress(OSError):
            found += [p for p in base.glob(pattern) if p not in found]
    return found


def _launch_command() -> str:
    appimage = os.environ.get("APPIMAGE")  # set by the AppImage runtime
    if appimage:
        return shlex.quote(appimage)
    if getattr(sys, "frozen", False):
        return shlex.quote(sys.executable)
    return f"{shlex.quote(sys.executable)} -m dudecmd.app"


def set_start_at_login(on: bool) -> None:
    """An autostart .desktop file, the freedesktop way (GNOME, KDE and others)."""
    path = config_root() / "autostart" / f"{DESKTOP_ID}.desktop"
    if not on:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=NOVA\n"
        f"Exec={_launch_command()} --minimized\n"
        "X-GNOME-Autostart-enabled=true\n",
        encoding="utf-8",
    )


def after_rename(old_name: str) -> None:
    """NOVA was never called Dude Command on Linux."""


def show_new_name(version: str, programs=None, desktop=None, uninstall_key=None) -> list[str]:
    """The AppImage carries its own name and icon. Only the autostart entry had the old
    name until 0.16.1: move it to the new one."""
    old = config_root() / "autostart" / f"{OLD_DESKTOP_ID}.desktop"
    if not old.is_file():
        return []
    try:
        old.unlink()
        set_start_at_login(True)
    except OSError:
        return []
    return ["autostart entry"]


# -- what the desktop says about the user's preferences -------------------------------------


def _gsetting(schema: str, key: str) -> str | None:
    try:
        out = subprocess.run(  # noqa: S603
            ["gsettings", "get", schema, key],  # noqa: S607
            capture_output=True,
            text=True,
            timeout=1,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def high_contrast_on() -> bool:
    return _gsetting("org.gnome.desktop.a11y.interface", "high-contrast") == "true"


def animations_on() -> bool:
    return _gsetting("org.gnome.desktop.interface", "enable-animations") != "false"


# -- the game window and input ------------------------------------------------------------


def _wayland_session() -> bool:
    return os.environ.get("XDG_SESSION_TYPE") == "wayland" or bool(
        os.environ.get("WAYLAND_DISPLAY")
    )


def focus_check_available() -> bool:
    """X11 sessions only: Wayland keeps other apps' windows private."""
    if _wayland_session() or not os.environ.get("DISPLAY"):
        return False
    from dudecmd.system import linux_x11

    return linux_x11.available()


def game_focused() -> bool | None:
    if not focus_check_available():
        return None
    from dudecmd.system import GAME_EXE, linux_x11

    try:
        return linux_x11.game_in_front(GAME_EXE)
    except Exception:
        log.debug("Couldn't check the active window", exc_info=True)
        return None


def game_running() -> bool:
    """Is Star Citizen running under Wine or Proton? Looks for StarCitizen.exe in every
    process's name and command line. Untested on a real Linux install."""
    from dudecmd.system import GAME_EXE

    proc = Path("/proc")
    for d in proc.iterdir() if proc.exists() else ():
        if not d.name.isdigit():
            continue
        try:
            comm = (d / "comm").read_text(errors="replace").strip().lower()
            if comm == GAME_EXE:
                return True
            cmd = (d / "cmdline").read_bytes().replace(b"\x00", b" ").decode(errors="replace")
        except OSError:
            continue
        if GAME_EXE in cmd.lower().replace("\\", "/"):
            return True
    return False


def game_up() -> bool:
    """game_running() for a check that repeats."""
    return game_running()


def gremlin_folder():
    """Joystick Gremlin is a Windows tool."""
    return None


def gremlin_running() -> bool | None:
    """Joystick Gremlin, vJoy and HidHide are Windows tools: None, can't tell."""
    return None


def keyboard_has_altgr() -> bool:
    """X11: asks setxkbmap. Most layouts but plain US use Right Alt as AltGr. Wayland or
    no setxkbmap: assume not. Untested on a real Linux install."""
    try:
        out = subprocess.run(
            ["setxkbmap", "-query"], capture_output=True, text=True, timeout=2, check=False
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    fields = dict(
        (k.strip(), v.strip()) for k, _, v in (line.partition(":") for line in out.splitlines())
    )
    layout = fields.get("layout", "").split(",")[0]
    variant = fields.get("variant", "").split(",")[0]
    options = fields.get("options", "")
    if not layout:
        return False
    return layout != "us" or "intl" in variant or "lv3:ralt_switch" in options


def make_sender(only_when_game_focused: bool):
    from dudecmd.system import linux_input

    guard = linux_input.focus_guard(game_focused) if only_when_game_focused else None
    return linux_input.UInputSender(), guard, contextlib.nullcontext


def active_window() -> int:
    """Not tracked here yet: the desktop gives focus back when the note's window lets go."""
    return 0


def focus_window(handle: int) -> bool:
    return False


def mouse_button_down() -> bool:
    """Not watched here: a panel closes when the desktop takes its focus away."""
    return False


def take_foreground(handle: int) -> bool:
    """The desktop decides, and Qt has already asked it: assume it listened."""
    return True


def open_emoji_picker() -> bool:
    """Desktops differ (GNOME: Ctrl+.; others have none). Not opened from here yet."""
    return False


def own_window_in_front() -> bool:
    """Keys can't be held back here (evdev reads the devices), so this never needs to."""
    return False


def cursor_position() -> tuple[int, int] | None:
    """X11 only: Wayland doesn't tell apps where the pointer is outside their windows."""
    if not focus_check_available():
        return None
    from dudecmd.system import linux_x11

    return linux_x11.pointer_position()


def char_key(ch: str) -> tuple[str, bool] | None:
    """US layout: uinput sends key positions, and the desktop's layout isn't asked."""
    from dudecmd.input.keymap import us_char_key

    return us_char_key(ch)


# -- pictures of the game, for screen reading ---------------------------------------------


def screen_capture_available() -> bool:
    return False  # not yet: X11 could, Wayland doesn't let apps see other windows


def grab_game_window(hide: tuple[int, ...] = (), area=None):
    return None


def input_hooks(callback):
    from dudecmd.system.linux_input import EvdevHooks

    return EvdevHooks(callback)


# -- head tracking --

CAMERA_API = "CAP_ANY"  # which of OpenCV's ways of opening a webcam to use


def list_cameras() -> list[tuple[str, str]]:
    """Linux numbers cameras with gaps (/dev/video0, video2...), which a plain list can't
    say, so the page keeps its numbered choices here."""
    return []


HEAD_POSE_SIZE = 108  # opentrack's block, read by its DLL
HEAD_POSE_FILE = "/dev/shm/nova-headtrack"
# The game's AppImage or checkout folder can move, and Wine has to find these files at
# the same path every time, so they're copied to NOVA's settings folder first.
COPY_HEAD_TRACKING_FILES = True
TRACKIR_KEY = r"Software\NaturalPoint\NATURALPOINT\NPClient Location"
BRIDGE_EXE = "nova-headtrack-bridge.exe"
_START_THE_GAME = (
    "Start Star Citizen first. NOVA sets head tracking up through the game's own Wine, "
    "and the game needs one restart after that."
)


def head_pose_memory():
    """A file in /dev/shm. The bridge (start_head_pose_bridge) copies it into the Wine
    shared memory the game's DLL reads."""
    import mmap

    fd = os.open(HEAD_POSE_FILE, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        os.ftruncate(fd, HEAD_POSE_SIZE)
        return mmap.mmap(fd, HEAD_POSE_SIZE)
    finally:
        os.close(fd)


def wine_path(path) -> str:
    """A Linux path the way a program under Wine names it."""
    return "Z:" + str(path).replace("/", "\\")


def head_tracking_folder_text(folder) -> str:
    """The folder as the registry value wants it: forward slashes, a slash at the end."""
    return "Z:" + str(folder).rstrip("/") + "/"


def _game_pid() -> int | None:
    from dudecmd.system import GAME_EXE

    proc = Path("/proc")
    for d in proc.iterdir() if proc.exists() else ():
        if not d.name.isdigit():
            continue
        try:
            comm = (d / "comm").read_text(errors="replace").strip().lower()
            cmd = (d / "cmdline").read_bytes().replace(b"\x00", b" ").decode(errors="replace")
        except OSError:
            continue
        if comm == GAME_EXE or GAME_EXE in cmd.lower().replace("\\", "/"):
            return int(d.name)
    return None


def _game_wine(pid: int | None = None, proc: Path = Path("/proc")) -> tuple[str, dict] | None:
    """(the Wine program the running game uses, its environment), so anything NOVA
    starts lands in the same Wine prefix and the same Wine server as the game."""
    pid = pid if pid is not None else _game_pid()
    if pid is None:
        return None
    try:
        raw = (proc / str(pid) / "environ").read_bytes()
    except OSError:
        return None
    env = dict(
        item.split("=", 1) for item in raw.decode(errors="replace").split("\x00") if "=" in item
    )
    loader = env.get("WINELOADER") or ""
    if not loader:
        with contextlib.suppress(OSError):
            exe = os.readlink(proc / str(pid) / "exe")
            loader = exe.removesuffix("-preloader")
    if not loader or "WINEPREFIX" not in env:
        return None
    env["WINEDEBUG"] = "-all"
    return loader, env


def _wine_prefix() -> Path | None:
    """The game's Wine prefix: the running game's, or else the one around the game folder."""
    game = _game_wine()
    if game:
        return Path(game[1]["WINEPREFIX"])
    for folder in game_folder_candidates():
        if folder.is_dir():
            for parent in folder.parents:
                if parent.name == "drive_c":
                    return parent.parent
    return None


def _read_user_reg(text: str, key: str, name: str) -> str | None:
    """One string value from the text of a Wine prefix's user.reg."""
    section = "[" + key.replace("\\", "\\\\").lower() + "]"
    inside = False
    for line in text.splitlines():
        if line.startswith("["):
            inside = line.lower().startswith(section)
        elif inside and line.lower().startswith(f'"{name.lower()}"="'):
            value = line.split("=", 1)[1].strip()[1:-1]
            return value.replace("\\\\", "\\").replace('\\"', '"') or None
    return None


def trackir_library_folder() -> str | None:
    prefix = _wine_prefix()
    if prefix is None:
        return None
    try:
        text = (prefix / "user.reg").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return _read_user_reg(text, TRACKIR_KEY, "Path")


def set_trackir_library_folder(folder: str | None) -> None:
    """Through the game's own Wine, so the game has to be running. None removes it."""
    from dudecmd.system.events import SystemProblem

    game = _game_wine()
    if game is None:
        if folder is None and trackir_library_folder() is None:
            return
        raise SystemProblem(_START_THE_GAME)
    loader, env = game
    key = "HKCU\\" + TRACKIR_KEY
    if folder is None:
        cmd = [loader, "reg", "delete", key, "/v", "Path", "/f"]
    else:
        cmd = [loader, "reg", "add", key, "/v", "Path", "/t", "REG_SZ", "/d", folder, "/f"]
    try:
        done = subprocess.run(cmd, env=env, capture_output=True, timeout=60)  # noqa: S603
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SystemProblem(f"Wine wouldn't let NOVA set up head tracking ({e}).") from e
    if done.returncode != 0 and folder is not None:
        raise SystemProblem("Wine wouldn't let NOVA set up head tracking.")


def start_head_pose_bridge(folder):
    """Start the bridge in the game's Wine prefix. `folder` holds the bridge program.
    Returns the process (stop it with terminate()), or None when the game isn't running."""
    game = _game_wine()
    if game is None:
        return None
    loader, env = game
    cmd = [loader, wine_path(Path(folder) / BRIDGE_EXE), wine_path(HEAD_POSE_FILE)]
    try:
        return subprocess.Popen(  # noqa: S603
            cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
    except OSError:
        log.warning("Couldn't start the head tracking bridge", exc_info=True)
        return None


def opentrack_running() -> bool:
    """opentrack writes to the same shared memory NOVA's head tracking does."""
    proc = Path("/proc")
    for d in proc.iterdir() if proc.exists() else ():
        if d.name.isdigit():
            with contextlib.suppress(OSError):
                if (d / "comm").read_text(errors="replace").strip().lower() == "opentrack":
                    return True
    return False
