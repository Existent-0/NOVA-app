"""The board's place names matched to UEX's places (spec 4, "Place names to UEX ids").

The board's names are the game's own ("Area18", "Port Tressler", "HDMS-Oparei"); UEX has
its own spelling ("Area 18"). A name is matched by exact name (ignoring case, spaces, and
punctuation), then through the place aliases in `market/aliases.json`, then fuzzily
(RapidFuzz, 90 or more), only among places in the same star system when the game says
which. Names that differ in a number or a code ("PYAM-FARSTAT-2-0", "-2-3") never match
each other, however alike the rest reads. Matches are remembered.

Every place has a spot in the tree: system › orbit (a planet, a Lagrange point, a
gateway) › moon › the place itself. A place UEX doesn't list still gets one when the
game's own longer names say where it is: global.ini has both "HDPC-Cassillo" and
"HDPC-Cassillo on Hurston".
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from rapidfuzz import fuzz, process

ALIASES = Path(__file__).parent.parent / "market" / "aliases.json"
FUZZY = 90.0  # at or above this, a fuzzy match counts
# Kinds a place can be. Exit and entry times are per kind (travel.py).
KINDS = ("station", "city", "outpost", "poi", "gateway")
# The UEX list each kind comes from, and the field on a terminal that points at it.
SOURCES = (
    ("space_stations", "station", "id_space_station"),
    ("cities", "city", "id_city"),
    ("outposts", "outpost", "id_outpost"),
    ("poi", "poi", "id_poi"),
)
RESOURCES = ("terminals", *(s[0] for s in SOURCES), "orbits", "moons")
# Terminal types worth measuring distances from, best first: a commodity terminal is
# where a hauler lands.
TERMINAL_RANK = ("commodity", "item", "commodity_raw", "refinery", "fuel")


def flat(text: str) -> str:
    """Lowercase letters and digits only: "Area18" and "Area 18" are the same."""
    return re.sub(r"[^a-z0-9]", "", text.lower().replace("&", "and"))


def words(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower().replace("&", "and")).split())


_ROMAN = re.compile(r"^(i|ii|iii|iv|v|vi|vii|viii|ix|x)$")


def codes(text: str) -> tuple[str, ...]:
    """The parts of a name that tell a place from its neighbors: anything with a digit,
    a Roman numeral, or a single letter ("S1DC06", "IV", the "B" of "Complex-B")."""
    return tuple(
        sorted(
            w
            for w in words(text).split()
            if any(c.isdigit() for c in w) or _ROMAN.match(w) or len(w) == 1
        )
    )


# Where a mission sends you inside or beside a place: "the clinic inside Checkmate at the
# L4 Lagrange of Pyro II", "Cafe Musain in Levski", "Ruin Station Habs".
_INSIDE = re.compile(r"^.*?\b(?:inside|in|within)\s+(?:the\s+)?", re.IGNORECASE)
_WHERE = re.compile(
    r"\s+(?:at the L\d|at [\w' -]+'s L\d|above|on|near|around|orbiting)\s+.*$", re.IGNORECASE
)
_PART = re.compile(r"\s+(?:clinic|entrance|habs|refinery|hangar \d+)$", re.IGNORECASE)
# The game's longer names, which say what a place is on or near.
_LAGRANGE_OF = re.compile(r"^(?P<core>.+?) at the L(?P<l>\d) Lagrange of (?P<body>.+)$", re.I)
_LAGRANGE_S = re.compile(r"^(?P<core>.+?) at (?P<body>.+?)'s L(?P<l>\d) Lagrange point$", re.I)
_ON = re.compile(r"^(?P<core>.+?) (?:on|around|above|orbiting) (?P<body>.+)$", re.I)
_WITHIN = re.compile(r"^(?P<core>.+?) within (?P<body>.+?)'s asteroid belt$", re.I)


def core(name: str) -> str:
    """The place itself out of a longer mission location: "Checkmate" from "the clinic
    inside Checkmate at the L4 Lagrange of Pyro II". The name as it is when there's
    nothing around it."""
    out = name.strip()
    if re.search(r"\b(inside|in|within)\s", out, re.IGNORECASE) and not _WITHIN.match(out):
        out = _INSIDE.sub("", out)
    m = _WITHIN.match(out)
    if m:
        out = m.group("core")
    out = _WHERE.sub("", out)
    out = _PART.sub("", out).strip()
    return out or name.strip()


@dataclass(frozen=True)
class Body:
    """What a place is on or near, as the game words it: "Hurston", or L4 of "Pyro II"."""

    name: str
    lagrange: int = 0


def bodies(names) -> dict[str, Body]:
    """Each place's body, from the game's longer names: "HDPC-Cassillo on Hurston" gives
    HDPC-Cassillo -> Hurston. Keyed by the flat name. The first wording found wins."""
    out: dict[str, Body] = {}
    for n in sorted(names):
        for rx in (_LAGRANGE_OF, _LAGRANGE_S, _WITHIN, _ON):
            m = rx.match(n.strip())
            if not m:
                continue
            body = m.group("body").strip()
            near = re.search(r"\b(?:near|in) (.+)$", body)  # "Hartmoore Platform near Orison"
            body = near.group(1) if near and rx is _ON else body
            lag = int(m.group("l")) if "l" in m.groupdict() else 0
            out.setdefault(flat(core(m.group("core"))), Body(body, lag))
            break
    return out


@dataclass(frozen=True)
class UexPlace:
    kind: str  # station | city | outpost | poi | gateway
    id: int  # in UEX's list for that kind
    name: str
    system: str  # "Stanton"
    orbit: int  # UEX orbit id: the planet, Lagrange point, or gateway it's at; 0 unknown
    orbit_name: str = ""
    moon: str = ""  # "" when it's not on or around a moon
    terminal: int = 0  # a UEX terminal there, for terminal distances; 0 none
    max_container: int = 0  # the biggest box its terminal takes (SCU), 0 unknown
    live: bool = True  # in the current game, as far as UEX knows
    names: tuple[str, ...] = ()  # every name it goes by, its own first


@dataclass(frozen=True)
class Spot:
    """A place on the board, and what's known about where it is."""

    name: str  # the board's name
    system: str = ""  # lowercase, "" unknown ("stanton")
    uex: UexPlace | None = None
    # exact | alias | fuzzy | tree (only where it is) | body (a planet, moon, or
    # Lagrange point itself) | none
    how: str = "none"
    orbit: int = 0  # UEX orbit id, 0 unknown
    moon: str = ""
    kind: str = ""  # station | city | outpost | poi | gateway | orbit (in space), "" unknown

    @property
    def terminal(self) -> int:
        return self.uex.terminal if self.uex else 0


