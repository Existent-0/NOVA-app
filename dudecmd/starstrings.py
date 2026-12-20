"""Keep MrKraken's StarStrings (clearer item, mission and place names) up to date.

Off until the player turns it on (Settings › General › Star Citizen). Only for the LIVE
game: StarStrings advises against using it on PTU.

When to ask GitHub: as soon as the game's build changes (a patch, read from
build_manifest.id), then every 30 minutes until a StarStrings for that build is out, since
StarStrings follows each patch by a few hours. Otherwise every 6 hours, for fixes between
patches. A "has it changed" header means most checks download nothing.

What it touches, only while the game is closed:
- LIVE\\data\\Localization\\english\\global.ini: replaced, the previous copy kept in the
  data folder. Never if a global.ini that isn't StarStrings is there (a translation).
- LIVE\\user.cfg: "g_language = english" added if no language is set. Never if another
  language is set.

Nothing is sent but the GET requests; the release comes straight from GitHub.
"""

from __future__ import annotations

import io
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from dudecmd import __version__

log = logging.getLogger(__name__)

RELEASE_API = "https://api.github.com/repos/MrKraken/StarStrings/releases/tags/latest"
ASSET_NAME = "StarStrings-LIVE.zip"
INI_PATH = Path("data") / "Localization" / "english" / "global.ini"
ZIP_INI = "data/localization/english/global.ini"  # compared lower-case
MANIFEST = "build_manifest.id"
MAX_ZIP = 32 << 20  # the zip is about 2.5 MB; anything far bigger isn't StarStrings
MAX_INI = 64 << 20
TIMEOUT_S = 30

QUIET_S = 6 * 3600  # StarStrings matches the game: fixes between patches only
BEHIND_S = 30 * 60  # the game patched past StarStrings: look again every 30 minutes

STAMP = re.compile(rb"StarStrings for game version (sc-[\w.\-]+?_(\d+))\b")
LANGUAGE = re.compile(r"^\s*g_language\s*=\s*(\S+)", re.MULTILINE | re.IGNORECASE)


class StarStringsError(Exception):
    """Something the player should hear about, in words they can act on."""


# -- reading what's there -----------------------------------------------------------------


def is_live(channel: Path) -> bool:
    return channel.name.upper() == "LIVE"


