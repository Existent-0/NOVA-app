"""The game log, live, into the contract store (spec 3.4, D1).

The caller polls every 250 ms (Tailer.POLL_MS). Each poll reads only what's new, never
holds the file open, and never writes to the log folder. When the game starts a new log
(a new session), the reader starts over; contracts stay, and the game announces the ones
still held again at login.

A pattern that should have matched by now but hasn't is recorded as a quiet warning
(`warnings`) for Diagnostics, never an error.

Contracts dropped while the game wasn't being read: at login the game announces every
contract still held, all at once (in 79 of 79 sessions of real logs, within 4 ms of the
session's first "Contract Accepted"). A contract from an earlier session that isn't in that
burst almost never turns up again (322 of 328). So once the burst is SETTLE_S old, a
contract from the log that this session hasn't mentioned goes to the history as "gone".
Contracts the player added by hand are never touched.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from dudecmd.contracts.board import from_log
from dudecmd.contracts.gamedata import GameData
from dudecmd.contracts.model import ContractStore
from dudecmd.gamelog import ContractTracker, Parser, Tailer
from dudecmd.gamelog.helmet import Helmet
from dudecmd.gamelog.parser import line_time
from dudecmd.gamelog.places import system_of

log = logging.getLogger(__name__)
LOG_NAME = "Game.log"
SETTLE_S = 60  # after the login burst, held contracts not in it are gone
# Holding nothing, the game announces nothing at login. Across 59 logins the burst came
# within 58 s of the first thing the log said in game, so this long with none: all gone.
NO_BURST_S = 120
# The game closed this long: the server has logged the player out and dropped what they
# held, so the board starts empty. Contracts the game still names come back.
AWAY_S = 3600
SEEN_SAVE_S = 60  # how often the last-seen time is saved while the game runs
OFFER_KEEP_S = 600  # a page read waits this long for its contract to be accepted


def game_data_for(channel: str | Path | None, cache_root: Path | None = None) -> GameData:
    """Patterns and names from the importer's cached global.ini for this channel."""
    from dudecmd.importer.channel import default_cache_root
    from dudecmd.importer.localization import parse_global_ini

    if not channel:
        return GameData.empty()
    ini = (cache_root or default_cache_root()) / Path(channel).name / "global.ini"
    try:
        return GameData.from_ini(parse_global_ini(ini.read_bytes()))
    except OSError:
        return GameData.empty()


HANGAR_GIVEN_S = 180.0  # time enough to fly in


