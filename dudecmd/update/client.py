"""The app's side of updating: ask GitHub, fetch changed components, hand off to NOVAUpdater.
On Linux, the AppImage is one file: fetch the new one, check it and swap it in.

The check is the app's only network call: one GET to the GitHub API for the shared
"update-files" release, then the newest update.json kept there, then (only after the user
clicks Update) the changed component zips. Nothing about the user is sent.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import stat
import subprocess
import sys
import time
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from dudecmd import __version__
from dudecmd.update import (
    APP_EXE,
    OLD_UPDATER_EXE,
    PUBLIC_KEY,
    REPO,
    UPDATER_EXE,
    UPDATES_TAG,
)
from dudecmd.update.manifest import (
    MANIFEST_NAME,
    file_sha256,
    install_record,
    newer,
    read_install,
    verify_manifest,
)

log = logging.getLogger(__name__)
TIMEOUT_S = 15
CHUNK = 1 << 16


class UpdateError(Exception):
    pass


def install_root() -> Path | None:
    """The install folder of an installed (frozen) build; None when run from source."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return None


def updates_root() -> Path:
    """Downloads and backups: %LOCALAPPDATA%\\NOVA\\updates."""
    env = os.environ.get("DUDECMD_HOME")
    if env:
        return Path(env) / "updates"
    from dudecmd import system
    from dudecmd.store.files import app_dir

    return app_dir(system.cache_root()) / "updates"


def _headers() -> dict:
    return {"User-Agent": f"NOVA/{__version__}", "Accept": "application/json"}


def http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers=_headers())
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:  # noqa: S310
        return r.read()


def http_open(url: str, start: int = 0):
    """A response to read from, starting at byte `start` (resuming a download)."""
    headers = _headers() | {"Accept": "application/octet-stream"}
    if start:
        headers["Range"] = f"bytes={start}-"
    req = urllib.request.Request(url, headers=headers)
    return urllib.request.urlopen(req, timeout=TIMEOUT_S)  # noqa: S310


@dataclass
class Offer:
    version: str
    current: str
    notes_url: str
    manifest: dict
    changed: list[str] = field(default_factory=list)
    full_install_only: bool = False  # too old to update in place: use the installer
    appimage: dict | None = None  # Linux: the new AppImage (name, url, sha256, size)

    @property
    def size(self) -> int:
        if self.appimage is not None:
            return int(self.appimage.get("size", 0))
        comps = self.manifest["components"]
        return sum(int(comps[c].get("size", 0)) for c in self.changed)

    def size_text(self) -> str:
        mb = self.size / 1_000_000
        return f"{mb:.1f} MB" if mb >= 0.1 else "under 0.1 MB"


ALWAYS = {"model-ocr"}  # model components every install gets, not a tier you pick


def changed_components(manifest: dict, install: dict | None) -> list[str]:
    """Components whose content differs. A speech model tier the user doesn't have is
    skipped; the screen-reading models (model-ocr) come to everyone."""
    have = (install or {}).get("components", {})
    out = []
    for name, comp in sorted(manifest.get("components", {}).items()):
        if name.startswith("model-") and name not in ALWAYS and name not in have:
            continue
        if have.get(name, {}).get("sha256") != comp["sha256"]:
            out.append(name)
    return out


