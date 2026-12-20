"""Situations and essentials for the Keybind Builder (spec 6.2, 6.3, B0). No Qt here.

A **situation** is where you are in the game (Ship Flight, On Foot), mapped to the game's
action maps. **Essentials** are what matters most in each, in order. A **choice** is an
action the game offers both as one toggle and as separate on and off actions (or as
a hold).

The data lives in situations.json and essentials.json, checked against the game's
defaultProfile.xml by tools/check_situations.py.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from dudecmd.binds.axes import AxisIntent

HERE = Path(__file__).parent


@dataclass(frozen=True)
class Choice:
    """Something the game lets you work two ways. Pair: one toggle, or separate on and
    off actions (landing gear: toggle, or deploy and retract). Hold: a toggle, or an action
    that's on only while you hold it (E.S.P.)."""

    situation: str
    name: str  # "Landing gear"
    toggle: str  # action ids: "spaceship_movement/v_toggle_landing_system"
    on: str = ""
    off: str = ""
    on_word: str = "On"  # "Deploy"
    off_word: str = "Off"  # "Retract"
    hold: str = ""  # a hold choice's hold action (no on or off)
    everyday: bool = False  # offered by every goal; the rest only by Total Binding
    also: tuple[str, ...] = ()  # goes with the toggle: Previous Operator Mode
    each: tuple[str, ...] = ()  # an each choice: one action per mode (Set Guns Mode)

    @property
    def is_hold(self) -> bool:
        return bool(self.hold)

    @property
    def is_each(self) -> bool:
        """Cycle through modes, or a button for each mode (operator modes)."""
        return bool(self.each)

    @property
    def ids(self) -> tuple[str, ...]:
        """Every action it can bind, the toggle first."""
        return tuple(
            a for a in (self.toggle, *self.also, self.on, self.off, self.hold, *self.each) if a
        )


@dataclass(frozen=True)
class Situation:
    id: str
    name: str
    about: str
    maps: tuple[str, ...]
    essentials: tuple[str, ...] = ()
    choices: tuple[Choice, ...] = ()
    movement: tuple[str, ...] = ()  # essentials a stick does with axes (B4)
    sticks: bool = False  # a seat part: ticked to start for a stick setup (any part can be)
    axes: tuple = ()  # AxisIntent: what a stick setup asks the player to move (B4)

    @property
    def button_essentials(self) -> tuple[str, ...]:
        """What a stick setup binds to buttons and hats here."""
        return tuple(a for a in self.essentials if a not in self.movement)


@dataclass(frozen=True)
class Group:
    """A set of actions to bind all at once on one layer (B2): emotes, say."""

    id: str
    name: str
    about: str
    maps: tuple[str, ...]


@dataclass
class Situations:
    situations: list[Situation]
    left_out: set[str] = field(default_factory=set)
    groups: list[Group] = field(default_factory=list)

    @classmethod
    def load(cls, folder: Path = HERE) -> Situations:
        s = json.loads((folder / "situations.json").read_text(encoding="utf-8"))
        e = json.loads((folder / "essentials.json").read_text(encoding="utf-8"))
        choices = [
            Choice(**{k: tuple(v) if isinstance(v, list) else v for k, v in c.items()})
            for c in e.get("choices", [])
        ]
        out = [
            Situation(
                d["id"],
                d["name"],
                d.get("about", ""),
                tuple(d["maps"]),
                tuple(e["essentials"].get(d["id"], [])),
                tuple(c for c in choices if c.situation == d["id"]),
                tuple(e.get("movement", {}).get(d["id"], [])),
                d["id"] in e.get("sticks", []),
                tuple(
                    AxisIntent(**{k: tuple(v) if isinstance(v, list) else v for k, v in x.items()})
                    for x in e.get("axes", {}).get(d["id"], [])
                ),
            )
            for d in s["situations"]
        ]
        groups = [
            Group(g["id"], g["name"], g.get("about", ""), tuple(g["maps"]))
            for g in s.get("groups", [])
        ]
        return cls(out, set(s.get("left_out", [])), groups)

    def get(self, sid: str) -> Situation | None:
        return next((s for s in self.situations if s.id == sid), None)

    def group(self, gid: str) -> Group | None:
        return next((g for g in self.groups if g.id == gid), None)

    def of_map(self, action_map: str) -> Situation | None:
        return next((s for s in self.situations if action_map in s.maps), None)

    def problems(self, known: dict[str, set[str]] | None = None) -> list[str]:
        """What's wrong with the data. With `known` (action map -> its action names, from
        the game's defaultProfile.xml) also what the game doesn't have, or has that no
        situation covers."""
        out = []
        seen: dict[str, str] = {}
        ids = set()
        for s in self.situations:
            if s.id in ids:
                out.append(f"{s.id}: listed twice")
            ids.add(s.id)
            for m in s.maps:
                if m in seen:
                    out.append(f"{m}: in both {seen[m]} and {s.id}")
                seen[m] = s.id
                if m in self.left_out:
                    out.append(f"{m}: in {s.id} and left_out")
        # An essential may come from another situation's map (scan mode is in
        # seat_general, which Ship Flight owns), but it has to be in one.
        for s in self.situations:
            for aid in list(s.essentials) + [a for c in s.choices for a in c.ids]:
                if aid.split("/")[0] not in seen:
                    out.append(f"{s.id}: {aid} is in no situation's maps")
            for x in s.axes:
                if x.relative and x.relative.split("/")[0] != x.action.split("/")[0]:
                    out.append(f"{s.id}: axis {x.action} and its relative are in two maps")
                for bid in x.buttons:
                    if bid.split("/")[0] not in seen:
                        out.append(f"{s.id}: axis button {bid} is in no situation's maps")
                if x.action.split("/")[0] not in seen:
                    out.append(f"{s.id}: axis {x.action} is in no situation's maps")
                if not s.sticks:
                    out.append(f"{s.id}: has axes but isn't a stick situation")
            for aid in s.movement:
                if aid not in s.essentials:
                    out.append(f"{s.id}: movement {aid} isn't one of its essentials")
        for g in self.groups:
            for m in g.maps:
                if m not in seen:
                    out.append(f"group {g.id}: {m} is in no situation's maps")
        if known is not None:
            for m in sorted(set(known) - set(seen) - self.left_out):
                out.append(f"{m}: in the game, but in no situation and not left_out")
            for m in sorted((set(seen) | self.left_out) - set(known)):
                out.append(f"{m}: not in the game any more")
            for s in self.situations:
                ids_used = list(s.essentials) + [a for c in s.choices for a in c.ids]
                for aid in ids_used:
                    m, _, name = aid.partition("/")
                    if m in known and name not in known[m]:
                        out.append(f"{s.id}: {aid} isn't in the game")
        return out
