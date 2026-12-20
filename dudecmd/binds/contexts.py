"""Which action maps can be active at the same time (binds/contexts.json).

Strict, the default: a combo used anywhere counts as taken. With "Reuse keys from other
situations" on, a combo used only in maps that are never active together with this one
(on foot versus a pilot seat) counts as free.
"""

from __future__ import annotations

import fnmatch
import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path

CONTEXTS_FILE = Path(__file__).with_name("contexts.json")


@dataclass(frozen=True)
class Contexts:
    groups: dict[str, tuple[str, ...]]
    global_maps: tuple[str, ...]
    alone: tuple[str, ...]

    @classmethod
    def load(cls, path: Path = CONTEXTS_FILE) -> Contexts:
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            groups={k: tuple(v) for k, v in data.get("groups", {}).items()},
            global_maps=tuple(data.get("global", [])),
            alone=tuple(data.get("alone", [])),
        )

    @staticmethod
    def _matches(name: str, patterns: tuple[str, ...]) -> bool:
        return any(fnmatch.fnmatchcase(name, p) for p in patterns)

    def groups_of(self, action_map: str) -> set[str]:
        return {g for g, pats in self.groups.items() if self._matches(action_map, pats)}

    def known(self, action_map: str) -> bool:
        return bool(
            self.groups_of(action_map)
            or self._matches(action_map, self.global_maps)
            or self._matches(action_map, self.alone)
        )

    def can_clash(self, a: str, b: str) -> bool:
        """Can actions in maps a and b be pressed in the same moment of play?"""
        if a == b:
            return True
        if self._matches(a, self.alone) or self._matches(b, self.alone):
            return False
        if not self.known(a) or not self.known(b):
            return True  # unknown: assume the worst
        if self._matches(a, self.global_maps) or self._matches(b, self.global_maps):
            return True
        return bool(self.groups_of(a) & self.groups_of(b))


@cache
def default_contexts() -> Contexts:
    return Contexts.load()
