"""The UEX API client (https://api.uexcorp.uk/2.0). Public endpoints, no token needed
(checked December 2026). Read-only: NOVA never sends anything to UEX but the
request itself.

Good citizen rules (spec 7B.7): a User-Agent and X-Client-Version naming NOVA,
no bulk dumps, every call counted, and backing off (exponential, capped) after an error or
`requests_limit_reached`, never retrying in a loop. Calls go one at a time and at least
MIN_GAP_S apart, which keeps far under UEX's lowest stated limit (60 a minute).
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

log = logging.getLogger(__name__)

BASE = "https://api.uexcorp.uk/2.0/"
SITE = "https://uexcorp.space"
TIMEOUT_S = 15
MAX_BODY = 32 * 1024 * 1024  # far past any real answer; a runaway one stops here
MIN_GAP_S = 1.2  # between calls: at most 50 a minute
BACKOFF_S = (5, 15, 60, 300)  # after the 1st, 2nd, 3rd, later errors in a row
# How long each kind of data stays current when UEX's answer doesn't say (its own
# Cache-Control headers, December 2026).
DEFAULT_MAX_AGE = {
    "categories": 86400,
    "commodities": 86400,
    "items": 86400,
    "terminals": 43200,
    "star_systems": 86400,
    "commodities_prices": 1800,
    "items_prices": 86400,
    "marketplace_prices_averages": 3600,
    "marketplace_listings": 0,
    # The route planner's places and distances.
    "space_stations": 86400,
    "cities": 86400,
    "outposts": 86400,
    "poi": 86400,
    "orbits": 86400,
    "moons": 86400,
    "orbits_distances": 86400,
    "terminals_distances": 86400,
    "jump_points": 86400,
}

OFFLINE = "UEX can't be reached right now."
BUSY = "UEX asked NOVA to slow down. Try again in a minute."
NOTHING = "UEX has nothing for this."


class UexError(Exception):
    """A call that didn't give data. `message` is for the player."""


@dataclass
class Reply:
    data: list
    max_age: int  # seconds it stays current


def user_agent() -> str:
    from dudecmd import __version__

    return f"NOVA/{__version__} (+https://github.com/Existent-0/NOVA-app)"


def _max_age(resource: str, header: str | None) -> int:
    if header:
        if "no-store" in header or "no-cache" in header:
            return 0
        m = re.search(r"max-age=(\d+)", header)
        if m:
            return int(m.group(1))
    return DEFAULT_MAX_AGE.get(resource, 3600)


def _fetch(url: str, headers: dict) -> tuple[int, dict, bytes]:
    """The real network call. Tests replace it."""
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:  # noqa: S310 - fixed https host
            return r.status, dict(r.headers), r.read(MAX_BODY)
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read() or b""


class UexClient:
    def __init__(
        self,
        fetch: Callable[[str, dict], tuple[int, dict, bytes]] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.fetch = fetch or _fetch
        self.clock = clock
        self.sleep = sleep
        self.calls: deque[float] = deque()  # wall times of calls in the last day
        self.errors = 0  # in a row
        self.quiet_until = 0.0  # backing off until then
        self.busy = False  # the back-off is UEX's own request (429), not the network
        self._last = -MIN_GAP_S
        self._lock = threading.Lock()

    # -- counting (Settings shows these) --
    def calls_since(self, seconds: float) -> int:
        now = time.time()
        return sum(1 for t in self.calls if now - t < seconds)

    def get(self, resource: str, **params) -> Reply:
        """One call. Raises UexError with a sentence for the player when there's no data."""
        with self._lock:
            now = self.clock()
            if now < self.quiet_until:
                raise UexError(BUSY if self.busy else OFFLINE)
            wait = self._last + MIN_GAP_S - now
            if wait > 0:
                self.sleep(wait)
            self._last = self.clock()
            query = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
            url = BASE + resource + ("?" + query if query else "")
            headers = {
                "User-Agent": user_agent(),
                "X-Client-Version": user_agent().split(" ")[0].split("/")[1],
                "Accept": "application/json",
            }
            self.calls.append(time.time())
            while self.calls and time.time() - self.calls[0] > 86400:
                self.calls.popleft()
            try:
                status, head, body = self.fetch(url, headers)
            except (OSError, ValueError) as exc:
                log.info("UEX %s: %s", resource, exc)
                self._failed()
                raise UexError(OFFLINE) from exc
            try:
                doc = json.loads(body.decode("utf-8")) if body else {}
            except ValueError:
                doc = {}
            text = str(doc.get("status") or "")
            if status == 429 or "requests_limit" in text:
                self._failed(at_least=60)
                self.busy = True
                raise UexError(BUSY)
            if 400 <= status < 500:  # this one request: no reason to hold back the rest
                log.info("UEX %s: HTTP %s %s", resource, status, text[:80])
                raise UexError(NOTHING)
            if status != 200 or doc.get("status") != "ok":
                log.info("UEX %s: HTTP %s %s", resource, status, text[:80])
                self._failed()
                raise UexError(OFFLINE)
            self.errors, self.busy = 0, False
            headers_lower = {k.lower(): v for k, v in head.items()}
            data = doc.get("data")
            if isinstance(data, dict):
                data = [data]
            return Reply(data or [], _max_age(resource, headers_lower.get("cache-control")))

    def _failed(self, at_least: float = 0) -> None:
        self.busy = False
        self.errors += 1
        pause = BACKOFF_S[min(self.errors, len(BACKOFF_S)) - 1]
        self.quiet_until = self.clock() + max(pause, at_least)


def page_url(kind: str, slug: str) -> str:
    """The item's or commodity's page on UEX, for Open on UEX."""
    if kind == "commodity":
        return f"{SITE}/commodities/info/name/{urllib.parse.quote(slug)}/"
    if kind == "vehicle":
        return f"{SITE}/vehicles/"  # its own page didn't answer when checked (Dec 2026)
    return f"{SITE}/items/info/name/{urllib.parse.quote(slug)}/"
