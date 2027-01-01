"""The Flight Log: what you flew, where you went and what you earned, one file a session.

Kept in data_root()/flight_log on this PC only, and never sent. A session runs until the game
has been quiet for half an hour, so a crash or a restart carries on in the same one. Your
name is never written. Nothing shows the log yet; `totals` and `events` are laid out for a
page to read.
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from dudecmd.store.files import read_json, write_json
from dudecmd.telemetry.arrivals import Arrivals, _path
from dudecmd.telemetry.situation import _enum, game_state

log = logging.getLogger(__name__)

VERSION = 1
SESSION_GAP_S = 30 * 60.0
SAVE_S = 60.0
STEP_MOST_S = 2.0  # a longer gap between looks isn't time played
LANDED_S, FLOWN_S = 3.0, 10.0  # a landing can bounce, and a parked ship can rock
ALIVE_S = 5.0  # health can read zero while you load in
MONEY_S = 2.0  # a balance counts once it has held this long
AFTER_TRAVEL_S = 5.0  # the ship is still slowing down from a jump


def folder() -> Path:
    from dudecmd.store.files import data_root

    return data_root() / "flight_log"


def _stamp(wall: float) -> str:
    return datetime.fromtimestamp(wall).astimezone().isoformat(timespec="seconds")


def sessions(where: Path | None = None) -> list[dict]:
    """Every session kept, the newest first."""
    files = sorted((where or folder()).glob("*.json"), reverse=True)
    return [d for d in map(read_json, files) if d and d.get("version") == VERSION]


class FlightLog:
    def __init__(self, where: Path | None = None) -> None:
        self.where = where or folder()
        self.data: dict | None = None
        self.path: Path | None = None
        self._seen = float("-inf")  # wall clock of the last report from the game
        self._dirty = False
        self._saved_at = float("-inf")
        self._fresh()

    def _fresh(self) -> None:
        """What's being followed from one look to the next."""
        self._last: float | None = None
        self._arrivals = Arrivals()
        self._ship = ""
        self._place = ""
        self._alive_since: float | None = None
        self._air_since: float | None = None
        self._down_since: float | None = None
        self._flown = False
        self._travel: tuple[float, str] | None = None  # (meters to go as it began, where to)
        self._traveled_at = float("-inf")
        self._money: tuple[int, float] | None = None  # a new balance, and since when
        self._contract = ""
        self._crime: int | None = None

    def _begin(self, wall: float) -> None:
        last = max(self.where.glob("*.json"), default=None)
        data = read_json(last) if last is not None else None
        if data and data.get("version") == VERSION:
            try:
                ended = datetime.fromisoformat(data["end"]).timestamp()
            except (KeyError, TypeError, ValueError):
                ended = float("-inf")
            if 0 <= wall - ended < SESSION_GAP_S:
                self.data, self.path = data, last
                return
        name = datetime.fromtimestamp(wall).strftime("%Y-%m-%d %H%M%S")
        self.path = self.where / f"{name}.json"
        self.data = {
            "version": VERSION,
            "start": _stamp(wall),
            "end": _stamp(wall),
            "totals": {
                "played_s": 0.0,
                "flown_s": 0.0,
                "landings": 0,
                "deaths": 0,
                "quantum_trips": 0,
                "quantum_m": 0.0,
                "top_speed": 0.0,
                "top_speed_ship": "",
                "earned": 0,
                "spent": 0,
            },
            "balance": None,
            "ships": {},
            "events": [],
        }

    def _event(self, wall: float, kind: str, **more) -> None:
        self.data["events"].append({"at": _stamp(wall), "kind": kind, **more})
        self._dirty = True

    def update(self, frame, now: float, wall: float) -> None:
        """One look at the newest report (None: no report)."""
        if frame is None or game_state(frame) != "in_game" or not frame.HasField("actor"):
            self._fresh()
            self.save(now)
            return
        if self.data is None or wall - self._seen >= SESSION_GAP_S:
            self.close()
            self._begin(wall)
        step = 0.0 if self._last is None else min(max(now - self._last, 0.0), STEP_MOST_S)
        self._last, self._seen = now, wall
        d, totals = self.data, self.data["totals"]
        d["end"] = _stamp(wall)
        totals["played_s"] += step
        self._dirty = True
        actor = frame.actor
        inside = _path(actor.state.location)[1]
        self._place = inside[-1][1] if inside else ""
        self._you(actor, now, wall)
        place = self._arrivals.update(frame, now)
        if place is not None:
            self._event(wall, "place", name=place.name, within=place.within)
        if frame.HasField("vehicle"):
            self._flight(frame.vehicle.state, step, now, wall)
        else:
            if self._flown and self._down_since is not None:
                self._landed(wall)  # straight out of the seat
            self._ship, self._travel = "", None
            self._air_since = self._down_since = None
        if now - self._saved_at >= SAVE_S:
            self.save(now)

    def _you(self, actor, now: float, wall: float) -> None:
        totals, state, health = self.data["totals"], actor.state, actor.vitals.health
        alive = not (health.max > 0 and health.current <= 0)
        if alive:
            self._alive_since = now if self._alive_since is None else self._alive_since
        elif self._alive_since is not None:
            if now - self._alive_since >= ALIVE_S:
                totals["deaths"] += 1
                self._event(wall, "died", place=self._place)
            self._alive_since = None

        # The server sends the balance a little after you load in: zero is "not yet".
        money = state.uec_balance
        if money > 0:
            if self._money is None or self._money[0] != money:
                self._money = (money, now)
            elif now - self._money[1] >= MONEY_S and money != self.data["balance"]:
                before, self.data["balance"] = self.data["balance"], money
                if before is not None:
                    change = money - before
                    totals["earned" if change > 0 else "spent"] += abs(change)
                    self._event(wall, "money", change=change)
        if state.HasField("tracked_contract") and state.tracked_contract.HasField("details"):
            title = state.tracked_contract.details.title.strip()
            if title and title != self._contract:
                self._contract = title
                self._event(wall, "contract", title=title)
        if self._crime is not None and state.crime_stat > self._crime:
            self._event(wall, "crime", level=state.crime_stat)
        self._crime = state.crime_stat

    def _flight(self, v, step: float, now: float, wall: float) -> None:
        d, totals = self.data, self.data["totals"]
        name = v.name or v.class_name
        ship = d["ships"].setdefault(name, {"seconds": 0.0, "landings": 0})
        ship["seconds"] += step
        if name != self._ship:
            self._ship, self._flown = name, False
            self._air_since = self._down_since = self._travel = None
            if name != self.data.get("last_ship"):
                self.data["last_ship"] = name
                self._event(wall, "ship", name=name)
        if not v.HasField("flight"):
            return
        traveling = v.HasField("quantum_travel") and (
            _enum(v.quantum_travel, "state", "QUANTUM_TRAVEL_STATE_") == "traveling"
        )
        self._quantum(v.quantum_travel, traveling, now, wall)
        speed = v.flight.instruments.speed
        if now - self._traveled_at > AFTER_TRAVEL_S and speed > totals["top_speed"]:
            totals["top_speed"], totals["top_speed_ship"] = round(speed, 1), name
        if not v.flight.state.is_landed:
            totals["flown_s"] += step
            self._down_since = None
            self._air_since = now if self._air_since is None else self._air_since
            self._flown = self._flown or now - self._air_since >= FLOWN_S
            return
        self._air_since = None
        self._down_since = now if self._down_since is None else self._down_since
        if self._flown and now - self._down_since >= LANDED_S:
            self._landed(wall)

    def _landed(self, wall: float) -> None:
        self._flown = False
        self.data["totals"]["landings"] += 1
        self.data["ships"][self._ship]["landings"] += 1
        self._event(wall, "landed", ship=self._ship, place=self._place)

    def _quantum(self, q, traveling: bool, now: float, wall: float) -> None:
        if traveling:
            self._traveled_at = now
            to = q.destination.display_name if q.HasField("destination") else ""
            left = q.remaining_distance_m if q.HasField("remaining_distance_m") else 0.0
            if self._travel is None or left > self._travel[0]:
                self._travel = (left, to or (self._travel[1] if self._travel else ""))
            self._left = left
        elif self._travel is not None:
            went = max(0.0, self._travel[0] - self._left)
            to, self._travel = self._travel[1], None
            self.data["totals"]["quantum_trips"] += 1
            self.data["totals"]["quantum_m"] += went
            self._event(wall, "quantum", to=to, meters=round(went))

    def save(self, now: float = float("-inf")) -> None:
        if self.data is None or not self._dirty:
            return
        self._saved_at, self._dirty = now, False
        try:
            write_json(self.path, self.data)
            self.path.with_suffix(self.path.suffix + ".bak").unlink(missing_ok=True)
        except OSError:
            log.exception("Flight log")

    def close(self) -> None:
        self.save()
        self.data = self.path = None