def check(
    current: str = __version__,
    root: Path | None = None,
    get: Callable[[str], bytes] = http_get,
    repo: str = REPO,
    public_key: bytes = PUBLIC_KEY,
) -> Offer | None:
    """The newer release, if there is one. Raises UpdateError on a bad manifest."""
    # The manifest lives on the shared update-files release, so version pages only carry
    # the downloads. Releases from before that kept it on the version's own page.
    asset, release, failed = None, {}, None
    for path in (f"releases/tags/{UPDATES_TAG}", "releases/latest"):
        try:
            release = json.loads(get(f"https://api.github.com/repos/{repo}/{path}"))
        except Exception as exc:  # no such release (404), or no network
            log.info("No release at %s: %s", path, exc)
            failed = failed or exc
            continue
        assets = release.get("assets", [])
        asset = next((a for a in assets if a.get("name") == MANIFEST_NAME), None)
        if asset is not None:
            break
    if asset is None:
        if failed is not None and not release:  # neither answered: say why
            raise failed
        return None
    manifest = json.loads(get(asset["browser_download_url"]))
    if not verify_manifest(manifest, public_key):
        raise UpdateError("The update's signature doesn't match; ignoring it.")
    version = str(manifest.get("version", ""))
    if not newer(version, current):
        return None
    root = root or install_root()
    install = read_install(root) if root else None
    offer = Offer(
        version=version,
        current=current,
        notes_url=manifest.get("notes_url") or release.get("html_url", ""),
        manifest=manifest,
        changed=changed_components(manifest, install),
    )
    min_from = manifest.get("min_updatable_from")
    if install is None or (min_from and newer(min_from, current)):
        offer.full_install_only = True
    entry = (manifest.get("linux") or {}).get("appimage")
    if entry and appimage_path() is not None:
        offer.appimage = entry
    return offer


def _sha256(path: Path) -> str:
    return file_sha256(path)


def download(
    offer: Offer,
    progress: Callable[[int, int], None] | None = None,
    opener: Callable[[str, int], object] = http_open,
    cancelled: Callable[[], bool] = lambda: False,
) -> Path:
    """Fetch and unpack the changed components. Returns the staged folder.

    Partial downloads are kept as .part files and resumed next time.
    """
    folder = updates_root() / offer.version
    staged = folder / "staged"
    folder.mkdir(parents=True, exist_ok=True)
    comps = offer.manifest["components"]
    total, done = offer.size, 0
    zips = []
    for name in offer.changed:
        comp = comps[name]
        dest = folder / Path(comp["url"]).name
        if not (dest.exists() and _sha256(dest) == comp["zip_sha256"]):
            part = dest.with_suffix(dest.suffix + ".part")
            start = part.stat().st_size if part.exists() else 0
            if start >= int(comp["size"]):
                part.unlink()
                start = 0
            resp = opener(comp["url"], start)
            status = getattr(resp, "status", 206 if start else 200)
            mode = "ab" if start and status == 206 else "wb"
            if mode == "wb":
                start = 0
            with resp, open(part, mode) as f:
                got = start
                while True:
                    if cancelled():
                        raise UpdateError("Download canceled.")
                    chunk = resp.read(CHUNK)
                    if not chunk:
                        break
                    f.write(chunk)
                    got += len(chunk)
                    if progress:
                        progress(done + got, total)
            if _sha256(part) != comp["zip_sha256"]:
                part.unlink()
                raise UpdateError(f"The {name} download was damaged. Try again.")
            os.replace(part, dest)
        done += int(comp["size"])
        if progress:
            progress(done, total)
        zips.append((name, dest))
    if staged.exists() and not _delete(staged):  # left by a failed try, and held
        staged = folder / f"staged-{time.time_ns()}"
    for name, z in zips:
        with zipfile.ZipFile(z) as zf:
            for info in zf.infolist():
                target = (staged / info.filename).resolve()
                if not str(target).startswith(str(staged.resolve())):
                    raise UpdateError(f"Unsafe path in the {name} download.")
            zf.extractall(staged)
        for rel, h in comps[name]["files"].items():
            f = staged / rel
            if not f.is_file() or _sha256(f) != h:
                raise UpdateError(f"The {name} download is missing or has a bad {rel}.")
    return staged


def _delete(folder: Path) -> bool:
    """Delete a folder, read-only files too. False if something in it is held: the rest
    goes, and the next start tries again."""

    def writable(func, path, _exc) -> None:
        if func not in (os.unlink, os.rmdir):
            return
        try:
            os.chmod(path, os.stat(path).st_mode | stat.S_IWRITE)
            func(path)
        except OSError:
            pass

    shutil.rmtree(folder, onexc=writable)
    return not folder.exists()


