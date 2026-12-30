"""The bundled TrackIR-compatible library, and pointing the game at it.

Star Citizen loads NPClient64.dll from the folder a registry value names, at startup
only. NOVA bundles opentrack's copy of that file, unchanged (the game won't keep any
other loaded: docs/HEAD_TRACKING.md). Installing sets that value to NOVA's folder and
remembers what was there, a real TrackIR or opentrack; removing puts it back. The game's
own folder is never touched.
"""

from __future__ import annotations

import hashlib
import shutil
import sys
from pathlib import Path

from dudecmd import system
from dudecmd.store import files

DLL_NAME = "NPClient64.dll"
# opentrack 2026.1.0's file. If this stops matching, the file was changed or damaged,
# and NOVA won't point the game at it.
DLL_SHA256 = "4304e6ad75da96295d55447463527eebf9c3eca1624c38263e4e3fa48df7ae6f"


def dll_folder() -> Path:
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else None
    return (base or Path(__file__).resolve().parents[2]) / "assets" / "headtrack"


def dll_ok(folder: Path | None = None) -> bool:
    path = (folder or dll_folder()) / DLL_NAME
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest() == DLL_SHA256
    except OSError:
        return False


def game_folder() -> Path:
    """The folder the game is pointed at. On Linux that's a copy in NOVA's settings
    folder, because Wine has to find it at the same path every time."""
    if system.COPY_HEAD_TRACKING_FILES:
        return files.data_root() / "headtrack"
    return dll_folder()


def _place_files(source: Path) -> Path:
    """Copy the DLL and its companions to game_folder() where that's a different place."""
    dest = game_folder()
    if dest == source or not system.COPY_HEAD_TRACKING_FILES:
        return source
    dest.mkdir(parents=True, exist_ok=True)
    for path in source.iterdir():
        if path.is_file():
            shutil.copy2(path, dest / path.name)
    return dest


def _as_value(folder: Path) -> str:
    return system.head_tracking_folder_text(folder)


def _same(a: str | None, b: str | None) -> bool:
    def norm(v):
        return (v or "").replace("\\", "/").rstrip("/").lower()

    return bool(a) and norm(a) == norm(b)


def _state_file() -> Path:
    return files.data_root() / "headtrack_install.json"


def installed(folder: Path | None = None) -> bool:
    """The game will load NOVA's copy the next time it starts."""
    return _same(system.trackir_library_folder(), _as_value(folder or game_folder()))


def install(folder: Path | None = None) -> str | None:
    """Point the game at the bundled DLL. Returns what was there before (None: nothing).
    Raises SystemProblem with a message for the player if it can't be done."""
    folder = folder or dll_folder()
    if not dll_ok(folder):
        raise system.SystemProblem(
            "NOVA's head tracking file is missing or damaged. Reinstall NOVA to restore it."
        )
    ours = _as_value(_place_files(folder))
    before = system.trackir_library_folder()
    if _same(before, ours):
        saved = files.read_json(_state_file()) or {}
        return saved.get("previous")
    # Remember what was there before anything changes, so a crash can't lose it.
    files.write_json(_state_file(), {"previous": before})
    system.set_trackir_library_folder(ours)
    return before


def remove(folder: Path | None = None) -> str | None:
    """Put back what was there before install(). Returns what the value is now. If
    something else has changed the value since, it's left alone."""
    saved = files.read_json(_state_file())
    now = system.trackir_library_folder()
    if _same(now, _as_value(folder or game_folder())):
        now = (saved or {}).get("previous")
        system.set_trackir_library_folder(now)
    for path in (_state_file(), _state_file().with_suffix(".json.bak")):
        path.unlink(missing_ok=True)
    return now
