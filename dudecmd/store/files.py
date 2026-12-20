"""Where user data lives, and atomic JSON writes that keep one .bak."""

from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path


def documents_dir() -> Path:
    """The user's Documents folder, wherever the system keeps it."""
    from dudecmd import system

    return system.documents_dir()


def user_files_root() -> Path:
    """Command sets: Documents\\NOVA, easy to find, back up and share. Until the folder
    from before the rename has moved (see migrate_docs_to_nova), it's still used.

    DUDECMD_HOME (tests, dev data) keeps everything in one folder instead.
    """
    env = os.environ.get("DUDECMD_HOME")
    if env:
        return Path(env) / "sets"
    documents = documents_dir()
    new, old = documents / DOCS_NAME, documents / VOID_DOCS_NAME
    if not new.exists() and old.is_dir():
        return old
    return new


APP_DIR = "NOVA"  # NOVA's own folder in AppData (or ~/.config and ~/.cache)
VOID_DIR = "VoidCommand"  # its name until 0.16.1


def app_dir(root: Path) -> Path:
    """NOVA's folder under root. Until the old one has moved (migrate_app_dirs), the old
    one is still the one in use, so nothing goes missing in between."""
    new, old = root / APP_DIR, root / VOID_DIR
    if old.is_dir() and (not new.exists() or (old / "config.json").exists()):
        return old
    return new


def data_root() -> Path:
    """Settings, cache and logs: %APPDATA%\\NOVA on Windows, ~/.config/NOVA on Linux
    (DUDECMD_HOME overrides it)."""
    env = os.environ.get("DUDECMD_HOME")
    if env:
        return Path(env)
    from dudecmd import system

    return app_dir(system.config_root())


def read_json(path: Path) -> dict | None:
    """Read a JSON object; if the file is damaged (or isn't an object), fall back to the
    .bak copy."""
    for p in (path, path.with_suffix(path.suffix + ".bak")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):  # anything else is damaged: try the backup
            return data
    return None


def write_json(path: Path, data: dict) -> None:
    """Write a temp file, keep the previous version as .bak, then rename into place."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if path.exists():
        os.replace(path, path.with_suffix(path.suffix + ".bak"))
    os.replace(tmp, path)


OLD_DATA_NAME = "DudeCommand"  # the app was called Dude Command before 0.8.0
OLD_DOCS_NAME = "Dude Command"
DOCS_NAME = "NOVA"
VOID_DOCS_NAME = "Void Command"  # NOVA's command sets folder until 0.16.1


def migrate_docs_to_nova(documents: Path | None = None, cfg_path: Path | None = None) -> str:
    r"""Move Documents\Void Command to Documents\NOVA, once, and point the settings at the
    moved files. A move in the same folder is a rename, so nothing is copied or lost. If a
    NOVA folder is already there, or the move fails (a file held open by a sync app), the
    old folder stays and stays in use. Returns the new folder, or "" if nothing moved."""
    import logging

    if os.environ.get("DUDECMD_HOME") and documents is None:
        return ""
    documents = documents or documents_dir()
    old, new = documents / VOID_DOCS_NAME, documents / DOCS_NAME
    if not old.is_dir() or new.exists():
        return ""
    try:
        os.rename(old, new)
    except OSError:
        logging.getLogger(__name__).warning("Couldn't move %s to %s", old, new, exc_info=True)
        return ""
    cfg_path = cfg_path or data_root() / "config.json"
    cfg = read_json(cfg_path) if cfg_path.is_file() else None
    if cfg is not None:
        fixed = _repath(cfg, old, new)
        if fixed != cfg:
            write_json(cfg_path, fixed)
    return str(new)


BACKUP_NAME = "Before NOVA 0.16.1.zip"  # in Documents\NOVA\Backups
_SKIPPED = {"logs", "cache"}  # the game's files and logs: rebuilt or not needed


def backup_before_move(documents: Path | None = None, appdata: Path | None = None) -> Path | None:
    r"""Before 0.16.1 moves anything: zip %APPDATA%\VoidCommand (settings, notes, voices,
    keybind backups) and Documents\Void Command (command sets) as they are. The zip is
    built beside them and placed in Backups once the moves are done (place_backup), so
    making it can't get in the way of a move. Once only. Returns the zip, or None."""
    import zipfile

    if os.environ.get("DUDECMD_HOME") and documents is None:
        return None
    documents = documents or documents_dir()
    if appdata is None:
        from dudecmd import system

        appdata = system.config_root()
    sources = [(appdata / VOID_DIR, "Settings"), (documents / VOID_DOCS_NAME, "Command sets")]
    sources = [(d, name) for d, name in sources if d.is_dir()]
    if not sources:
        return None
    for root in (documents / DOCS_NAME, documents / VOID_DOCS_NAME):
        if (root / "Backups" / BACKUP_NAME).exists():
            return None
    tmp = documents / (BACKUP_NAME + ".part")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for folder, name in sources:
                for f in folder.rglob("*"):
                    rel = f.relative_to(folder)
                    if f.is_file() and not (rel.parts and rel.parts[0] in _SKIPPED):
                        z.write(f, Path(name) / rel)
    except OSError:
        import logging

        logging.getLogger(__name__).warning("Couldn't make the backup", exc_info=True)
        with contextlib.suppress(OSError):
            tmp.unlink()
        return None
    return tmp


