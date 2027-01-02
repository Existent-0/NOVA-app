"""NOVAUpdater: swaps files once NOVA has quit, then starts it again.

Runs as its own small program (built separately, standard library only), started by the
app with the path to a pending.json it wrote:

    NOVAUpdater.exe <path to pending.json>

action "update": every file of a changed component is moved to the backup folder, the
new files are moved in, and install.json is rewritten. If any step fails, everything is
put back and the old version starts with a message.

action "rollback": puts the files from the last backup back and removes the ones that
update added.

Programs (.exe) go into the backup as copies named "....exe.old", never moved there
whole. Moved, the old NOVA.exe kept its identity on disk, so a shortcut or search
could still find it and start it from the backup, where most of its files aren't (they
didn't change, so they stayed put): "Failed to load Python DLL" from the backup folder.
Copied under a name Windows won't run, the backup can't be started by anything.

Before touching a file it also waits for every process running from the install folder,
not just the app's window: Windows lets a running program's files be moved, and the
process would carry on from the backup.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

RETRIES = 40  # of 0.25 s: antivirus or Explorer can hold a file for a moment
OLD = ".old"  # a backed-up program's extra extension: nothing starts a .exe.old
OTHERS_WAIT_S = 20.0  # other processes from the install folder (the Macro Pad helper)


def _log(pending: dict, text: str) -> None:
    path = pending.get("log")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")
    except OSError:
        pass


def wait_for_exit(pid: int, timeout_s: float = 60.0) -> bool:
    """Wait until the app's process is gone. True if it exited."""
    if not pid:
        return True
    if sys.platform == "win32":
        import ctypes

        synchronize = 0x00100000
        k32 = ctypes.windll.kernel32
        handle = k32.OpenProcess(synchronize, False, pid)
        if not handle:
            return True  # already gone
        try:
            return k32.WaitForSingleObject(handle, int(timeout_s * 1000)) == 0
        finally:
            k32.CloseHandle(handle)
    end = time.time() + timeout_s
    while time.time() < end:
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        time.sleep(0.2)
    return False


def running_from(root: Path) -> list[int]:
    """Process ids whose program file is inside `root`, this one aside. Windows only."""
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes

    psapi, k32 = ctypes.WinDLL("psapi"), ctypes.WinDLL("kernel32")
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    pids = (wintypes.DWORD * 4096)()
    got = wintypes.DWORD()
    if not psapi.EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(got)):
        return []
    query_limited = 0x1000
    inside = str(root.resolve()).rstrip("\\").lower() + "\\"
    found = []
    for pid in pids[: got.value // ctypes.sizeof(wintypes.DWORD)]:
        if not pid or pid == os.getpid():
            continue
        h = k32.OpenProcess(query_limited, False, pid)
        if not h:
            continue
        try:
            buf = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(buf))
            if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                if buf.value.lower().startswith(inside):
                    found.append(int(pid))
        finally:
            k32.CloseHandle(h)
    return found


def wait_for_others(root: Path, timeout_s: float = OTHERS_WAIT_S) -> list[int]:
    """Wait for other processes from the install folder to end. Those still running."""
    end = time.monotonic() + timeout_s
    while True:
        left = running_from(root)
        if not left or time.monotonic() >= end:
            return left
        time.sleep(0.25)


def stash_path(backup: Path, rel: str) -> Path:
    """Where a file goes in the backup: a program gets a name nothing will run."""
    dst = backup / "files" / rel
    return dst.with_name(dst.name + OLD) if rel.lower().endswith(".exe") else dst


def _stash(src: Path, dst: Path) -> None:
    """Into the backup. A program is copied and the original deleted, so nothing that
    remembers the file (a shortcut, a search) can follow it there."""
    if not src.name.lower().endswith(".exe"):
        _move(src, dst)
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    for attempt in range(RETRIES):
        try:
            src.unlink()
            return
        except PermissionError:  # still running, or held by antivirus
            if attempt == RETRIES - 1:
                dst.unlink(missing_ok=True)
                raise
            time.sleep(0.25)


