"""Everything that differs between Windows and Linux, behind one set of names.

The rest of NOVA imports from here and never checks which system it's on,
so a new feature or fix works on both without extra work. Only this package (and the
Windows-only updater, update/swap.py) may use sys.platform, ctypes.windll or winreg;
tests/test_system.py fails the build if anything else does.

When a feature needs something new from the system, add it to both windows.py and
linux.py with the same name, then use it from here.
"""

from __future__ import annotations

import sys

from dudecmd.system.events import HookEvent, SystemProblem

IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")

if IS_WINDOWS:
    from dudecmd.system import windows as _impl
else:
    from dudecmd.system import linux as _impl

NAME = _impl.NAME
GAME_EXE = "starcitizen.exe"

# Labels and examples that name the system.
START_AT_LOGIN_LABEL = _impl.START_AT_LOGIN_LABEL
EXAMPLE_GAME_FOLDER = _impl.EXAMPLE_GAME_FOLDER
# Windows updates in place (only the changed parts). Elsewhere the app points to the
# new download instead.
IN_PLACE_UPDATES = _impl.IN_PLACE_UPDATES
DETACHED_FLAGS = _impl.DETACHED_FLAGS  # subprocess.Popen creationflags for a separate process

# -- the process --
physical_cores = _impl.physical_cores
lower_process_priority = _impl.lower_process_priority
raise_current_thread_priority = _impl.raise_current_thread_priority
single_instance = _impl.single_instance
release_single_instance = _impl.release_single_instance
instance_running = _impl.instance_running  # another copy holds that name, checked only
prepare_process = _impl.prepare_process  # very first thing in main(), before Qt
app_identity = _impl.app_identity  # once the QApplication exists

# -- folders --
config_root = _impl.config_root  # settings, cache and logs go in config_root()/NOVA
cache_root = _impl.cache_root  # update downloads
documents_dir = _impl.documents_dir
game_folder_candidates = _impl.game_folder_candidates
set_start_at_login = _impl.set_start_at_login
show_new_name = _impl.show_new_name  # shortcuts and the Apps entry from before the rename
after_rename = _impl.after_rename  # move the old "Dude Command" autostart entry

# -- what the system says about the user's preferences --
high_contrast_on = _impl.high_contrast_on
animations_on = _impl.animations_on

# -- the game window and input --
game_focused = _impl.game_focused  # True / False, or None when the system can't tell
focus_check_available = _impl.focus_check_available
game_running = _impl.game_running  # () -> is Star Citizen running
game_up = _impl.game_up  # () -> the same for a check that repeats: cheap, a minute behind at worst
gremlin_running = _impl.gremlin_running  # () -> Joystick Gremlin running, None off Windows
gremlin_folder = _impl.gremlin_folder  # () -> Path of Gremlin's settings and log, or None
keyboard_has_altgr = _impl.keyboard_has_altgr  # () -> Right Alt is AltGr on this layout
make_sender = _impl.make_sender  # (only_when_game_focused) -> (sender, guard, timer)
input_hooks = _impl.input_hooks  # (callback(HookEvent)) -> object with start()/stop()
active_window = _impl.active_window  # () -> handle of the window in front (0: unknown)
focus_window = _impl.focus_window  # (handle) -> True if it's in front again
mouse_button_down = _impl.mouse_button_down  # () -> a mouse button is held, anywhere
take_foreground = _impl.take_foreground  # (our handle) -> True if it gets the keyboard now
open_emoji_picker = _impl.open_emoji_picker  # the system's emoji picker, into our window
own_window_in_front = _impl.own_window_in_front  # one of NOVA's windows is active
cursor_position = _impl.cursor_position  # () -> (x, y) screen pixels, or None
char_key = _impl.char_key  # (character) -> (key token, with Shift), or None

# -- pictures of the game window (screen reading) --
screen_capture_available = _impl.screen_capture_available
# (hide=overlay window ids) -> (RGB picture, (x, y) on screen), or None if the game isn't
# the active window. Safe from any thread.
grab_game_window = _impl.grab_game_window

# -- head tracking --
# () -> the block of shared memory opentrack's NPClient64.dll reads, as a writable buffer
head_pose_memory = _impl.head_pose_memory
# The folder the game loads its TrackIR library from: () -> str or None, and (str or None)
trackir_library_folder = _impl.trackir_library_folder
set_trackir_library_folder = _impl.set_trackir_library_folder
# (folder) -> the text the registry value takes for it
head_tracking_folder_text = _impl.head_tracking_folder_text
# True where the DLL has to be copied to a folder that never moves before the game is told
COPY_HEAD_TRACKING_FILES = _impl.COPY_HEAD_TRACKING_FILES
# (folder with the bridge program) -> a process to terminate() later, or None if not needed
start_head_pose_bridge = _impl.start_head_pose_bridge
opentrack_running = _impl.opentrack_running  # () -> opentrack is using the same memory
CAMERA_API = _impl.CAMERA_API  # the name of the OpenCV constant for opening a webcam
# () -> [(name, ID)] in OpenCV's order, or [] where the system can't say
list_cameras = _impl.list_cameras


def recognition_threads() -> int:
    """4, or half the physical cores, whichever is lower."""
    return max(1, min(4, physical_cores() // 2))


__all__ = [
    "HookEvent",
    "SystemProblem",
    "IS_WINDOWS",
    "IS_LINUX",
    "NAME",
    "recognition_threads",
]
