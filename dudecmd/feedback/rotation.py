"""Takes turns through a voice's lines, like a shuffled deck of cards.

Every line of a moment is heard once before any comes round again, and the ones heard last
don't come straight back after a shuffle. Kept in line_rotation.json, so starting NOVA again
carries on where it was.
"""

from __future__ import annotations

import logging
import random
from collections.abc import Callable
from pathlib import Path

from dudecmd.store.files import read_json, write_json

log = logging.getLogger(__name__)
FILE_NAME = "line_rotation.json"


class Rotation:
    def __init__(self, path: Path | None = None, rng: random.Random | None = None) -> None:
        """path: where it's kept between runs. None: only until NOVA closes."""
        self.path = path
        self.rng = rng or random.Random()
        self._decks: dict[str, dict] | None = None  # "voice/moment" -> {"next", "heard"}

    def pick(
        self, key: str, names: list[str], fits: Callable[[str], bool] = lambda name: True
    ) -> str | None:
        """The next of these lines. fits: lines that wouldn't be true right now keep their
        place in the deck for later."""
        if not names:
            return None
        decks = self._load()
        deck = decks.get(key) or {}
        coming = [n for n in deck.get("next", []) if n in names]
        heard = [n for n in deck.get("heard", []) if n in names]
        for new in sorted(set(names) - set(coming) - set(heard)):  # recorded since last time
            coming.insert(self.rng.randint(0, len(coming)), new)
        if not any(fits(n) for n in coming):  # all that fit were heard: shuffle those again
            again = [n for n in heard if fits(n)] if coming else heard
            coming += self._shuffle(again)
            heard = [n for n in heard if n not in again]
        chosen = next((n for n in coming if fits(n)), coming[0])
        coming = [n for n in coming if n != chosen]
        heard = [n for n in heard if n != chosen] + [chosen]
        decks[key] = {"next": coming, "heard": heard}
        self._save()
        return chosen

    def _shuffle(self, heard: list[str]) -> list[str]:
        """A new order that opens with lines that weren't heard lately."""
        third = max(1, len(heard) // 3)
        older = heard[:-third]
        self.rng.shuffle(older)
        rest = older[third:] + heard[-third:]
        self.rng.shuffle(rest)
        return older[:third] + rest

    def _load(self) -> dict[str, dict]:
        if self._decks is None:
            saved = (read_json(self.path) or {}) if self.path else {}
            self._decks = {
                k: v
                for k, v in saved.items()
                if isinstance(v, dict)
                and all(isinstance(v.get(part), list) for part in ("next", "heard"))
            }
        return self._decks

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            write_json(self.path, self._decks)
        except OSError as exc:  # a full or locked disk never costs a callout
            log.warning("Couldn't save the line rotation: %s", exc)