def place_backup(tmp: Path | None) -> Path | None:
    """Move the backup made by backup_before_move into the command sets' Backups folder."""
    if tmp is None or not tmp.exists():
        return None
    dest = user_files_root() / "Backups" / BACKUP_NAME
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(tmp, dest)
    except OSError:
        return tmp  # still there, beside Documents\NOVA
    return dest


def migrate_app_dirs(roots: list[Path] | None = None) -> list[str]:
    r"""Rename the VoidCommand folders to NOVA, once: %APPDATA% (settings) and
    %LOCALAPPDATA% (updates, the Macro Pad link), or ~/.config and ~/.cache. A rename in
    the same folder moves nothing. A folder that can't move yet (a file still open) stays in
    use and moves on a later start. Returns the folders that moved."""
    import logging

    if roots is None:
        if os.environ.get("DUDECMD_HOME"):
            return []
        from dudecmd import system

        roots = list(dict.fromkeys([system.config_root(), system.cache_root()]))
    done: list[str] = []
    for root in roots:
        old, new = root / VOID_DIR, root / APP_DIR
        if not old.is_dir():
            continue
        try:
            if new.exists():
                _merge(old, new)  # something made the new one first: move in what's missing
            else:
                os.rename(old, new)
        except OSError:
            logging.getLogger(__name__).warning("Couldn't move %s to %s", old, new, exc_info=True)
            continue
        done.append(str(new))
        cfg_path = new / "config.json"
        cfg = read_json(cfg_path) if cfg_path.is_file() else None
        if cfg is not None:
            fixed = _repath(cfg, old, new)
            if fixed != cfg:
                write_json(cfg_path, fixed)
    return done


def _merge(old: Path, new: Path) -> None:
    """Move old's files into new where new has none by that name, then remove old. What
    new already has wins; old's copy of it is left behind, and old with it."""
    for src in sorted(old.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        dst = new / src.relative_to(old)
        if src.is_file() and not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.replace(src, dst)
    for d in sorted((p for p in old.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)):
        with contextlib.suppress(OSError):
            d.rmdir()
    with contextlib.suppress(OSError):
        old.rmdir()


def _repath(value, old: Path, new: Path):
    """value with every path inside old pointed at the same place inside new."""
    if isinstance(value, dict):
        return {k: _repath(v, old, new) for k, v in value.items()}
    if isinstance(value, list):
        return [_repath(v, old, new) for v in value]
    if isinstance(value, str) and value:
        try:
            return str(new / Path(value).relative_to(old))
        except ValueError:
            pass
    return value


def migrate_old_name(appdata: Path | None = None, documents: Path | None = None) -> list[str]:
    r"""First start after the rename: copy %APPDATA%\DudeCommand and Documents\Dude Command
    to the new names, and point the config at the copied command set.

    Copies, never moves, and never overwrites: if the new folder exists, it is left alone.
    Returns what was copied.
    """
    import shutil

    if os.environ.get("DUDECMD_HOME") and appdata is None:
        return []
    real = appdata is None  # tests pass folders and must not touch the registry
    if appdata is None:
        from dudecmd import system

        appdata = system.config_root()
    documents = documents or documents_dir()
    old_data, new_data = appdata / OLD_DATA_NAME, appdata / APP_DIR
    old_docs, new_docs = documents / OLD_DOCS_NAME, documents / DOCS_NAME
    done: list[str] = []
    if old_data.is_dir() and not new_data.exists() and not (appdata / VOID_DIR).exists():
        shutil.copytree(old_data, new_data, ignore=shutil.ignore_patterns("logs", "cache"))
        done.append(str(new_data))
    if old_docs.is_dir() and not new_docs.exists():
        shutil.copytree(old_docs, new_docs)
        done.append(str(new_docs))
    cfg_path = new_data / "config.json"
    cfg = read_json(cfg_path) if done and cfg_path.is_file() else None
    if cfg is not None:
        chosen = cfg.get("command_set")
        if chosen:
            try:
                rel = Path(chosen).relative_to(old_docs)
                cfg["command_set"] = str(new_docs / rel)
            except ValueError:
                pass
        if cfg.get("ui", {}).get("theme") == "dude":
            cfg["ui"]["theme"] = "nova"
        write_json(cfg_path, cfg)
    if done and real:
        _rename_run_entry()
    return done


def _rename_run_entry() -> None:
    """Move the old start-at-login entry to the new name."""
    from dudecmd import system

    system.after_rename(OLD_DATA_NAME)