def _backups() -> list[Path]:
    """Every backup folder, newest first. Until 0.18.2 there was one, named "backup"."""
    found = [(d.name.partition("-")[2], d) for d in updates_root().glob("backup*") if d.is_dir()]
    found.sort(key=lambda f: int(f[0]) if f[0].isdecimal() else 0, reverse=True)
    return [d for _when, d in found]


def new_backup() -> Path:
    """A folder no update has used. Reusing one meant deleting the last backup first, and
    Windows refusing that stopped the whole update."""
    return updates_root() / f"backup-{time.time_ns()}"


def last_backup() -> Path | None:
    """The newest backup that's complete (rollback.json is written last)."""
    return next((d for d in _backups() if (d / "rollback.json").is_file()), None)


def prepare(offer: Offer, staged: Path, root: Path, *, restart: bool = True) -> Path:
    """Write pending.json for NOVAUpdater. Returns its path."""
    install = read_install(root) or {"version": offer.current, "components": {}}
    comps = offer.manifest["components"]
    add: list[str] = []
    remove: list[str] = []
    new_components = {n: dict(c.get("files", {})) for n, c in install["components"].items()}
    for name in offer.changed:
        new_files = comps[name]["files"]
        old_files = install["components"].get(name, {}).get("files", {})
        add += sorted(new_files)
        remove += sorted(set(old_files) - set(new_files))
        new_components[name] = dict(new_files)
    for name in list(new_components):  # model tiers are kept even if not in the manifest
        if name not in comps and not name.startswith("model-"):
            remove += sorted(new_components.pop(name))
    folder = updates_root()
    pending = {
        "action": "update",
        "install_dir": str(root),
        "pid": os.getpid(),
        "version": offer.version,
        "from_version": install.get("version", offer.current),
        "staged": str(staged),
        "add": add,
        "remove": remove,
        "install_json": install_record(offer.version, new_components),
        "backup": str(new_backup()),
        "restart": restart,
        "exe": APP_EXE,
        "log": str(folder / "updater.log"),
    }
    path = folder / "pending.json"
    path.write_text(json.dumps(pending, indent=1), encoding="utf-8")
    return path


def rollback_version() -> str | None:
    """The version a rollback would go back to, if a backup exists."""
    backup = last_backup()
    if backup is None:
        return None
    try:
        return json.loads((backup / "rollback.json").read_text(encoding="utf-8")).get("version")
    except (OSError, ValueError):
        return None


def prepare_rollback(root: Path) -> Path:
    folder = updates_root()
    pending = {
        "action": "rollback",
        "install_dir": str(root),
        "pid": os.getpid(),
        "version": rollback_version(),
        "backup": str(last_backup() or folder / "backup"),
        "restart": True,
        "exe": APP_EXE,
        "log": str(folder / "updater.log"),
    }
    path = folder / "pending.json"
    path.write_text(json.dumps(pending, indent=1), encoding="utf-8")
    return path


def launch_updater(pending: Path, root: Path) -> None:
    """Start NOVAUpdater from a copy outside the install folder, so it can be replaced."""
    src = root / UPDATER_EXE
    if not src.exists():
        raise UpdateError(f"{UPDATER_EXE} is missing from the install folder.")
    copy = updates_root() / UPDATER_EXE
    shutil.copy2(src, copy)
    from dudecmd import system
    from dudecmd.streamdeck import helper

    helper.remove_launcher()  # Stream Deck mustn't start the program while it's replaced

    subprocess.Popen(  # noqa: S603
        [str(copy), str(pending)],
        creationflags=system.DETACHED_FLAGS,
        close_fds=True,
        cwd=str(copy.parent),
    )


