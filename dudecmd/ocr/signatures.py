"""What a mining scan's signature value means.

A scan shows one rock's signature times the number of rocks. Each ship ore has its own
value for one rock, and its rarity caps how many rocks a cluster can have.

Other deposits share one value each, whatever is in them: every ROC mineable gem shows
4,000 a deposit, every FPS (hand) mineable gem 3,000, and salvage 2,000 a piece.

The values are from Star Citizen 4.10.3. They rarely change; tools/check_signatures.py
looks for each one in the game's data after a patch.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

GAME_VERSION = "4.10.3"

RARITY_MAX = {"Legendary": 2, "Epic": 3, "Rare": 4, "Uncommon": 5, "Common": 6}

# (name, one rock's signature, rarity), ship mining.
ORES: list[tuple[str, int, str]] = [
    ("Quantainium", 3170, "Legendary"),
    ("Stileron", 3185, "Legendary"),
    ("Savrilium", 3200, "Legendary"),
    ("Ouratite", 3370, "Epic"),
    ("Riccite", 3385, "Epic"),
    ("Lindinium", 3400, "Epic"),
    ("Beryl", 3540, "Rare"),
    ("Taranite", 3555, "Rare"),
    ("Borase", 3570, "Rare"),
    ("Gold", 3585, "Rare"),
    ("Bexalite", 3600, "Rare"),
    ("Laranite", 3825, "Uncommon"),
    ("Aslarite", 3840, "Uncommon"),
    ("Titanium", 3855, "Uncommon"),
    ("Tungsten", 3870, "Uncommon"),
    ("Agricium", 3885, "Uncommon"),
    ("Torite", 3900, "Uncommon"),
    ("Hephaestanite", 4180, "Common"),
    ("Tin", 4195, "Common"),
    ("Quartz", 4210, "Common"),
    ("Corundum", 4225, "Common"),
    ("Copper", 4240, "Common"),
    ("Silicon", 4255, "Common"),
    ("Iron", 4270, "Common"),
    ("Aluminum", 4285, "Common"),
    ("Ice", 4300, "Common"),
]

# (name, one deposit's signature, the most a scan shows).
DEPOSITS: list[tuple[str, int, int]] = [
    ("Debris", 2000, 15),  # first where a value could be more than one
    # ROC gem clusters spawn big: players see 18 (72,000). 24 (96,000) is the most a
    # five-digit read can hold, and a misread almost never lands on a multiple of 4,000.
    ("ROC Mineable", 4000, 24),
    ("FPS Mineable", 3000, 10),
]


@dataclass(frozen=True)
class Match:
    name: str
    count: int
    rarity: str = ""  # ship ores only

    @property
    def text(self) -> str:
        return f"{self.name} × {self.count}"


def _table() -> dict[int, list[Match]]:
    table: dict[int, list[Match]] = {}
    for name, value, rarity in ORES:
        for n in range(1, RARITY_MAX[rarity] + 1):
            table.setdefault(value * n, []).append(Match(name, n, rarity))
    for name, value, most in DEPOSITS:
        for n in range(1, most + 1):
            table.setdefault(value * n, []).append(Match(name, n))
    return table


TABLE = _table()

# A round value up to this that Debris could be is taken as Debris: small salvage fields
# are far more common than that many gem deposits together. Past it, every option shows.
DEBRIS_UP_TO = 20000


def identify(value: int) -> list[Match]:
    """What a scan value can be, ship ores first. Empty when it can't be a scan: a
    misread number almost never lands on a real value."""
    matches = list(TABLE.get(value, ()))
    if value <= DEBRIS_UP_TO and any(m.name == "Debris" for m in matches):
        return [m for m in matches if m.name == "Debris"]
    return matches


_NUMBER = re.compile(r"(?<![\d.,])(\d{1,2}[,.\s]?\d{3})(?![\d]|[.,]\d)")


def numbers_in(text: str) -> list[int]:
    """Whole numbers from 1,000 to 99,999 in a line of text: "6,340", "6340", or "6 340"."""
    out = []
    for m in _NUMBER.finditer(text):
        digits = re.sub(r"\D", "", m.group(1))
        if digits:
            out.append(int(digits))
    return out


@dataclass(frozen=True)
class Scan:
    value: int
    matches: tuple[Match, ...]

    @property
    def value_text(self) -> str:
        return f"{self.value:,}"
