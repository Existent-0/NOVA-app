"""Local search over the catalog: names, commodity codes, slugs and aliases (spec 7B.4).

The same words always give the same answer, with no network wait. When two names score
about the same, both are offered instead of a guess.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from rapidfuzz import fuzz, process

from dudecmd.market.catalog import Entry
from dudecmd.matching.normalize import normalize

ALIASES = Path(__file__).with_name("aliases.json")
MIN_SCORE = 70.0  # below this, not shown
SURE_SCORE = 85.0  # a voice lookup opens the top result at or above this...
CLOSE = 3.0  # ...unless the next one is this close (then both are offered)


@dataclass(frozen=True)
class Hit:
    entry: Entry
    score: float


@lru_cache(maxsize=1)
def aliases() -> dict[str, str]:
    """Spoken or short names -> the name UEX uses."""
    try:
        data = json.loads(ALIASES.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return {normalize(k): v for k, v in data.get("aliases", {}).items()}


def _norm(text: str) -> str:
    return normalize(text, fillers=())


class Index:
    def __init__(self, entries: list[Entry]) -> None:
        self.entries = entries
        owners: dict[str, list[int]] = {}  # each spelling once -> the entries it names
        for i, e in enumerate(entries):
            for spelling in {_norm(e.name), _norm(e.slug), _norm(e.code)}:
                if spelling:
                    owners.setdefault(spelling, []).append(i)
        self.keys = list(owners)
        self.owners = [owners[k] for k in self.keys]
        self.words = [k.split() for k in self.keys]

    def search(self, text: str, limit: int = 8) -> list[Hit]:
        q = _norm(text)
        if not q:
            return []
        q = _norm(aliases().get(q, q))
        typed = q.split()
        best: dict[int, float] = {}

        def take(at: int, score: float) -> None:
            for i in self.owners[at]:
                if score > best.get(i, 0.0):
                    best[i] = score

        for at, k in enumerate(self.keys):
            if k == q:
                take(at, 100.0)
            elif k.startswith(q + " ") or (len(q) >= 3 and k.startswith(q)):
                take(at, 96.0 - min(len(k) - len(q), 30) / 10)  # shorter names first
            elif len(typed) > 1 and all(
                any(w.startswith(t) for w in self.words[at]) for t in typed
            ):  # every typed word starts one of the name's: "orc mkx arctic"
                take(at, 94.0 - min(len(self.words[at]) - len(typed), 10) / 2)
        for _k, score, at in process.extract(
            q, self.keys, scorer=fuzz.WRatio, limit=limit * 4, score_cutoff=MIN_SCORE
        ):
            take(at, min(float(score), 90.0))
        ranked = sorted(best.items(), key=lambda p: (-p[1], self.entries[p[0]].name.lower()))
        return [Hit(self.entries[i], s) for i, s in ranked[:limit]]

    def resolve(self, text: str) -> tuple[Entry | None, list[Hit]]:
        """For a spoken lookup: the one entry it means, or None and the choices."""
        hits = self.search(text)
        if not hits or hits[0].score < SURE_SCORE:
            return None, hits
        if len(hits) > 1 and hits[0].score - hits[1].score < CLOSE:
            if hits[1].entry.name.lower() != hits[0].entry.name.lower():
                return None, hits
        return hits[0].entry, hits
