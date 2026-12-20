"""Who's using what: every keyboard combo in use, and the actions that use it.

Built from the action index, so it includes the game's default binds the player hasn't
changed (they're still active) as well as the player's own.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from dudecmd.binds.combo import Combo, is_modifier
from dudecmd.binds.contexts import Contexts
from dudecmd.importer.model import Action


@dataclass(frozen=True)
class Use:
    action_id: str
    action_map: str
    label: str
    source: str  # default | user


@dataclass
class Occupancy:
    uses: dict[Combo, list[Use]] = field(default_factory=dict)

    @classmethod
    def build(cls, actions: Iterable[Action]) -> Occupancy:
        occ = cls()
        for a in actions:
            for b in a.binds:
                combo = Combo.from_bind(b)
                if combo is None:
                    continue
                occ.uses.setdefault(combo, []).append(Use(a.id, a.action_map, a.label, b.source))
        return occ

    def add(self, combo: Combo, action: Action, source: str = "user") -> None:
        """Count a combo as taken (a suggestion the player just picked)."""
        self.uses.setdefault(combo, []).append(
            Use(action.id, action.action_map, action.label, source)
        )

    def remove(self, combo: Combo, action: Action) -> None:
        """Undo add(): the combo is free again for this action."""
        left = [u for u in self.uses.get(combo, []) if u.action_id != action.id]
        if left:
            self.uses[combo] = left
        else:
            self.uses.pop(combo, None)

    def users(self, combo: Combo) -> list[Use]:
        return list(self.uses.get(combo, []))

    def clashes(
        self,
        combo: Combo,
        action_map: str,
        contexts: Contexts | None = None,
        ignore: str | None = None,
    ) -> list[Use]:
        """The uses of `combo` that would clash with an action in `action_map`.
        contexts=None is strict: every use clashes. `ignore`: an action id that doesn't
        count (the action being rebound)."""
        out = []
        for u in self.uses.get(combo, []):
            if u.action_id == ignore:
                continue
            if contexts is None or contexts.can_clash(action_map, u.action_map):
                out.append(u)
        return out

    def is_free(
        self,
        combo: Combo,
        action_map: str,
        contexts: Contexts | None = None,
        ignore: str | None = None,
    ) -> bool:
        return not self.clashes(combo, action_map, contexts, ignore)

    def layers(self) -> Counter[frozenset[str]]:
        """How many binds use each modifier set (bare keys are the empty set)."""
        c: Counter[frozenset[str]] = Counter()
        for combo, uses in self.uses.items():
            if not is_modifier(combo.key):
                c[combo.layer] += len(uses)
        return c

    def lone_modifiers(self) -> dict[str, list[Use]]:
        """Modifier keys bound on their own ("lshift" for Boost). Pressing one as part of
        a combo also presses that action, so layers using it are ranked lower."""
        out: dict[str, list[Use]] = {}
        for combo, uses in self.uses.items():
            if is_modifier(combo.key) and not combo.modifiers:
                out.setdefault(combo.key, []).extend(uses)
        return out

    def keys_in_any_form(self) -> set[str]:
        """Every key used by any bind, with or without modifiers."""
        return {c.key for c in self.uses}
