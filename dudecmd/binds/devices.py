"""Which stick is which: NOVA reads sticks through SDL2, Star Citizen numbers them
js1, js2... in actionmaps.xml. No Qt here.

Both sides name a device by USB vendor and product id: SDL inside its GUID string, the game
inside the `{PPPPVVVV-0000-0000-0000-504944564944}` it appends to the product name. Two
sticks with the same ids (two vJoy devices, two of the same stick) can't be told apart that
way; then they're paired in order (SDL's first with the game's lowest number) and the
answer is marked `assumed`, so the page can say so and offer a swap.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

_GAME_GUID = re.compile(r"\{([0-9A-Fa-f]{4})([0-9A-Fa-f]{4})-0000-0000-0000-504944564944\}")


def sdl_ids(guid: str) -> tuple[int, int] | None:
    """(vendor, product) from an SDL2 GUID string, or None when it doesn't carry them."""
    g = guid.lower()
    if len(g) != 32 or g[12:16] != "0000" or g[20:24] != "0000":
        return None
    try:
        vid = int(g[10:12] + g[8:10], 16)
        pid = int(g[18:20] + g[16:18], 16)
    except ValueError:
        return None
    return (vid, pid) if vid else None


def game_ids(product: str) -> tuple[int, int] | None:
    """(vendor, product) from the game's "Name {PPPPVVVV-...-504944564944}"."""
    m = _GAME_GUID.search(product)
    if not m:
        return None
    return int(m.group(2), 16), int(m.group(1), 16)


def clean_name(product: str) -> str:
    return re.sub(r"\s*\{[0-9A-Fa-f-]+\}\s*$", "", product).strip()


@dataclass(frozen=True)
class GameStick:
    instance: int  # js1 -> 1
    name: str
    ids: tuple[int, int] | None


def game_sticks(actionmaps: Path) -> list[GameStick]:
    """The sticks Star Citizen lists in actionmaps.xml, by number."""
    try:
        root = ET.fromstring(Path(actionmaps).read_bytes())
    except (OSError, ET.ParseError):
        return []
    out = []
    for o in root.iter("options"):
        product = o.get("Product")
        if o.get("type") != "joystick" or not product:
            continue
        try:
            inst = int(o.get("instance", "0"))
        except ValueError:
            continue
        out.append(GameStick(inst, clean_name(product), game_ids(product)))
    return sorted(out, key=lambda s: s.instance)


@dataclass(frozen=True)
class SdlStick:
    guid: str
    occurrence: int  # 1 = the first connected device with this GUID
    name: str


@dataclass(frozen=True)
class Match:
    stick: GameStick
    assumed: bool  # more than one stick looks the same; paired by order


def _same(s: SdlStick, g: GameStick) -> bool:
    ids = sdl_ids(s.guid)
    if ids is not None and g.ids is not None:
        return ids == g.ids
    return s.name.strip().lower() == g.name.strip().lower()


def game_stick_for(
    pressed: SdlStick, connected: list[SdlStick], game: list[GameStick]
) -> Match | None:
    """The game's stick for the one the player just pressed a button on."""
    candidates = [g for g in game if _same(pressed, g)]
    if not candidates:
        return None
    twins = sorted(
        (s for s in connected if _same(s, candidates[0])),
        key=lambda s: (s.guid, s.occurrence),
    )
    if pressed not in twins:
        twins.append(pressed)
    i = twins.index(pressed)
    if i >= len(candidates):
        return None
    return Match(candidates[i], assumed=len(candidates) > 1)
