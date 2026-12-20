"""Keys and combos NOVA never suggests, each with a short reason (spec A3).

From data (reserved.json), plus rules worked out at run time:
* F1 to F12: never bare. With modifiers only when no default bind in the game uses that
  F key in any form. Built from the game's own defaults at each import, so it stays
  right after a patch. (This is for a key the player picks themselves.)
* Never suggested at all: any F key (F1 to F24), the letter F, and the
  player's interact key, in any combo. The player can still pick one themselves.
* Right Alt on keyboard layouts with AltGr (German, French, Polish...), where it sends
  Ctrl + Alt.
* NOVA's own push-to-talk, Abort, and Mute keys.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from dudecmd.binds.combo import Combo

RESERVED_FILE = Path(__file__).with_name("reserved.json")
F_KEY = re.compile(r"^f([1-9]|1[0-9]|2[0-4])$")
# Interaction mode on foot and in a seat: the game's F, or whatever the player moved it to.
INTERACT_ACTIONS = ("player_choice/pc_interaction_mode", "spaceship_view/v_view_interact")

# Draft wording, waiting on copy approval (spec 0A).
WHY_F_KEY = "The game uses this F key"
WHY_BARE_F_KEY = "F keys are only suggested with a modifier"
WHY_ALTGR = "On your keyboard layout Right Alt types extra characters"
WHY_OWN = "NOVA uses it"
WHY_NO_F_KEYS = "F keys are never suggested"
WHY_LETTER_F = "F is Star Citizen's interact key"
WHY_INTERACT = "It's your interact key"


def is_f_key(token: str) -> bool:
    return bool(F_KEY.match(token))


@dataclass
class Reserved:
    keys: dict[str, str] = field(default_factory=dict)  # key -> reason, in any combo
    combos: dict[Combo, str] = field(default_factory=dict)  # exact combos
    f_keys_in_game: set[str] = field(default_factory=set)
    altgr: bool = False
    interact_keys: set[str] = field(default_factory=set)

    @classmethod
    def load(
        cls,
        *,
        default_keys: Iterable[str] = (),
        own_hotkeys: Iterable[str] = (),
        altgr: bool = False,
        interact_keys: Iterable[str] = (),
        path: Path = RESERVED_FILE,
    ) -> Reserved:
        """default_keys: every key any default bind in the game uses, in any form.
        own_hotkeys: NOVA's trigger texts ("capslock", "lalt+v", "mouse4"...)."""
        data = json.loads(path.read_text(encoding="utf-8"))
        r = cls(altgr=altgr, interact_keys=set(interact_keys))
        for entry in data.get("keys", []):
            for k in entry["keys"]:
                r.keys[k] = entry["reason"]
        for entry in data.get("combos", []):
            r.combos[Combo.parse(entry["combo"])] = entry["reason"]
        r.f_keys_in_game = {k for k in default_keys if is_f_key(k)}
        for text in own_hotkeys:
            if not text or text.startswith("joy:") or text.startswith("mouse"):
                continue
            try:
                combo = Combo.parse(text)
            except (IndexError, ValueError):
                continue
            if combo.modifiers:
                r.combos[combo] = WHY_OWN
            else:
                r.keys[combo.key] = WHY_OWN
        return r

    def why(self, combo: Combo) -> str | None:
        """The reason a combo is never suggested, or None if it may be."""
        if combo.key in self.keys:
            return self.keys[combo.key]
        if combo in self.combos:
            return self.combos[combo]
        if is_f_key(combo.key):
            if not combo.modifiers:
                return WHY_BARE_F_KEY
            if combo.key in self.f_keys_in_game:
                return WHY_F_KEY
        if self.altgr and "ralt" in combo.modifiers:
            return WHY_ALTGR
        return None

    def allows(self, combo: Combo) -> bool:
        return self.why(combo) is None

    def why_not_suggested(self, combo: Combo) -> str | None:
        """why(), plus the keys NOVA never suggests but a player may pick."""
        if is_f_key(combo.key):
            return WHY_NO_F_KEYS
        if combo.key == "f":
            return WHY_LETTER_F
        if combo.key in self.interact_keys:
            return WHY_INTERACT
        return self.why(combo)

    def suggestable(self, combo: Combo) -> bool:
        return self.why_not_suggested(combo) is None
