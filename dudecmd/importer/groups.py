"""Common categories for the Categorized View of the Commands page.

The game splits its ~35 keybind categories by how it reads input (for example
"Vehicles - Targeting" and "Vehicles - Target Cycling"), not by what a player is trying
to do. The Categorized View folds them into a shorter list of everyday groups, sorted
alphabetically. The In-Game View keeps the game's own categories in the game's order.

Categories are matched by keywords, so a category the game adds later still lands in a
sensible group, and anything unknown goes to "Other".
"""

from __future__ import annotations

import re
from functools import lru_cache

IN_GAME = "in_game"
CATEGORIZED = "categorized"
VIEWS = (CATEGORIZED, IN_GAME)
VIEW_NAMES = {CATEGORIZED: "Categorized View", IN_GAME: "In-Game View"}
OTHER = "Other"

# (keyword in the game's category name, lower case) -> common category. First hit wins,
# so the more specific keywords come first.
RULES: tuple[tuple[str, str], ...] = (
    ("emote", "Emotes"),
    ("social", "Social and Comms"),
    ("voip", "Social and Comms"),
    ("hailing", "Social and Comms"),
    ("turret", "Turrets"),
    ("missile", "Weapons and Missiles"),
    ("weapon", "Weapons and Missiles"),
    ("target", "Targeting"),
    ("shield", "Shields and Countermeasures"),
    ("countermeasure", "Shields and Countermeasures"),
    ("mining", "Mining and Salvage"),
    ("salvage", "Mining and Salvage"),
    ("scan", "Scanning and Radar"),
    ("radar", "Scanning and Radar"),
    ("quantum", "Flight"),
    ("docking", "Flight"),
    ("flight - movement", "Flight"),
    ("power", "Power and Lights"),
    ("light", "Power and Lights"),
    ("ground vehicle", "Ground Vehicles"),
    ("e.v.a", "EVA"),
    ("eva", "EVA"),
    ("on foot", "On Foot"),
    ("camera", "Camera and Views"),
    ("view", "Camera and Views"),
    ("spectator", "Camera and Views"),
    ("multi function", "Cockpit and Displays"),
    ("mfd", "Cockpit and Displays"),
    ("hud", "Cockpit and Displays"),
    ("cockpit", "Cockpit and Displays"),
    ("seat", "Cockpit and Displays"),
    ("quick key", "Interactions"),
    ("interaction", "Interactions"),
    ("stop watch", "Interactions"),
    ("flight", "Flight"),
)


_PATTERNS = tuple((re.compile(r"(?<![a-z])" + re.escape(word)), name) for word, name in RULES)


@lru_cache(maxsize=1024)  # a few hundred categories, asked for on every list rebuild
def common_category(category: str, group: str = "") -> str:
    """The everyday group for one of the game's keybind categories. The category name
    decides; the game's wider group (like "FLIGHT") is only a fallback."""
    for hay in (category.lower(), group.lower()):
        for pattern, name in _PATTERNS:
            if pattern.search(hay):
                return name
    return OTHER
