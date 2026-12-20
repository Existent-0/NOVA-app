"""Keybind Backups: a copy of actionmaps.xml before every change (spec 3.2 rule 3).

<app data>/bind-backups/<channel>/actionmaps-<UTC time>.xml, with a small index beside them
(index.json) holding each one's time and a short summary for the Keybind Backups page. Two
are kept: the very first one ever taken ("Original"), which is never removed,
and the file from before the latest change.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

KEEP = 1  # besides the Original
INDEX = "index.json"


@dataclass
class Backup:
    file: str
    time: str  # ISO 8601, UTC
    summary: str
    original: bool = False


class Backups:
    def __init__(self, folder: Path, now=None) -> None:
        self.folder = folder
        self._now = now or (lambda: datetime.now(UTC))

    def _index(self) -> list[Backup]:
        p = self.folder / INDEX
        try:
            return [Backup(**b) for b in json.loads(p.read_text(encoding="utf-8"))]
        except (OSError, ValueError, TypeError):
            return []

    def _save(self, items: list[Backup]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / INDEX).write_text(
            json.dumps([asdict(b) for b in items], indent=1), encoding="utf-8"
        )

    def list(self) -> list[Backup]:
        """Newest first."""
        return sorted(self._index(), key=lambda b: b.time, reverse=True)

    def path(self, b: Backup) -> Path:
        return self.folder / b.file

    def take(self, source: Path, summary: str) -> Path:
        self.folder.mkdir(parents=True, exist_ok=True)
        now = self._now()
        stamp = now.strftime("%Y%m%dT%H%M%S%fZ")
        items = self._index()
        first = not items
        name = f"actionmaps-{stamp}.xml"
        dest = self.folder / name
        shutil.copy2(source, dest)
        items.append(Backup(name, now.isoformat(), summary, original=first))
        self._save(self._prune(items))
        return dest

    def _prune(self, items: list[Backup]) -> list[Backup]:
        keep_orig = [b for b in items if b.original]
        rest = sorted((b for b in items if not b.original), key=lambda b: b.time)
        drop, rest = rest[:-KEEP], rest[-KEEP:]
        for b in drop:
            (self.folder / b.file).unlink(missing_ok=True)
        return keep_orig + rest

    def latest(self) -> Backup | None:
        items = self.list()
        return items[0] if items else None