class LogWatch:
    def __init__(
        self,
        channel: str | Path,
        store: ContractStore,
        game: GameData,
        on_change: Callable[[], None] = lambda: None,
        *,
        contracts: bool = True,
        on_place: Callable[[str], None] = lambda system: None,
        on_armistice: Callable[[bool], None] = lambda inside: None,
        on_read: Callable[[str], None] = lambda contract_id: None,
    ) -> None:
        self.contracts = contracts  # False: only the star system is wanted (UEX Lookup)
        self.on_place = on_place
        # In an armistice zone, as far as the log says. Not known (False) until the game
        # announces one: it doesn't always for the zone you spawn in.
        self.armistice = False
        self.on_armistice = on_armistice
        self.on_read = on_read  # a contract just got its cargo and SCU from a mobiGlas page
        self.helmet = Helmet()
        self.hangar_at: datetime | None = None  # the last hangar you were given, in log time
        self.system = ""  # the star system of the last place the log named
        self.store = store
        self.game = game
        self.on_change = on_change
        self.parser = Parser()
        self.tracker = ContractTracker()
        self.warnings: list[str] = []
        self._start_session()
        self.offers = []  # Offer: pages read on screen, waiting for an accept
        self.tailer = Tailer(
            Path(channel) / LOG_NAME, self._lines, on_new_session=self._new_session
        )

    def poll(self) -> int:
        n = self.tailer.poll()
        if n == 0:  # caught up with the log
            self._settle(caught_up=True)
        return n

    def _new_session(self) -> None:
        self.parser.reset()
        self.helmet.reset()
        self.hangar_at = None
        self.tracker = ContractTracker()
        self._start_session()
        self._set_armistice(False)

    def hangar_given(self, now: datetime | None = None) -> bool:
        """Landing services gave you a hangar in the last few minutes. By the log's own clock:
        opening NOVA reads back through the whole session."""
        if self.hangar_at is None:
            return False
        since = ((now or datetime.now(UTC)) - self.hangar_at).total_seconds()
        return -5 <= since < HANGAR_GIVEN_S

    def _set_armistice(self, inside: bool) -> None:
        if inside != self.armistice:
            self.armistice = inside
            self.on_armistice(inside)

    def _start_session(self) -> None:
        self.away_since: datetime | None = getattr(self, "away_since", None)
        self._away_check()
        self._seen_saved = time.monotonic()
        # Held from before: contracts the log gave us (not hand-made ones).
        self.held = {cid for cid in self.store.active if not cid.startswith("hand-")}
        self.mentioned: set[str] = set()
        self.login_at: datetime | None = None  # the burst, in log time
        self.login_seen = 0.0  # ... and when we read it
        self.latest: datetime | None = None
        self.in_game: datetime | None = None  # the first event this session, in log time
        self.in_game_seen = 0.0
        self.settled = False

    # -- what the screen reader read on a mobiGlas contract page --
    def screen_read(self, title: str, objectives: list[str]) -> None:
        """A contract page's title and objectives. A held contract gets them now; an
        offer is kept, for when the log says it was accepted."""
        from dudecmd.contracts.board import from_screen, screen_match
        from dudecmd.contracts.screen import Offer

        if not self.contracts or not title or not objectives:
            return
        now = time.monotonic()
        self.offers = [o for o in self.offers if now - o.at < OFFER_KEEP_S]
        offer = next((o for o in self.offers if o.title == title), None)
        if offer is None:
            offer = Offer(title, [], now)
            self.offers.append(offer)
        offer.add(objectives)
        offer.at = now
        c = screen_match(self.store, title, offer.objectives)
        if c is not None and from_screen(c, offer.objectives, self.game):
            self.on_read(c.id)
            self._save()
            self.on_change()

    def _accepted_offer(self, c) -> bool:
        """A contract just accepted whose page was read before the click."""
        from dudecmd.contracts.board import from_screen, same_title

        now = time.monotonic()
        offer = next(
            (
                o
                for o in reversed(self.offers)
                if now - o.at < OFFER_KEEP_S and same_title(o.title, c.title)
            ),
            None,
        )
        if offer is None:
            return False
        self.offers.remove(offer)  # one page, one contract
        return from_screen(c, offer.objectives, self.game)

    def _away_check(self) -> None:
        """Before reading a session: the game closed over an hour ago empties the board."""
        if not self.contracts or not self.store.game_seen:
            return
        try:
            seen = datetime.fromisoformat(self.store.game_seen)
        except ValueError:
            return
        if seen.tzinfo is None:
            seen = seen.replace(tzinfo=UTC)
        now = datetime.now(UTC)
        if (now - seen).total_seconds() < AWAY_S:
            return
        self.away_since = seen  # what the log said before this, the board had already
        held = [c for cid, c in self.store.active.items() if not cid.startswith("hand-")]
        for c in held:
            self.store.end(c, "away", now.isoformat())
        if held:
            log.info("Game.log: the game was closed over an hour; %d contract(s) off.", len(held))
            self._save()
            self.on_change()

    def _keep_seen(self) -> None:
        """The last time the log showed the game, saved now and then while it runs."""
        if self.latest is None or not self.contracts:
            return
        self.store.game_seen = self.latest.isoformat()
        if time.monotonic() - self._seen_saved >= SEEN_SAVE_S:
            self._seen_saved = time.monotonic()
            self._save()

    def _settle(self, caught_up: bool = False) -> None:
        """Past the login burst: move held contracts it didn't name to the history."""
        if self.settled or not self.contracts:
            return
        if self.login_at is not None:
            since, seen, wait = self.login_at, self.login_seen, SETTLE_S
        elif self.in_game is not None:  # in game, no burst: the game holds none of them
            since, seen, wait = self.in_game, self.in_game_seen, NO_BURST_S
        else:
            return
        by_log = self.latest is not None and self.latest - since >= timedelta(seconds=wait)
        by_clock = caught_up and time.monotonic() - seen >= wait
        if not (by_log or by_clock):
            return
        self.settled = True
        gone = [
            self.store.active[cid]
            for cid in sorted(self.held - self.mentioned)
            if cid in self.store.active
        ]
        if not gone:
            return
        when = datetime.now(UTC).isoformat()
        for c in gone:
            self.store.end(c, "gone", when)
        log.info("Game.log: %d contract(s) from before weren't announced at login.", len(gone))
        self._save()
        self.on_change()

    def _lines(self, lines: list[str]) -> None:
        changed = False
        for line in lines:
            self.helmet.feed(line, line_time(line))
        for event in self.parser.feed_all(lines):
            if event.mission_id:
                self.mentioned.add(event.mission_id)
            if event.time is not None:
                self.latest = event.time
                if self.in_game is None:
                    self.in_game, self.in_game_seen = event.time, time.monotonic()
            if event.kind == "contract_accepted" and self.login_at is None and event.time:
                self.login_at, self.login_seen = event.time, time.monotonic()
            if event.kind == "armistice":
                self._set_armistice(event.fields.get("armistice") == "Entering")
                continue
            if event.kind == "hangar":
                self.hangar_at = event.time
                continue
            if event.kind == "location":
                system = system_of(event.fields.get("location", ""))
                if system and system != self.system:
                    self.system = system
                    self.on_place(system)
                continue
            if not self.contracts:
                continue
            logged = self.tracker.feed(event)
            if logged is not None and logged.mission_id:
                fresh = event.time is not None and (
                    self.away_since is None or event.time > self.away_since
                )
                c = from_log(self.store, logged, self.game, revive=fresh)
                if event.kind == "contract_accepted" and fresh and c is not None and self.offers:
                    if self._accepted_offer(c):
                        self.on_read(c.id)
                changed = True
        for name in self.parser.missing():
            if name not in self.warnings:
                self.warnings.append(name)
                log.warning("Game.log: no %s line yet; the game may have changed it.", name)
        if changed:
            self._save()
            self.on_change()
        self._keep_seen()
        self._settle()

    def _save(self) -> None:
        try:
            self.store.save()
        except OSError as exc:
            log.warning("Couldn't save contracts: %s", exc)


def describe(config: dict, watch: LogWatch | None) -> tuple[str, bool]:
    """What the game log reader is doing, for Settings: (text, is it a warning)."""
    if not (config.get("contracts") or {}).get("enabled", True):
        return "Off. The Contract Board stays as it is.", False
    if not config.get("active_channel"):
        return "Choose your game folder in Settings › General first.", True
    if watch is None:
        return "Starts once NOVA has read your keybinds.", False
    if not watch.tailer.path.is_file():
        return "Waiting for Star Citizen to start.", False
    if watch.warnings:
        n = len(watch.warnings)
        return (
            f"Reading the game log, but {n} kind{'s' if n != 1 else ''} of line it expected "
            "hasn't appeared. A game update may have changed them, so some contracts might "
            "not show.",
            True,
        )
    n = len(watch.store.board())
    return f"Reading the game log. {n} contract{'s' if n != 1 else ''} on the board.", False
