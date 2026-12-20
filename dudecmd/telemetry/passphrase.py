"""The telemetry passphrase, read from the game's own player profile.

When Game Telemetry is turned on with no passphrase set, the game makes one and saves it as
GameTelemetryPassphrase in <channel>/USER/Client/<n>/Profiles/default/attributes.xml. Void
Command reads it there, so the player never has to copy it. Never log the value.
"""

from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

ATTRIBUTE = "GameTelemetryPassphrase"
CHANNELS = ("LIVE", "PTU", "EPTU", "TECH-PREVIEW", "HOTFIX")
MAX_LEN = 128

# Why no passphrase was found.
NO_GAME = "no_game"  # no channel folder to look in
NO_PROFILE = "no_profile"  # the game hasn't saved a profile yet
NO_PASSPHRASE = "no_passphrase"  # Game Telemetry hasn't been turned on yet
INVALID = "invalid"  # something's there, but not a passphrase the game would accept


@dataclass(frozen=True)
class Found:
    passphrase: str
    channel: str  # LIVE, PTU, ...
    file: Path
    modified: float


def valid(value: str) -> bool:
    """What the game accepts: 1 to 128 printable ASCII characters, no space at either end."""
    return (
        0 < len(value) <= MAX_LEN
        and value == value.strip(" ")
        and all(0x20 <= ord(c) <= 0x7E for c in value)
    )


def _child(folder: Path, name: str) -> Path | None:
    """A folder's entry by name, ignoring case (the game writes USER and user both ways)."""
    try:
        for entry in os.scandir(folder):
            if entry.name.lower() == name.lower():
                return Path(entry.path)
    except OSError:
        pass
    return None


def profile_files(channel: Path) -> list[Path]:
    """Every client's default profile in a channel folder, newest first. On Linux a USER
    and a user folder can both be there (they're one folder on Windows): look in each."""
    try:
        users = [Path(e.path) for e in os.scandir(channel) if e.name.lower() == "user"]
    except OSError:
        return []
    entries = []
    for user in users:
        clients = _child(user, "Client")
        if clients is not None:
            try:
                entries += list(os.scandir(clients))
            except OSError:
                pass
    files = []
    for client in entries:
        profiles = _child(Path(client.path), "Profiles")
        default = _child(profiles, "default") if profiles else None
        attrs = _child(default, "attributes.xml") if default else None
        if attrs is not None and attrs.is_file():
            files.append(attrs)
    return sorted(files, key=lambda f: (-f.stat().st_mtime, str(f)))


def read(xml: bytes | str) -> str | None:
    """The passphrase in an attributes.xml, or None. Raises ValueError for one the game
    wouldn't accept."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return None
    for attr in root.iter("Attr"):
        if attr.get("name") == ATTRIBUTE:
            value = attr.get("value")
            if value is None or not value.strip():
                return None
            if not valid(value):
                raise ValueError("not a valid passphrase")
            return value
    return None


def channels_near(folder: str | Path | None) -> list[Path]:
    """The channel folders to look in: the one NOVA imports keybinds from, then its
    sister channels (a player testing on PTU still has LIVE chosen)."""
    if not folder:
        return []
    chosen = Path(folder)
    out = [chosen]
    parent = chosen.parent
    for name in CHANNELS:
        sib = parent / name
        if sib != chosen and sib.is_dir():
            out.append(sib)
    return out


def channels_from_config(config: dict) -> list[Path]:
    """The chosen channel and its sisters, then any other channel the player added."""
    out = channels_near(config.get("active_channel"))
    for c in config.get("channels") or []:
        for p in channels_near(c):
            if p not in out:
                out.append(p)
    return out


def find(channels: list[Path]) -> Found | str:
    """The newest passphrase across the channels' profiles, or why there's none."""
    if not any(c.is_dir() for c in channels):
        return NO_GAME
    best: Found | None = None
    seen_profile = invalid = False
    for channel in channels:
        for f in profile_files(channel):
            seen_profile = True
            try:
                value = read(f.read_bytes())
            except ValueError:
                invalid = True
                continue
            except OSError:
                continue
            if value is None:
                continue
            m = f.stat().st_mtime
            if best is None or m > best.modified:
                best = Found(value, channel.name, f, m)
    if best is not None:
        return best
    if invalid:
        return INVALID
    return NO_PASSPHRASE if seen_profile else NO_PROFILE
