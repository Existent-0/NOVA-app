"""What UEX sent, kept in <app data>/market.sqlite (spec 7B.4).

A lookup inside the time UEX says its data stays current costs no call. The catalog
(categories, commodities, items, terminals) is kept for CATALOG_DAYS, or until the game
version changes. When UEX can't be reached, the last answer is used, with its age.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from dudecmd.market.api import UexClient, UexError

CATALOG = {"categories", "commodities", "items", "vehicles", "terminals", "star_systems"}
# The route planner's places and distances: they change with a patch, not by the hour.
CATALOG |= {
    "space_stations",
    "cities",
    "outposts",
    "poi",
    "orbits",
    "moons",
    "orbits_distances",
    "terminals_distances",
    "jump_points",
}
CATALOG_DAYS = 7


@dataclass
class Answer:
    data: list
    fetched_at: float  # wall time
    error: str = ""  # set when this is an old answer because UEX couldn't be reached

    def age_s(self, now: float | None = None) -> float:
        return max(0.0, (now or time.time()) - self.fetched_at)


def db_path() -> Path:
    from dudecmd.store.files import data_root

    return data_root() / "market.sqlite"


class Cache:
    def __init__(self, client: UexClient, path: Path | None = None) -> None:
        self.client = client
        self.path = path or db_path()
        self.version = ""  # the game version; a new one makes the catalog stale
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS answers (key TEXT PRIMARY KEY, fetched REAL,"
                " max_age INTEGER, version TEXT, body TEXT)"
            )

    @contextlib.contextmanager
    def _db(self):
        """A connection for one transaction: committed (or rolled back), then closed."""
        db = sqlite3.connect(self.path, timeout=5)
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def key(resource: str, params: dict) -> str:
        return resource + "?" + "&".join(f"{k}={params[k]}" for k in sorted(params))

    def _row(self, key: str):
        with self._lock, self._db() as db:
            return db.execute(
                "SELECT fetched, max_age, version, body FROM answers WHERE key = ?", (key,)
            ).fetchone()

    def cached(self, resource: str, **params) -> Answer | None:
        """The stored answer, however old, without a call."""
        row = self._row(self.key(resource, params))
        return Answer(json.loads(row[3]), row[0]) if row else None

    def fresh(self, resource: str, **params) -> bool:
        row = self._row(self.key(resource, params))
        return row is not None and self._is_fresh(resource, row)

    def _is_fresh(self, resource: str, row) -> bool:
        fetched, max_age, version = row[0], row[1], row[2]
        if resource in CATALOG:
            if self.version and version and version != self.version:
                return False
            max_age = max(max_age, CATALOG_DAYS * 86400)
        return time.time() - fetched < max_age

    def get(self, resource: str, **params) -> Answer:
        """Fresh from the cache, or one call. Offline, the last answer with `error` set.
        Raises UexError only when there's nothing stored at all."""
        key = self.key(resource, params)
        row = self._row(key)
        if row is not None and self._is_fresh(resource, row):
            return Answer(json.loads(row[3]), row[0])
        try:
            reply = self.client.get(resource, **params)
        except UexError as exc:
            if row is None:
                raise
            return Answer(json.loads(row[3]), row[0], error=str(exc))
        now = time.time()
        with self._lock, self._db() as db:
            db.execute(
                "INSERT OR REPLACE INTO answers VALUES (?, ?, ?, ?, ?)",
                (key, now, reply.max_age, self.version, json.dumps(reply.data)),
            )
        return Answer(reply.data, now)