def cleanup(current: str = __version__) -> None:
    """On start: drop downloads for versions already installed (a newer one's partial
    download is kept so it can resume). Only the last backup is kept."""
    root = updates_root()
    if not root.is_dir():
        return
    keep = last_backup()
    swapping = (root / "pending.json").exists()  # NOVA opened mid-update, or one cut short
    for d in _backups():
        if d != keep and not swapping:
            (d / "rollback.json").unlink(missing_ok=True)  # never offered again, even if held
            _delete(d)
    for d in root.iterdir():
        if d.is_dir() and not d.name.startswith("backup") and not newer(d.name, current):
            _delete(d)
    for name in (UPDATER_EXE, OLD_UPDATER_EXE, "pending.json"):
        try:
            (root / name).unlink()
        except OSError:
            pass
    log.info("Update files cleaned up (running %s)", current)


# -- Linux: the AppImage replaces itself ------------------------------------------------------


def appimage_path() -> Path | None:
    """The AppImage we're running from (its runtime says where), or None."""
    p = os.environ.get("APPIMAGE")
    return Path(p) if p else None


def update_appimage(
    offer: Offer,
    progress: Callable[[int, int], None] | None = None,
    opener: Callable[[str, int], object] = http_open,
    cancelled: Callable[[], bool] = lambda: False,
    target: Path | None = None,
) -> Path:
    """Download the new AppImage next to the running one, check it against the signed
    update.json, then swap it in. Linux keeps the running copy going until it closes, so
    the new one starts next time. Returns the AppImage's path.

    A partial download is kept beside it and resumed next time."""
    entry = offer.appimage
    target = target or appimage_path()
    if entry is None or target is None:
        raise UpdateError("This copy of NOVA can't update itself.")
    folder = target.parent
    if not os.access(folder, os.W_OK):
        raise UpdateError(
            f"NOVA can't write to {folder}. Move the AppImage to a folder in your "
            "home folder, or get the new version by hand."
        )
    size, want = int(entry["size"]), entry["sha256"]
    part = folder / f".{target.name}.part"
    start = part.stat().st_size if part.exists() else 0
    if start >= size:
        part.unlink()
        start = 0
    resp = opener(entry["url"], start)
    status = getattr(resp, "status", 206 if start else 200)
    mode = "ab" if start and status == 206 else "wb"
    got = start if mode == "ab" else 0
    with resp, open(part, mode) as f:
        while True:
            if cancelled():
                raise UpdateError("Download canceled.")
            chunk = resp.read(CHUNK)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if progress:
                progress(got, size)
    if _sha256(part) != want:
        part.unlink()
        raise UpdateError("The download was damaged. Try again.")
    keep = target.stat().st_mode & 0o777 if target.exists() else 0o755
    part.chmod(keep | 0o111)  # runnable, like the one it replaces
    os.replace(part, target)
    log.info("AppImage updated to %s at %s", offer.version, target)
    return target


def restart_appimage(target: Path, pid: int | None = None) -> None:
    """Start the AppImage again once this copy has closed (only one copy may run)."""
    env = dict(os.environ)
    # Undo what this copy's bundle set up, so the new one starts clean. The bundle points
    # LD_LIBRARY_PATH at its own libraries and keeps what was there before as *_ORIG.
    env.pop("LD_LIBRARY_PATH", None)
    for key in [k for k in env if k.endswith("_ORIG")]:
        env[key[: -len("_ORIG")]] = env.pop(key)
    for key in ("APPDIR", "APPIMAGE", "ARGV0", "OWD"):
        env.pop(key, None)
    wait = 'while kill -0 "$1" 2>/dev/null; do sleep 0.2; done; exec "$2"'
    subprocess.Popen(  # noqa: S603
        ["/bin/sh", "-c", wait, "sh", str(pid or os.getpid()), str(target)],  # noqa: S607
        env=env,
        cwd=str(Path.home()),
        start_new_session=True,
        close_fds=True,
    )