def _move(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(RETRIES):
        try:
            if dst.exists():
                dst.unlink()
            shutil.move(str(src), str(dst))
            return
        except PermissionError:
            if attempt == RETRIES - 1:
                raise
            time.sleep(0.25)


def _prune_empty_dirs(root: Path, rels: list[str]) -> None:
    for rel in rels:
        d = (root / rel).parent
        while d != root and d.is_dir():
            try:
                d.rmdir()  # only removes empty folders
            except OSError:
                break
            d = d.parent


def apply_update(pending: dict) -> None:
    """Swap files in. Raises after putting everything back if any step fails."""
    root = Path(pending["install_dir"])
    staged = Path(pending["staged"])
    backup = Path(pending["backup"])
    add: list[str] = pending["add"]
    remove: list[str] = pending["remove"]
    backup.mkdir(parents=True)  # a new folder each time: see client.new_backup
    moved: list[str] = []
    placed: list[str] = []
    old_install = root / "install.json"
    try:
        for rel in dict.fromkeys(remove + add):  # old files out of the way
            if (root / rel).exists():
                _stash(root / rel, stash_path(backup, rel))
                moved.append(rel)
        for rel in add:  # new files in
            _move(staged / rel, root / rel)
            placed.append(rel)
        if old_install.exists():
            shutil.copy2(old_install, backup / "install.json")
        tmp = root / "install.json.new"
        tmp.write_text(json.dumps(pending["install_json"], indent=1), encoding="utf-8")
        os.replace(tmp, old_install)
        _prune_empty_dirs(root, remove)
        (backup / "rollback.json").write_text(
            json.dumps(
                {
                    "version": pending.get("from_version"),
                    "replaced_by": pending.get("version"),
                    "placed": placed,
                    "restore": moved,
                }
            ),
            encoding="utf-8",
        )
    except Exception as exc:
        _log(pending, f"update failed, putting the old files back: {exc!r}")
        _undo(root, backup, placed, moved)
        if (backup / "install.json").exists():
            shutil.copy2(backup / "install.json", old_install)
        shutil.rmtree(backup, ignore_errors=True)
        raise


def _undo(root: Path, backup: Path, placed: list[str], moved: list[str]) -> None:
    for rel in reversed(placed):
        try:
            (root / rel).unlink()
        except OSError:
            pass
    for rel in reversed(moved):
        try:
            _move(stash_path(backup, rel), root / rel)
        except OSError:
            pass


def apply_rollback(pending: dict) -> None:
    root = Path(pending["install_dir"])
    backup = Path(pending["backup"])
    info = json.loads((backup / "rollback.json").read_text(encoding="utf-8"))
    trash = backup.parent / "rolled-back"
    shutil.rmtree(trash, ignore_errors=True)
    for rel in info["placed"]:
        if (root / rel).exists():
            _move(root / rel, trash / rel)
    for rel in info["restore"]:
        src = stash_path(backup, rel)
        if not src.exists():  # a backup made before programs were renamed
            src = backup / "files" / rel
        _move(src, root / rel)
    if (backup / "install.json").exists():
        shutil.copy2(backup / "install.json", root / "install.json")
    _prune_empty_dirs(root, info["placed"])
    shutil.rmtree(backup, ignore_errors=True)
    shutil.rmtree(trash, ignore_errors=True)
    if (root / "VoidCommand.exe").exists() and not (root / "NOVA.exe").exists():
        _settings_back_to_old_name()


def _settings_back_to_old_name() -> None:
    r"""Back on 0.16.0, which looks for its settings in %APPDATA%\VoidCommand: give that
    folder its old name back. (Its updates folder stays: this program runs from it.)"""
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return
    new, old = Path(appdata) / "NOVA", Path(appdata) / "VoidCommand"
    if new.is_dir() and not old.exists():
        try:
            os.rename(new, old)
        except OSError:
            pass


# The program by every name it has had: after a rollback to 0.16.0 only the old one is there.
APP_NAMES = ("NOVA.exe", "VoidCommand.exe")


def restart(pending: dict, *args: str) -> None:
    root = Path(pending["install_dir"])
    names = [pending.get("exe", APP_NAMES[0]), *APP_NAMES]
    exe = next((root / n for n in names if (root / n).exists()), None)
    if exe is None:
        return
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(  # noqa: S603
        [str(exe), *args], cwd=str(exe.parent), creationflags=flags, close_fds=True
    )


def run(pending_path: Path, *, wait: bool = True, start_app: bool = True) -> bool:
    pending = json.loads(Path(pending_path).read_text(encoding="utf-8"))
    action = pending.get("action", "update")
    _log(pending, f"{action} to {pending.get('version')} starting")
    if wait and not wait_for_exit(int(pending.get("pid") or 0)):
        _log(pending, "NOVA didn't close; nothing changed")
        return False
    if wait:
        left = wait_for_others(Path(pending["install_dir"]))
        if left:  # its files can't be swapped from under it
            _log(pending, f"still running from the install folder: {left}; nothing changed")
            try:
                Path(pending_path).unlink()
            except OSError:
                pass
            if start_app and pending.get("restart", True):
                restart(pending, "--update-failed")
            return False
    ok = True
    try:
        if action == "rollback":
            apply_rollback(pending)
        else:
            apply_update(pending)
        _log(pending, f"{action} done")
    except Exception as exc:
        ok = False
        where = f" at {exc.filename}" if getattr(exc, "filename", None) else ""
        _log(pending, f"{action} failed: {exc!r}{where}")
    finally:
        try:
            Path(pending_path).unlink()
        except OSError:
            pass
    if start_app and pending.get("restart", True):
        restart(pending, "--updated" if ok else "--update-failed")
    return ok


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: NOVAUpdater <pending.json>")
        return 2
    return 0 if run(Path(sys.argv[1])) else 1


if __name__ == "__main__":
    sys.exit(main())
