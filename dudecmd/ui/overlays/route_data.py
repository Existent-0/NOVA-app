"""What the Route view needs from UEX: places and distances, fetched off the UI thread.

Shares UEX Lookup's client and cache when there is one, so the two count calls together
and never overlap. Nothing is fetched while UEX Lookup is off in Settings, and only the
board's own places' distances are asked for. Answers are kept for a week, or until the
game is patched.
"""

from __future__ import annotations

import logging
import threading
import time

from PySide6.QtCore import QObject, Signal

from dudecmd.routes import distance, places
from dudecmd.routes.distance import Network
from dudecmd.routes.places import PlaceIndex

log = logging.getLogger(__name__)
RETRY_S = 120  # after UEX couldn't answer, ask again no sooner than this
CALLS_PER_RUN = 60  # a board's worth: 7 lists, gateways, 3 systems, and terminal pairs


def uex_on(config: dict) -> bool:
    return (config.get("prices") or {}).get("enabled", True) is not False


class RouteData(QObject):
    ready = Signal()  # new places or distances: plan again
    _done = Signal(object)

    def __init__(self, service, price_data=None, cache=None) -> None:
        super().__init__()
        self.service = service
        self.price_data = price_data
        self._cache = cache
        self.index: PlaceIndex | None = None
        self.net = Network()
        self.busy = False
        self.missing = 0  # answers still to get for the current places
        self._key: tuple = ()
        self._tried = 0.0
        self._done.connect(self._finish)

    @property
    def cache(self):
        if self._cache is None:
            if self.price_data is not None:
                self._cache = self.price_data.cache
            else:
                from dudecmd.market.api import UexClient
                from dudecmd.market.cache import Cache

                self._cache = Cache(UexClient())
        return self._cache

    @property
    def on(self) -> bool:
        return uex_on(self.service.config)

    def load_saved(self, game_names=()) -> None:
        """The index from what's stored, without asking UEX."""
        if self.index is None:
            try:
                self.index = places.load_index(self.cache, game_names)
            except Exception:  # noqa: BLE001 - a damaged cache: plan by system
                log.exception("Route places")
                self.index = PlaceIndex()

    def want(self, board_places: list[str], game) -> None:
        """Get what these places need, in the background. Emits `ready` when it has."""
        names = sorted(game.places) if game is not None else []
        self.load_saved(names)
        key = tuple(sorted(set(board_places)))
        stale = key != self._key or (self.missing and time.monotonic() - self._tried > RETRY_S)
        if self.busy or not stale:
            return
        self._key = key
        self._tried = time.monotonic()
        spots_now = self._spots(key, game)
        self.net, self.missing = distance.load_network(self.cache, spots_now, self.index)
        if not self.on:
            return
        if not self.missing and not places.missing_lists(self.cache):
            return
        self.busy = True

        def work():
            index = places.load_index(self.cache, names, calls=len(places.RESOURCES))
            spots = [
                index.match(p, (game.places.get(p) or "") if game is not None else "") for p in key
            ]
            net, missing = distance.load_network(self.cache, spots, index, calls=CALLS_PER_RUN)
            return index, net, missing

        def go():
            try:
                result = work()
            except Exception:  # noqa: BLE001 - never raised in a thread
                log.exception("Route distances")
                result = None
            self._done.emit(result)

        threading.Thread(target=go, daemon=True, name="route-distances").start()

    def _spots(self, key, game):
        return [
            self.index.match(p, (game.places.get(p) or "") if game is not None else "") for p in key
        ]

    def _finish(self, result) -> None:
        self.busy = False
        if result is not None:
            self.index, self.net, self.missing = result
        self.ready.emit()
