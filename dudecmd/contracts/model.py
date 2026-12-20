"""Contracts on the board (spec 7.4, D2), saved in <app data>/contracts.json.

Several sources fill a contract in: the game log, a read when it's accepted, the Read
Contract hotkey, and the player by hand. Each field says how sure it is and where it came
from. A value the player set by hand is never overwritten; otherwise a read replaces a
field only when it's at least as sure.
"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from dudecmd.store.files import data_root

SOURCES = ("log", "title", "fix", "accept", "hotkey", "hand")
SURENESS = {"unknown": 0, "guess": 1, "sure": 2}
HISTORY = 20  # ended contracts kept, newest first
FIELDS = ("cargo", "pickup", "dropoff", "scu")


@dataclass
class Leg:
    id: str
    cargo: str = ""
    scu: int | None = None
    scu_done: int | None = None
    pickup: str = ""
    dropoff: str = ""
    sure: dict[str, str] = field(default_factory=dict)  # field -> sure | guess | unknown
    source: dict[str, str] = field(default_factory=dict)  # field -> log | accept | ...
    done: bool = False
    order: int = 0

    def sureness(self, name: str) -> str:
        if not getattr(self, name):
            return "unknown"
        return self.sure.get(name, "sure")

    def put(self, name: str, value, sure: str = "sure", source: str = "log") -> bool:
        """Set a field if the rules allow it. Returns True if it changed."""
        if value in (None, ""):
            return False
        if self.source.get(name) == "hand" and source != "hand":
            return False
        if getattr(self, name) and SURENESS[sure] < SURENESS[self.sureness(name)]:
            return False
        changed = getattr(self, name) != value or self.sure.get(name) != sure
        setattr(self, name, value)
        self.sure[name] = sure
        self.source[name] = source
        return changed


@dataclass
class Contract:
    id: str  # the game's mission id, or a local one for a hand-made contract
    title: str = ""
    giver: str = ""
    accepted_at: str = ""  # ISO time
    ended_at: str = ""
    status: str = "active"  # active | complete | failed | abandoned | gone (not held)
    shared: bool = False
    hidden: bool = False  # off the board, still tracked
    tags: list[str] = field(default_factory=list)
    legs: list[Leg] = field(default_factory=list)
    # What the game said to do, for contracts that aren't hauling (bounties, salvage...).
    objectives: list[str] = field(default_factory=list)
    template: str = ""  # the game's own name for the contract, like HaulCargo_AToB_..._Stims

    def leg(self, **match) -> Leg | None:
        return next(
            (lg for lg in self.legs if all(getattr(lg, k) == v for k, v in match.items())),
            None,
        )

    def add_leg(self) -> Leg:
        leg = Leg(f"{self.id}:{len(self.legs) + 1}", order=len(self.legs))
        self.legs.append(leg)
        return leg

    @property
    def kind(self) -> str:
        """AToB, MultiToSingle, SingleToMulti, or other: from the legs' places."""
        froms = {lg.pickup for lg in self.legs if lg.pickup}
        tos = {lg.dropoff for lg in self.legs if lg.dropoff}
        if len(froms) > 1 and len(tos) <= 1:
            return "MultiToSingle"
        if len(froms) <= 1 and len(tos) > 1:
            return "SingleToMulti"
        if len(froms) <= 1 and len(tos) <= 1:
            return "AToB"
        return "other"

    @classmethod
    def from_json(cls, d: dict) -> Contract:
        legs = [Leg(**lg) for lg in d.get("legs") or []]
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__ and k != "legs"}
        return cls(**known, legs=legs)


def local_id() -> str:
    return f"hand-{uuid.uuid4().hex[:12]}"


class ContractStore:
    """Active contracts and a short history of ended ones."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or data_root() / "contracts.json"
        self.active: dict[str, Contract] = {}
        self.history: list[Contract] = []
        self.stop_order: list[str] = []  # places in the player's own order (dragged)
        # Places the player dragged into place themselves: the route planner keeps them
        # where they are. Use This Order clears them (the whole order is then the plan's).
        self.pinned: list[str] = []
        self.game_seen = ""  # ISO: the last time the log showed the game running
        self.load()

    def load(self) -> None:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for c in d.get("active") or []:
            try:
                contract = Contract.from_json(c)
            except TypeError:
                continue
            self.active[contract.id] = contract
        self.stop_order = [str(p) for p in d.get("stop_order") or []]
        self.pinned = [str(p) for p in d.get("pinned") or []]
        self.game_seen = str(d.get("game_seen") or "")
        for c in d.get("history") or []:
            try:
                self.history.append(Contract.from_json(c))
            except TypeError:
                continue

    def save(self) -> None:
        """Atomic: a crash mid-save leaves the last good copy."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        data = {
            "active": [asdict(c) for c in self.active.values()],
            "history": [asdict(c) for c in self.history[:HISTORY]],
            "stop_order": self.stop_order,
            "pinned": self.pinned,
            "game_seen": self.game_seen,
        }
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    def get(self, contract_id: str) -> Contract | None:
        return self.active.get(contract_id) or next(
            (c for c in self.history if c.id == contract_id), None
        )

    def end(self, contract: Contract, status: str, when: str = "") -> None:
        """Off the board and into the history."""
        contract.status = status
        contract.ended_at = contract.ended_at or when
        self.active.pop(contract.id, None)
        self.history = [c for c in self.history if c.id != contract.id]
        self.history.insert(0, contract)
        del self.history[HISTORY:]

    def remove(self, contract_id: str) -> None:
        """Off the board for good: kept in the history, so reading the log again on the
        next start doesn't bring it back."""
        c = self.active.get(contract_id)
        if c is not None:
            self.end(c, "removed")

    def clear(self, status: str = "cleared", when: str = "") -> int:
        """Every contract off the board. How many."""
        gone = list(self.active.values())
        for c in gone:
            self.end(c, status, when)
        self.stop_order = []
        self.pinned = []
        return len(gone)

    def revive(self, contract: Contract) -> None:
        """A contract taken off as no longer held that the game names again."""
        self.history = [c for c in self.history if c.id != contract.id]
        contract.status, contract.ended_at = "active", ""
        self.active[contract.id] = contract

    def board(self) -> list[Contract]:
        """What's on the board, in the order accepted."""
        return sorted(
            (c for c in self.active.values() if not c.hidden), key=lambda c: c.accepted_at
        )
