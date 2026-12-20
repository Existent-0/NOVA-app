"""Free keyboard combos for an action, ranked, each with a reason (spec A4).

Pure functions over the action list, the occupancy map, and the reserved keys. Nothing
here reads or writes a file. Two purposes:

* hands: for pressing yourself. Fewer modifiers, left-hand keys (the right hand is on the
  mouse), close to related actions.
* voice: only voice commands and the Macro Pad press it. Awkward combos nobody presses by
  accident: two or three modifiers, right-side modifiers, the number pad, rare keys.

Every weight is in WEIGHTS so the ranking can be tuned in one place. Reasons are draft
wording waiting on copy approval (spec 0A).
"""

from __future__ import annotations

import itertools
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from dudecmd.binds.combo import KINDS, Combo, layer_label
from dudecmd.binds.contexts import Contexts
from dudecmd.binds.occupancy import Occupancy
from dudecmd.binds.reserved import Reserved, is_f_key
from dudecmd.importer.model import Action

HANDS = "hands"
VOICE = "voice"

WEIGHTS = {
    # hands
    "hands_per_modifier": -1.5,
    "hands_right_modifier": -1.0,
    "hands_left_key": 2.0,
    "hands_right_side_key": -2.5,
    "hands_near_sibling": 2.0,  # per sibling within reach, up to 3
    # voice
    "voice_bare_key": -12.0,
    "voice_one_modifier": 0.0,
    "voice_two_modifiers": 4.0,
    "voice_three_modifiers": 3.0,
    "voice_right_modifier": 1.0,
    "voice_rare_key": 2.0,
    # both
    "family_layer": 3.0,  # the layer siblings in the same category use
    "family_region": 2.0,  # the same part of the keyboard as the siblings
    "familiar_layer": 1.5,  # a layer the player already uses
    "pair_neighbor": 6.0,  # same layer as the action's pair, on the next key
    "pair_extra_modifier": 4.0,  # the pair's key with one more modifier
    # The layer holds a key bound on its own (Left Shift: Boost). Kept soft: players use
    # these layers freely.
    "lone_modifier": -1.0,
    "f_key": -8.0,  # F keys go last
}

# Draft wording (spec 0A).
WHY = {
    "family_layer": "Same modifiers as other {category} keybinds",
    "family_region": "Near your other {category} keybinds",
    "familiar_layer": "A layer you already use",
    "pair": "Next to {other}",
    "pair_extra": "{other} with one more modifier",
    "left": "Easy to reach with your left hand",
    "few": "No modifier to hold",
    "awkward": "Hard to press by accident",
    "rare": "A key you rarely press",
}

