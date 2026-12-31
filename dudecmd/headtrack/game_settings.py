"""Star Citizen's own options that matter for head tracking, and a suggested set.

The game keeps its options in attributes.xml in the player's profile folder. NOVA reads
the ones below, shows the player their value beside the suggested one, and can write
the ones they tick. It writes only while the game is closed (the game rewrites the file
when it exits), keeps a backup of the file as it was, and can put that back.

The suggested values are the project author's own, captured on game version 5.0.205.
Only options whose meaning is known are listed.
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, replace
from pathlib import Path
from xml.sax.saxutils import quoteattr

from dudecmd import system

ATTRIBUTES_REL = Path("USER") / "Client" / "0" / "Profiles" / "default" / "attributes.xml"
BACKUP_NAME = "attributes.before-nova-head-tracking.xml"

NEEDED, SUGGESTED, YOUR_CALL = "Needed", "Suggested", "Your call"


@dataclass(frozen=True)
class Option:
    attr: str
    value: str
    name: str  # what the player reads
    shows: str  # the suggested value, in words
    why: str
    kind: str = SUGGESTED


OPTIONS = (
    Option(
        "HeadtrackingSource",
        "1",
        "Head tracking source",
        "TrackIR",
        "The game reads NOVA's head tracking as a TrackIR.",
        NEEDED,
    ),
    Option(
        "EnableFacewareSystemLive",
        "0",
        "FOIP (face over IP)",
        "Off",
        "FOIP takes the camera, and then NOVA can't use it.",
        NEEDED,
    ),
    Option(
        "HeadtrackingGlobalSmoothingRotation",
        "0",
        "The game's rotation smoothing",
        "0",
        "NOVA already smooths. Smoothing twice adds lag.",
    ),
    Option(
        "HeadtrackingGlobalSmoothingPosition",
        "0",
        "The game's position smoothing",
        "0",
        "The same as rotation smoothing.",
    ),
    Option(
        "HeadtrackingEnableSeatPositionOffset",
        "0",
        "Leaning moves the seated view",
        "Off",
        "Stops the view sliding as you shift in your chair.",
    ),
    Option(
        "HeadtrackingDisableDuringIM",
        "1",
        "Pause in Interaction Mode",
        "On",
        "The view holds still while you point at a button or a screen.",
    ),
    Option(
        "LookAheadEnabledSpaceship",
        "0",
        "Look ahead in ships",
        "Off",
        "With it on, the game also steers the view into turns. It adds a sense of motion.",
        YOUR_CALL,
    ),
    Option(
        "GForceHeadBobScale",
        "0",
        "G-force head movement",
        "0",
        "Off gives a steadier view. On adds weight in hard maneuvers.",
        YOUR_CALL,
    ),
)
ROLL = Option(
    "HeadtrackingEnableRollSeat",
    "0",
    "Head roll while seated",
    "Off",
    "Matches NOVA's Head tilt slider: off keeps the horizon level.",
)


LEAN = "HeadtrackingEnableSeatPositionOffset"


def options(roll: float = 0.0, lean: float = 0.0) -> list[Option]:
    """The suggested set. Roll in the seat follows NOVA's own Head tilt slider. Off is
    always the suggestion for leaning, but it isn't ticked for a player using Lean to zoom:
    applying it would stop their zoom."""
    seat_roll = ROLL
    if roll > 0:
        seat_roll = Option(ROLL.attr, "1", ROLL.name, "On", "You have NOVA's Head tilt slider up.")
    rest = [
        replace(o, kind=YOUR_CALL, why="NOVA's Lean to zoom only works with this on.")
        if o.attr == LEAN and lean > 0
        else o
        for o in OPTIONS[2:]
    ]
    return [*OPTIONS[:2], seat_roll, *rest]


def attributes_path(channel) -> Path | None:
    """The options file for a game folder (…/StarCitizen/LIVE), if it's there."""
    if not channel:
        return None
    path = Path(channel) / ATTRIBUTES_REL
    return path if path.is_file() else None


def _pattern(attr: str) -> re.Pattern:
    return re.compile(r'(<Attr\s+name="' + re.escape(attr) + r'"\s+value=")([^"]*)(")')


def read(path: Path, wanted: list[Option]) -> dict[str, str | None]:
    """The player's value for each option; None where the file doesn't have it, which
    means the game's default. Only these options are looked at: the file holds other
    things NOVA has no business reading."""
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    out: dict[str, str | None] = {}
    for o in wanted:
        m = _pattern(o.attr).search(text)
        out[o.attr] = m.group(2) if m else None
    return out


def same(mine: str | None, suggested: str) -> bool:
    if mine is None:
        return False
    try:
        return float(mine) == float(suggested)
    except ValueError:
        return mine == suggested


def apply(path: Path, chosen: list[Option], game_running=None) -> Path:
    """Write the chosen options. Returns the backup's path. Everything else in the file
    is left byte for byte as it was."""
    if (game_running or system.game_running)():
        raise system.SystemProblem(
            "Close Star Citizen first. The game rewrites its options when it exits, which "
            "would undo this."
        )
    path = Path(path)
    backup = path.with_name(BACKUP_NAME)
    if not backup.exists():  # keep the oldest: that's the player's own setup
        shutil.copy2(path, backup)
    raw = path.read_bytes()
    newline = "\r\n" if b"\r\n" in raw else "\n"
    text = raw.decode("utf-8", errors="surrogateescape")
    for o in chosen:
        pattern = _pattern(o.attr)
        if pattern.search(text):
            text = pattern.sub(lambda m, v=o.value: m.group(1) + v + m.group(3), text, count=1)
        else:
            line = f" <Attr name={quoteattr(o.attr)} value={quoteattr(o.value)}/>{newline}"
            end = text.rfind("</Attributes>")
            if end < 0:
                raise system.SystemProblem("NOVA couldn't read the game's options file.")
            text = text[:end] + line + text[end:]
    tmp = path.with_suffix(".nova-tmp")
    tmp.write_bytes(text.encode("utf-8", errors="surrogateescape"))
    tmp.replace(path)
    return backup


def has_backup(path: Path) -> bool:
    return Path(path).with_name(BACKUP_NAME).is_file()


def restore(path: Path, game_running=None) -> None:
    """Put the options file back the way it was before NOVA first changed it."""
    if (game_running or system.game_running)():
        raise system.SystemProblem("Close Star Citizen first, then put your settings back.")
    path = Path(path)
    backup = path.with_name(BACKUP_NAME)
    if backup.is_file():
        shutil.copy2(backup, path)
        backup.unlink()
