"""Changes waiting for Star Citizen to close (spec 3.2 rule 2).

Star Citizen keeps the binds in memory and writes actionmaps.xml back when they change or
the game closes, so anything written while it runs would be lost. Changes wait here, in
config["pending_binds"], and apply once the game has closed and the file has been quiet
for QUIET_S seconds. These are pure helpers; the UI polls them.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from dudecmd.binds.writer import Change, change_from_json, slot

QUIET_S = 3.0


@dataclass
class PendingQueue:
    changes: list[Change] = field(default_factory=list)
    summary: str = ""

    @classmethod
    def from_config(cls, config: dict) -> PendingQueue:
        p = config.get("pending_binds") or {}
        return cls([change_from_json(c) for c in p.get("changes", [])], p.get("summary", ""))

    def to_config(self, config: dict) -> None:
        if self.changes:
            config["pending_binds"] = {
                "changes": [c.to_json() for c in self.changes],
                "summary": self.summary,
            }
        else:
            config.pop("pending_binds", None)

    def add(self, changes: list[Change], summary: str) -> None:
        """Later changes to the same slot replace earlier ones."""
        slots = {slot(c) for c in changes}
        self.changes = [c for c in self.changes if slot(c) not in slots] + list(changes)
        self.summary = summary if not self.summary else f"{self.summary}; {summary}"

    def clear(self) -> None:
        self.changes.clear()
        self.summary = ""


def ready_to_apply(game_running: bool, file_mtime: float | None, now: float) -> bool:
    """True once the game is closed and the file hasn't changed for QUIET_S seconds."""
    if game_running:
        return False
    return file_mtime is None or now - file_mtime >= QUIET_S