@lru_cache(maxsize=1)
def place_aliases() -> dict[str, str]:
    """The game's name -> UEX's name, for places the two spell too differently to match."""
    try:
        data = json.loads(ALIASES.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return {flat(k): v for k, v in (data.get("places") or {}).items()}


def _int(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _terminal_rank(t: dict) -> tuple:
    kind = str(t.get("type") or "")
    rank = TERMINAL_RANK.index(kind) if kind in TERMINAL_RANK else len(TERMINAL_RANK)
    return (not t.get("is_available_live", 1), rank, _int(t.get("id")))


@dataclass(frozen=True)
class Orbit:
    id: int
    system: str  # lowercase
    names: tuple[str, ...]  # "Monox", "Pyro II"
    lagrange: int = 0  # 1-5 for a Lagrange point
    planet: str = ""  # a Lagrange point's planet ("Monox")
    system_id: int = 0
    gateway: bool = False


@dataclass(frozen=True)
class Moon:
    names: tuple[str, ...]
    system: str
    orbit: int


@dataclass
class PlaceIndex:
    places: list[UexPlace] = field(default_factory=list)
    orbits: list[Orbit] = field(default_factory=list)
    moons: list[Moon] = field(default_factory=list)
    bodies: dict[str, Body] = field(default_factory=dict)  # from the game's own names
    _memo: dict[tuple[str, str], Spot] = field(default_factory=dict, repr=False)

    @classmethod
    def from_rows(cls, rows: dict[str, list], game_names=()) -> PlaceIndex:
        """From UEX's lists (`RESOURCES`, each as UEX sent it; any may be missing) and the
        game's place names (for where places UEX doesn't list are)."""
        terminals = sorted(rows.get("terminals") or [], key=_terminal_rank)
        best: dict[tuple[str, int], dict] = {}  # (kind, id) -> its best terminal
        for t in terminals:
            for _res, kind, key in SOURCES:
                pid = _int(t.get(key))
                if pid:
                    best.setdefault((kind, pid), t)
                    break  # a station's terminal may name its POI too: one is enough
        out: dict[tuple[str, int], UexPlace] = {}
        for res, kind, _key in SOURCES:
            for r in rows.get(res) or []:
                pid = _int(r.get("id"))
                name = str(r.get("name") or "").strip()
                if not pid or not name:
                    continue
                if kind == "poi" and any(_int(r.get(k)) for _r, _k, k in SOURCES[:3]):
                    continue  # a POI that is a station, city, or outpost: listed there
                t = best.get((kind, pid), {})
                plain = re.sub(r"\s*\([^)]*\)$", "", name)  # "Pyro Gateway (Stanton)"
                names = [
                    name,
                    plain,
                    r.get("nickname") if kind == "station" else "",
                    t.get("displayname"),
                ]
                is_gate = kind == "station" and bool(r.get("is_jump_point"))
                out[(kind, pid)] = UexPlace(
                    "gateway" if is_gate else kind,
                    pid,
                    name,
                    str(r.get("star_system_name") or ""),
                    _int(r.get("id_orbit")),
                    str(r.get("orbit_name") or ""),
                    str(r.get("moon_name") or ""),
                    _int(t.get("id")),
                    _int(t.get("max_container_size") or t.get("mcs")),
                    bool(r.get("is_available_live", 1)),
                    tuple(dict.fromkeys(str(n).strip() for n in names if n and str(n).strip())),
                )
        for (kind, pid), t in best.items():  # places only a terminal names
            if (kind, pid) in out:
                continue
            own = "space_station_name" if kind == "station" else f"{kind}_name"
            name = str(t.get(own) or t.get("displayname") or "").strip()
            if not name:
                continue
            out[(kind, pid)] = UexPlace(
                kind,
                pid,
                name,
                str(t.get("star_system_name") or ""),
                _int(t.get("id_orbit")),
                str(t.get("orbit_name") or ""),
                str(t.get("moon_name") or ""),
                _int(t.get("id")),
                _int(t.get("max_container_size") or t.get("mcs")),
                bool(t.get("is_available_live", 1)),
                tuple(dict.fromkeys(n for n in (name, str(t.get("displayname") or "")) if n)),
            )
        # A fixed order, so equal matches always break the same way.
        places = sorted(out.values(), key=lambda p: (not p.live, KINDS.index(p.kind), p.id))
        return cls(
            places,
            _orbits(rows.get("orbits") or []),
            _moons(rows.get("moons") or []),
            bodies(game_names),
        )

    # -- matching --
    def match(self, name: str, system: str = "") -> Spot:
        """The UEX place for a board name. `system`: what the game says ("pyro")."""
        key = (name, system.lower())
        if key not in self._memo:
            self._memo[key] = self._match(name, system.lower())
        return self._memo[key]

    def _match(self, name: str, system: str) -> Spot:
        if not name.strip():
            return Spot(name, system)
        found = self._find(name, system)
        if found is None and core(name) != name.strip():
            found = self._find(core(name), system)
        if found is not None:
            p, how = found
            return Spot(name, system or p.system.lower(), p, how, p.orbit, p.moon, p.kind)
        return self._from_tree(name, system)

    def _pool(self, system: str) -> list[UexPlace]:
        if not system:
            return self.places
        return [p for p in self.places if p.system.lower() == system]

    def _find(self, name: str, system: str) -> tuple[UexPlace, str] | None:
        pool = self._pool(system)
        target = flat(name)
        if not target:
            return None
        exact = [p for p in pool if any(flat(n) == target for n in p.names)]
        if exact:
            return exact[0], "exact"
        alias = place_aliases().get(target)
        if alias:
            hit = [p for p in pool if any(flat(n) == flat(alias) for n in p.names)]
            if hit:
                return hit[0], "alias"
        mine = codes(name)
        choices = [(words(n), i) for i, p in enumerate(pool) for n in p.names if codes(n) == mine]
        if choices:
            found = process.extract(
                words(name),
                [c[0] for c in choices],
                scorer=fuzz.ratio,
                score_cutoff=FUZZY,
                limit=None,
            )
            if found:  # best score first; equal scores go to the place listed first
                found.sort(key=lambda f: (-f[1], choices[f[2]][1]))
                return pool[choices[found[0][2]][1]], "fuzzy"
        # A name UEX writes with a prefix: "Ambitious Dream Station" is UEX's
        # "CRU-L1 Ambitious Dream Station". Only when exactly one place fits.
        mine_words = set(words(name).split())
        if len(mine_words) >= 2:
            fits = {
                i
                for i, p in enumerate(pool)
                for n in p.names
                if mine_words <= set(words(n).split()) and set(mine) <= set(codes(n))
            }
            if len(fits) == 1:
                return pool[fits.pop()], "fuzzy"
        return None

    # -- where a place UEX doesn't list is --
    def _from_tree(self, name: str, system: str) -> Spot:
        body = self.bodies.get(flat(core(name))) or self.bodies.get(flat(name))
        if body is None:
            # A planet, moon, or Lagrange point itself: "Crusader", "Daymar", "CRU-L1". A
            # Start From can be in orbit there, not at any one place.
            orbit, moon = self.locate(Body(core(name)), system)
            if not orbit:
                return Spot(name, system)
            sys_name = system or next((o.system for o in self.orbits if o.id == orbit), "")
            return Spot(name, sys_name, None, "body", orbit, moon, "orbit")
        orbit, moon = self.locate(body, system)
        if not orbit:
            return Spot(name, system)
        sys_name = system or next((o.system for o in self.orbits if o.id == orbit), "")
        return Spot(
            name,
            sys_name,
            None,
            "tree",
            orbit,
            moon,
            "outpost" if moon or not body.lagrange else "station",
        )

    def locate(self, body: Body, system: str = "") -> tuple[int, str]:
        """(orbit id, moon name) for what a place is on: a planet, a moon, or a planet's
        Lagrange point. (0, "") when UEX doesn't know it."""
        key = flat(place_aliases().get(flat(body.name), body.name))
        orbits = [o for o in self.orbits if not system or o.system == system]
        if body.lagrange:
            planet = next(
                (o for o in orbits if not o.lagrange and any(flat(n) == key for n in o.names)),
                None,
            )
            names = {flat(n) for n in planet.names} if planet else {key}
            hit = next(
                (o for o in orbits if o.lagrange == body.lagrange and flat(o.planet) in names),
                None,
            )
            return (hit.id, "") if hit else (0, "")
        for o in orbits:  # a planet, or a Lagrange point by its own name ("CRU-L1")
            if any(flat(n) == key for n in o.names):
                return o.id, ""
        for m in self.moons:
            if (not system or m.system == system) and any(flat(n) == key for n in m.names):
                return m.orbit, m.names[0]
        return 0, ""


def body_names(index: PlaceIndex) -> list[str]:
    """Planets, moons, and Lagrange points by the names players use ("Crusader",
    "Daymar", "CRU-L1"), for Start From. Stars and gateways are left out (a gateway is a
    place of its own)."""
    out = []
    for o in index.orbits:
        if o.gateway or "(star)" in o.names[0].lower():
            continue
        out.append(o.names[-1] if o.lagrange else o.names[0])  # "CRU-L1" over the long name
    out += [m.names[0] for m in index.moons]
    return sorted(dict.fromkeys(n for n in out if n), key=str.casefold)


def _orbits(rows: list) -> list[Orbit]:
    out = []
    for r in sorted(rows, key=lambda r: _int(r.get("id"))):
        name = str(r.get("name") or "")
        m = re.match(r"^(.+?) Lagrange Point (\d)$", name)
        names = tuple(dict.fromkeys(n for n in (name, str(r.get("name_origin") or "")) if n))
        out.append(
            Orbit(
                _int(r.get("id")),
                str(r.get("star_system_name") or "").lower(),
                names,
                int(m.group(2)) if m else 0,
                m.group(1) if m else "",
                _int(r.get("id_star_system")),
                bool(r.get("is_jump_point")),
            )
        )
    return out


def _moons(rows: list) -> list[Moon]:
    return [
        Moon(
            tuple(
                dict.fromkeys(
                    n for n in (str(r.get("name") or ""), str(r.get("name_origin") or "")) if n
                )
            ),
            str(r.get("star_system_name") or "").lower(),
            _int(r.get("id_orbit")),
        )
        for r in sorted(rows, key=lambda r: _int(r.get("id")))
        if r.get("name")
    ]


def load_index(cache, game_names=(), *, calls: int = 0) -> PlaceIndex:
    """The index from the market cache. With `calls`, up to that many fetches for lists
    that are missing or out of date (kept for a week, or until the game is patched)."""
    rows: dict[str, list] = {}
    budget = [calls]
    for res in RESOURCES:
        ans = None
        if not cache.fresh(res) and budget[0] > 0:
            budget[0] -= 1
            try:
                ans = cache.get(res)
            except Exception:  # noqa: BLE001 - offline: whatever is stored
                ans = None
        ans = ans or cache.cached(res)
        if ans is not None:
            rows[res] = ans.data
    return PlaceIndex.from_rows(rows, game_names)


def missing_lists(cache) -> list[str]:
    """UEX lists the index still needs."""
    return [r for r in RESOURCES if not cache.fresh(r)]