def game_build(channel: Path) -> str | None:
    """The game's build number from build_manifest.id ("13468618"), or None. Every patch
    (5.0 to 5.0.1, and hotfixes too) changes it, and StarStrings stamps the same number."""
    try:
        data = json.loads((channel / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    num = str((data.get("Data") or {}).get("RequestedP4ChangeNum") or "").strip()
    return num or None


def stamp_of(data: bytes) -> tuple[str, str] | None:
    """("sc-alpha-5.0.0_live_13468618", "13468618") if this global.ini is StarStrings."""
    m = STAMP.search(data)
    return (m.group(1).decode(), m.group(2).decode()) if m else None


@dataclass
class Installed:
    exists: bool  # a loose global.ini is in the game folder
    stamp: tuple[str, str] | None  # its StarStrings stamp; None = not StarStrings
    data: bytes = b""

    @property
    def build(self) -> str | None:
        return self.stamp[1] if self.stamp else None

    @property
    def foreign(self) -> bool:
        """Another file (a translation, say) that NOVA must leave alone."""
        return self.exists and self.stamp is None


def installed(channel: Path) -> Installed:
    try:
        data = (channel / INI_PATH).read_bytes()
    except FileNotFoundError:
        return Installed(False, None)
    except OSError:
        return Installed(True, None)  # can't read it: treat it as not ours
    return Installed(True, stamp_of(data), data)


def language(channel: Path) -> str | None:
    """g_language from user.cfg, lower-case, or None when it isn't set."""
    try:
        text = (channel / "user.cfg").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    m = LANGUAGE.search(text)
    return m.group(1).strip().lower() if m else None


# -- when to look --------------------------------------------------------------------------


def behind(channel: Path) -> bool:
    """The game has patched past the StarStrings that's installed."""
    build = game_build(channel)
    have = installed(channel).build
    return bool(build and have and have != build)


def next_check_in(state: dict, channel: Path, now: float | None = None) -> float:
    """Seconds until GitHub should be asked; 0 = now. Now when the game's build changed
    since the last check, every 30 minutes while StarStrings is behind, else every 6 hours."""
    now = time.time() if now is None else now
    last = float(state.get("last_check") or 0)
    if not last or now < last:  # never asked, or the clock went back
        return 0.0
    build = game_build(channel)
    if build and build != state.get("game_build"):
        return 0.0  # a patch: look straight away
    wait = BEHIND_S if behind(channel) else QUIET_S
    return max(0.0, last + wait - now)


def due(state: dict, channel: Path, now: float | None = None) -> bool:
    return next_check_in(state, channel, now) <= 0


# -- talking to GitHub ---------------------------------------------------------------------


def _headers(accept: str) -> dict:
    return {"User-Agent": f"NOVA/{__version__}", "Accept": accept}


def http_get(url: str, etag: str | None = None) -> tuple[int, bytes, str | None]:
    """(status, body, etag). A 304 (nothing changed) comes back as (304, b"", etag)."""
    headers = _headers("application/vnd.github+json")
    if etag:
        headers["If-None-Match"] = etag
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:  # noqa: S310
            return r.status, r.read(), r.headers.get("ETag")
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return 304, b"", etag
        raise


def http_download(url: str) -> bytes:
    req = urllib.request.Request(url, headers=_headers("application/octet-stream"))
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:  # noqa: S310
        data = r.read(MAX_ZIP + 1)
    if len(data) > MAX_ZIP:
        raise StarStringsError("The StarStrings download was far bigger than expected.")
    return data


def ini_from_zip(blob: bytes) -> bytes:
    """global.ini from the release zip, checked to be StarStrings."""
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            info = next(
                (i for i in z.infolist() if i.filename.replace("\\", "/").lower() == ZIP_INI),
                None,
            )
            if info is None or info.file_size > MAX_INI:
                raise StarStringsError("The StarStrings download didn't have its global.ini.")
            data = z.read(info)
    except zipfile.BadZipFile as e:
        raise StarStringsError("The StarStrings download was damaged.") from e
    if stamp_of(data) is None:
        raise StarStringsError("The StarStrings download didn't look like StarStrings.")
    return data


# -- putting it in place -------------------------------------------------------------------


def backup_path(data_dir: Path) -> Path:
    return data_dir / "starstrings" / "global.ini.previous"


def staged_path(data_dir: Path) -> Path:
    return data_dir / "starstrings" / "global.ini.waiting"


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".void-tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def set_language(channel: Path) -> bool:
    """Add "g_language = english" to user.cfg when no language is set. True if added."""
    cfg = channel / "user.cfg"
    try:
        raw = cfg.read_bytes()
    except FileNotFoundError:
        raw = b""
    text = raw.decode("utf-8", errors="replace")
    if LANGUAGE.search(text):
        return False
    sep = b"" if not raw or raw.endswith(b"\n") else b"\r\n"
    _atomic_write(cfg, raw + sep + b"g_language = english\r\n")
    return True


def check_install_allowed(channel: Path) -> None:
    """Raise with the reason if NOVA shouldn't touch this game folder."""
    if not is_live(channel):
        raise StarStringsError("StarStrings is only kept up to date for the LIVE game.")
    if not (channel / "Data.p4k").exists():
        raise StarStringsError(f"Star Citizen wasn't found in {channel}.")
    lang = language(channel)
    if lang and lang != "english":
        raise StarStringsError(
            f"Your game language is set to {lang}, so StarStrings (English) wasn't installed."
        )
    if installed(channel).foreign:
        raise StarStringsError(
            "Another global.ini is in your game folder, so StarStrings wasn't installed. "
            "Remove it to use StarStrings."
        )


def install(channel: Path, data: bytes, data_dir: Path) -> None:
    """Put a checked global.ini in place, keeping the one it replaces."""
    check_install_allowed(channel)
    target = channel / INI_PATH
    current = installed(channel)
    if current.exists and current.data:
        _atomic_write(backup_path(data_dir), current.data)
    _atomic_write(target, data)
    set_language(channel)


# -- one check, start to finish --------------------------------------------------------------


@dataclass
class Result:
    message: str = ""  # for the status bar; "" = nothing worth saying
    waiting: bool = False  # downloaded; goes in once the game closes


def run_check(
    channel: Path,
    state: dict,
    data_dir: Path,
    *,
    game_running: bool,
    get: Callable[..., tuple[int, bytes, str | None]] = http_get,
    download: Callable[[str], bytes] = http_download,
    now: float | None = None,
) -> Result:
    """Ask GitHub for the newest StarStrings and install it if it's new. Updates `state`
    (last_check, game_build, etag, release) in place; the caller saves it."""
    state["last_check"] = time.time() if now is None else now  # even if it can't install
    state["game_build"] = game_build(channel)
    check_install_allowed(channel)
    have = installed(channel)
    status, body, etag = get(RELEASE_API, state.get("etag"))
    if status == 304:
        if have.stamp is not None:
            return Result()
        status, body, etag = get(RELEASE_API, None)  # unchanged, but nothing is installed
    try:
        release = json.loads(body) if body else {}
    except ValueError as e:
        raise StarStringsError("GitHub's answer about StarStrings couldn't be read.") from e
    name = str(release.get("name") or release.get("tag_name") or "")
    asset = next((a for a in release.get("assets") or [] if a.get("name") == ASSET_NAME), None)
    if not asset or not asset.get("browser_download_url"):
        raise StarStringsError("The newest StarStrings release has no LIVE download.")
    if etag:
        state["etag"] = etag
    if name and name == state.get("release") and have.stamp is not None:
        return Result()

    data = ini_from_zip(download(asset["browser_download_url"]))
    new_stamp = stamp_of(data)
    state["release"] = name
    if have.data == data:
        return Result()
    build = new_stamp[1] if new_stamp else "?"
    if game_running:
        _atomic_write(staged_path(data_dir), data)
        return Result(
            f"A StarStrings update for game build {build} goes in when Star Citizen closes.",
            waiting=True,
        )
    install(channel, data, data_dir)
    staged_path(data_dir).unlink(missing_ok=True)
    return Result(f"StarStrings updated for game build {build}.")


def install_waiting(channel: Path, data_dir: Path) -> Result:
    """The game closed: install the download that was waiting for it."""
    staged = staged_path(data_dir)
    try:
        data = staged.read_bytes()
    except FileNotFoundError:
        return Result()
    stamp = stamp_of(data)
    if stamp is None:
        staged.unlink(missing_ok=True)
        return Result()
    install(channel, data, data_dir)
    staged.unlink(missing_ok=True)
    return Result(f"StarStrings updated for game build {stamp[1]}.")


def status_text(channel: Path | None) -> str:
    """One short line for Settings: what's installed, and whether the game is ahead of it."""
    if channel is None:
        return "Add your LIVE game folder first."
    if not is_live(channel):
        return "Only for the LIVE game."
    have = installed(channel)
    if have.foreign:
        return "Left alone: another global.ini is installed."
    if have.stamp is None:
        return "Not installed yet."
    build = game_build(channel)
    if build and build != have.build:
        return f"Installed for build {have.build}. The game is now on {build}."
    return f"Installed for game build {have.build}."