# Keyboard positions (column, row) for distance. Main block rows 0-4, then the
# navigation cluster and the number pad to the right.
_ROWS = (
    ("grave", "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "minus", "equals"),
    ("tab", "q", "w", "e", "r", "t", "y", "u", "i", "o", "p", "lbracket", "rbracket", "backslash"),
    ("capslock", "a", "s", "d", "f", "g", "h", "j", "k", "l", "semicolon", "apostrophe"),
    ("z", "x", "c", "v", "b", "n", "m", "comma", "period", "slash"),
)
POS: dict[str, tuple[float, float]] = {}
for _r, _keys in enumerate(_ROWS):
    for _c, _k in enumerate(_keys):
        POS[_k] = (_c + (0.5 if _r == 3 else 0) + (1 if _k != "capslock" and _r == 2 else 0), _r)
POS["space"] = (6.0, 4.0)
POS["backspace"] = (13.0, 0.0)
for _k, _p in {
    "insert": (15, 0), "home": (16, 0), "pgup": (17, 0),
    "delete": (15, 1), "end": (16, 1), "pgdn": (17, 1),
    "up": (16, 3), "left": (15, 4), "down": (16, 4), "right": (17, 4),
    "np_divide": (20, 0), "np_multiply": (21, 0), "np_subtract": (22, 0),
    "np_7": (19, 1), "np_8": (20, 1), "np_9": (21, 1), "np_add": (22, 1.5),
    "np_4": (19, 2), "np_5": (20, 2), "np_6": (21, 2),
    "np_1": (19, 3), "np_2": (20, 3), "np_3": (21, 3),
    "np_0": (19.5, 4), "np_period": (21, 4),
}.items():  # fmt: skip
    POS[_k] = (float(_p[0]), float(_p[1]))

F_KEYS = tuple(f"f{i}" for i in range(1, 13))
CANDIDATE_KEYS = tuple(k for k in POS if k not in ("grave", "capslock")) + F_KEYS
LEFT_KEYS = frozenset("1 2 3 4 5 q w e r t a s d f g z x c v b tab".split())
NUMPAD = frozenset(k for k in POS if k.startswith("np_"))
NAV = frozenset("insert home pgup delete end pgdn up down left right".split())
PUNCT = frozenset(
    "minus equals lbracket rbracket backslash semicolon apostrophe comma period slash".split()
)
RARE = NUMPAD | NAV | PUNCT

# Keys that read as a pair: the first is "up / next / increase", the second the other way.
NATURAL_PAIRS = (
    ("np_8", "np_2"), ("np_6", "np_4"), ("np_9", "np_3"), ("np_add", "np_subtract"),
    ("np_multiply", "np_divide"), ("pgup", "pgdn"), ("home", "end"), ("up", "down"),
    ("right", "left"), ("rbracket", "lbracket"), ("equals", "minus"), ("period", "comma"),
    ("insert", "delete"),
)  # fmt: skip
_PAIR_OF = {a: b for a, b in NATURAL_PAIRS} | {b: a for a, b in NATURAL_PAIRS}

# Action names that come in pairs: v_shield_raise_level_front / ..._lower_..., _next/_prev.
_NAME_PAIRS = (
    ("increase", "decrease"), ("inc", "dec"), ("next", "prev"), ("next", "previous"),
    ("up", "down"), ("on", "off"), ("forward", "backward"), ("fwd", "back"),
    ("left", "right"), ("raise", "lower"), ("open", "close"), ("lock", "unlock"),
    ("deploy", "retract"), ("extend", "retract"), ("in", "out"), ("max", "min"),
)  # fmt: skip


def all_layers() -> list[frozenset[str]]:
    """Every modifier set with at most one of each kind (Ctrl, Shift, Alt): 27 in all."""
    out = []
    for ctrl, shift, alt in itertools.product(
        (None, "lctrl", "rctrl"), (None, "lshift", "rshift"), (None, "lalt", "ralt")
    ):
        out.append(frozenset(m for m in (ctrl, shift, alt) if m))
    return out


def neighbor(key: str) -> str | None:
    """The key that naturally pairs with this one: its opposite, else the one beside it."""
    if key in _PAIR_OF:
        return _PAIR_OF[key]
    if key not in POS:
        return None
    x, y = POS[key]
    best = [k for k, (kx, ky) in POS.items() if ky == y and 0.5 < kx - x <= 1.5]
    return min(best, key=lambda k: POS[k][0]) if best else None


def distance(a: str, b: str) -> float:
    if a not in POS or b not in POS:
        return 99.0
    (ax, ay), (bx, by) = POS[a], POS[b]
    return ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5


def find_partner(action: Action, actions: Iterable[Action]) -> Action | None:
    """The other half of a pair (Increase / Decrease, Next / Previous...) in the same map."""
    words = action.name.lower().split("_")
    by_name = {a.name.lower(): a for a in actions if a.action_map == action.action_map}
    for a, b in _NAME_PAIRS:
        for i, w in enumerate(words):
            other = b if w == a else a if w == b else None
            if other is None:
                continue
            name = "_".join([*words[:i], other, *words[i + 1 :]])
            if name in by_name and name != action.name.lower():
                return by_name[name]
    return None


def keyboard_combos(action: Action) -> list[Combo]:
    return [c for b in action.binds if (c := Combo.from_bind(b)) is not None]


@dataclass(frozen=True)
class Suggestion:
    combo: Combo
    activation_mode: str | None
    score: float
    reasons: tuple[str, ...]

    @property
    def layer(self) -> str:
        return layer_label(self.combo.layer)


@dataclass
class _Family:
    layers: Counter
    keys: list[str]
    region: str | None


def _region(key: str) -> str:
    if key in NUMPAD:
        return "numpad"
    if key in NAV:
        return "nav"
    if is_f_key(key):
        return "f"
    return "main"


def _family(action: Action, actions: Iterable[Action]) -> _Family:
    layers: Counter = Counter()
    keys: list[str] = []
    for a in actions:
        if a.id == action.id or a.category != action.category:
            continue
        for c in keyboard_combos(a):
            layers[c.layer] += 1
            keys.append(c.key)
    regions = Counter(_region(k) for k in keys)
    region = regions.most_common(1)[0][0] if regions else None
    return _Family(layers, keys, region)


def _base(combo: Combo, purpose: str) -> tuple[float, list[str]]:
    w, mods, key = WEIGHTS, combo.modifiers, combo.key
    rights = sum(1 for m in mods if m.startswith("r"))
    score, why = 0.0, []
    if purpose == HANDS:
        score += w["hands_per_modifier"] * len(mods) + w["hands_right_modifier"] * rights
        if key in LEFT_KEYS:
            score += w["hands_left_key"]
            why.append(WHY["left"])
        elif key in NUMPAD or key in NAV or POS.get(key, (0, 0))[0] >= 7:
            score += w["hands_right_side_key"]
        if not mods:
            why.append(WHY["few"])
    else:
        n = len(mods)
        score += {
            0: w["voice_bare_key"],
            1: w["voice_one_modifier"],
            2: w["voice_two_modifiers"],
        }.get(n, w["voice_three_modifiers"])
        score += w["voice_right_modifier"] * rights
        if n >= 2:
            why.append(WHY["awkward"])
        if key in RARE:
            score += w["voice_rare_key"]
            why.append(WHY["rare"])
    if is_f_key(key):
        score += w["f_key"]
    return score, why


class Suggester:
    """Ranks free combos. Build once per import; call suggest() per action."""

    def __init__(
        self,
        actions: list[Action],
        occupancy: Occupancy,
        reserved: Reserved,
        contexts: Contexts | None = None,
    ) -> None:
        self.actions = actions
        self.occupancy = occupancy
        self.reserved = reserved
        self.contexts = contexts  # None: strict, a combo used anywhere is taken
        self.layers = all_layers()
        self._familiar = occupancy.layers()
        self._lone = occupancy.lone_modifiers()

    def candidates(self) -> list[Combo]:
        out = []
        for layer in self.layers:
            for key in CANDIDATE_KEYS:
                combo = Combo(layer, key)
                if self.reserved.suggestable(combo):
                    out.append(combo)
        return out

    def free(self, combo: Combo, action: Action) -> bool:
        return self.reserved.suggestable(combo) and self.occupancy.is_free(
            combo, action.action_map, self.contexts, ignore=action.id
        )

    def _score(
        self, combo: Combo, action: Action, purpose: str, fam: _Family, pair: list[Combo]
    ) -> tuple[float, list[str]]:
        w = WEIGHTS
        score, why = _base(combo, purpose)
        if fam.layers and combo.layer in fam.layers:
            score += w["family_layer"] * min(1.0, fam.layers[combo.layer] / 2)
            why.insert(0, WHY["family_layer"].format(category=action.category))
        if fam.region and _region(combo.key) == fam.region and fam.region != "main":
            score += w["family_region"]
            why.append(WHY["family_region"].format(category=action.category))
        if purpose == HANDS and fam.keys:
            near = sum(1 for k in fam.keys if distance(k, combo.key) <= 1.5)
            score += w["hands_near_sibling"] * min(3, near)
        if self._familiar.get(combo.layer) and combo.layer:
            score += w["familiar_layer"]
            why.append(WHY["familiar_layer"])
        for m in combo.modifiers:
            if m in self._lone:
                score += w["lone_modifier"]
        for p in pair:
            if p.layer == combo.layer and neighbor(p.key) == combo.key:
                score += w["pair_neighbor"]
                why.insert(0, WHY["pair"].format(other=p.label()))
            elif p.key == combo.key and p.layer < combo.layer and len(combo.layer - p.layer) == 1:
                if all(KINDS[m] != KINDS[n] for m in combo.layer - p.layer for n in p.layer):
                    score += w["pair_extra_modifier"]
                    why.insert(0, WHY["pair_extra"].format(other=p.label()))
        return score, why

    def suggest(self, action: Action, purpose: str = HANDS, limit: int = 5) -> list[Suggestion]:
        fam = _family(action, self.actions)
        partner = find_partner(action, self.actions)
        pair = keyboard_combos(partner) if partner else []
        ranked = []
        for combo in self.candidates():
            if not self.occupancy.is_free(
                combo, action.action_map, self.contexts, ignore=action.id
            ):
                continue
            score, why = self._score(combo, action, purpose, fam, pair)
            ranked.append((score, combo, why))
        ranked.sort(key=lambda t: (-t[0], len(t[1].modifiers), t[1].key, sorted(t[1].modifiers)))
        out = []
        for score, combo, why in ranked[:limit]:
            reasons = tuple(dict.fromkeys(why))[:2]
            out.append(Suggestion(combo, action.activation_mode, round(score, 2), reasons))
        return out

    def suggest_pair(
        self, action: Action, partner: Action, purpose: str = HANDS, limit: int = 3
    ) -> list[tuple[Suggestion, Suggestion]]:
        """Matched pairs for two unbound halves: the same layer on two keys that belong
        together, or one key with and without one more modifier."""
        fam = _family(action, self.actions)
        out = []
        for combo in self.candidates():
            other_key = neighbor(combo.key)
            if other_key is None:
                continue
            other = Combo(combo.layer, other_key)
            if not (self.free(combo, action) and self.free(other, partner)):
                continue
            s1, why = self._score(combo, action, purpose, fam, [])
            s2, _ = self._score(other, partner, purpose, fam, [])
            out.append((s1 + s2, combo, other, why))
        out.sort(key=lambda t: (-t[0], len(t[1].modifiers), t[1].key))
        pairs = []
        for score, a, b, why in out[:limit]:
            reason = (WHY["pair"].format(other=b.label()), *dict.fromkeys(why))[:2]
            pairs.append(
                (
                    Suggestion(a, action.activation_mode, round(score / 2, 2), reason),
                    Suggestion(b, partner.activation_mode, round(score / 2, 2), ()),
                )
            )
        return pairs

    def suggest_many(self, actions: list[Action], purpose: str = VOICE) -> dict[str, Suggestion]:
        """One combo each for many actions (Bind Unbound Actions). Each pick counts as
        taken before the next, so no two collide. Pairs are bound side by side."""
        picks: dict[str, Suggestion] = {}
        wanted = {a.id for a in actions}
        for a in actions:
            if a.id in picks:
                continue
            partner = find_partner(a, self.actions)
            if partner is not None and partner.id in wanted and partner.id not in picks:
                pairs = self.suggest_pair(a, partner, purpose, limit=1)
                if pairs:
                    s1, s2 = pairs[0]
                    picks[a.id], picks[partner.id] = s1, s2
                    self.occupancy.add(s1.combo, a)
                    self.occupancy.add(s2.combo, partner)
                    continue
            best = self.suggest(a, purpose, limit=1)
            if best:
                picks[a.id] = best[0]
                self.occupancy.add(best[0].combo, a)
        return picks


def suggestion_text(s: Suggestion) -> str:
    """ "Right Ctrl + Num 8 · Same modifiers as other Shields keybinds" (draft)."""
    return " · ".join([s.combo.label(), *s.reasons])


def explain_taken(occupancy: Occupancy, combo: Combo, action: Action) -> str | None:
    """Why a key the player picked can't be used, in their words, or None if it's free."""
    users = occupancy.clashes(combo, action.action_map, None, ignore=action.id)
    if not users:
        return None
    names = sorted({u.label for u in users})
    more = f" and {len(names) - 1} more" if len(names) > 1 else ""
    return f"Already used by {names[0]}{more}"
