"""How far apart two places are (spec 4, "Distance data").

In order of trust:

1. UEX `terminals_distances` (Gm between two terminals) for places that share an orbit,
   where orbit distances can't tell them apart, and `orbits_distances` (Gm between orbits
   in one system, one call per system).
2. UEX `jump_points`, so a hop to another system goes through the right gateways.
3. Without either, the place tree: same place, same moon, same orbit, same system, other
   system. The order is still sensible; the hop says its distance is a guess.

Everything comes through the market cache (`market/cache.py`): the UEX client's user
agent, call counting, and back-off, and kept for a week or until the game is patched.
Only what the board's places need is fetched.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field

from dudecmd.routes.places import Spot

# Guesses for hops UEX has no distance for (Gm).
LOCAL_GM = 0.6  # between moons of one planet, or a moon and its planet
SYSTEM_GM = 30.0  # across a system, when the orbits aren't known
GATE_GM = 2 * SYSTEM_GM  # to another system when nothing is known about either end


@dataclass(frozen=True)
class Hop:
    legs: tuple[float, ...]  # Gm per quantum leg (more than one through a gateway)
    known: bool  # every leg is from UEX's data, not a guess
    jumps: int = 0
    via: tuple[str, ...] = ()  # gateways passed through
    same_place: bool = False

    @property
    def gm(self) -> float:
        return sum(self.legs)


@dataclass(frozen=True)
class Gate:
    frm: str  # system, lowercase
    to: str
    orbit_out: int  # the gateway's orbit in `frm`
    orbit_in: int  # where it comes out in `to`
    name: str  # "Pyro Gateway"


@dataclass
class Network:
    orbit_gm: dict[tuple[int, int], float] = field(default_factory=dict)  # low id first
    terminal_gm: dict[tuple[int, int], float] = field(default_factory=dict)
    gates: list[Gate] = field(default_factory=list)
    orbit_system: dict[int, str] = field(default_factory=dict)  # orbit id -> system

    # -- building --
    def add_orbits(self, rows: list) -> None:
        """One system's `orbits_distances`. Pairs in two systems are left out: a trip
        between systems goes through gateways. Of a pair listed more than once, the
        latest measured counts."""
        best: dict[tuple[int, int], tuple] = {}
        for r in rows:
            a, b = int(r.get("id_orbit_origin") or 0), int(r.get("id_orbit_destination") or 0)
            if (
                not a
                or not b
                or r.get("id_star_system_origin") != r.get("id_star_system_destination")
            ):
                continue
            try:
                gm = float(r.get("distance"))
            except (TypeError, ValueError):
                continue
            key = (min(a, b), max(a, b))
            when = (int(r.get("date_modified") or r.get("date_added") or 0), int(r.get("id") or 0))
            if key not in best or when > best[key][0]:
                best[key] = (when, gm)
        for key, (_when, gm) in best.items():
            self.orbit_gm[key] = gm

    def add_gates(self, rows: list) -> None:
        for r in sorted(rows, key=lambda r: int(r.get("id") or 0)):
            frm = str(r.get("star_system_origin_name") or "").lower()
            to = str(r.get("star_system_destination_name") or "").lower()
            if not frm or not to or frm == to:
                continue
            name = str(r.get("orbit_origin_name") or "").split(" (")[0] or f"{to.title()} Gateway"
            gate = Gate(
                frm,
                to,
                int(r.get("id_orbit_origin") or 0),
                int(r.get("id_orbit_destination") or 0),
                name,
            )
            if gate not in self.gates:
                self.gates.append(gate)

    def add_terminals(self, a: int, b: int, gm: float) -> None:
        self.terminal_gm[(min(a, b), max(a, b))] = gm

    # -- reading --
    def orbits(self, a: int, b: int) -> float | None:
        if a == b:
            return 0.0
        return self.orbit_gm.get((min(a, b), max(a, b)))

    def _system_guess(self, system: str) -> float:
        """A typical distance across a system, from what UEX has for it."""
        known = sorted(
            gm
            for (a, b), gm in self.orbit_gm.items()
            if self.orbit_system.get(a) == system and gm > 0
        )
        return known[len(known) // 2] if known else SYSTEM_GM

    def _inside(self, a: Spot, orbit_a: int, b: Spot, orbit_b: int, system: str):
        """(Gm, known) for a quantum leg inside one system. Orbit 0 is unknown."""
        if orbit_a and orbit_b and orbit_a != orbit_b:
            gm = self.orbits(orbit_a, orbit_b)
            return (gm, True) if gm is not None else (self._system_guess(system), False)
        if orbit_a and orbit_a == orbit_b:
            ta, tb = a.terminal, b.terminal
            if ta and tb and ta != tb:
                gm = self.terminal_gm.get((min(ta, tb), max(ta, tb)))
                if gm is not None:
                    return gm, True
            if a.moon == b.moon:
                return 0.0, True  # the same moon or planet: a short flight, no quantum
            return LOCAL_GM, False
        return self._system_guess(system), False

    def hop(self, a: Spot, b: Spot) -> Hop:
        """From one place to another."""
        if a.name == b.name:
            return Hop((), True, same_place=True)
        sa, sb = a.system, b.system
        if not sa or not sb or sa == sb:
            gm, known = self._inside(a, a.orbit, b, b.orbit, sa or sb)
            return Hop((gm,), known and bool(sa or sb))
        path = self._gates(sa, sb)
        if path is None:
            return Hop((GATE_GM,), False, jumps=1)
        legs, known, here, orbit = [], True, a, a.orbit
        for gate in path:
            gm, ok = self._inside(here, orbit, _GATE_SPOT, gate.orbit_out, gate.frm)
            legs.append(gm)
            known = known and ok
            here, orbit = _GATE_SPOT, gate.orbit_in
        gm, ok = self._inside(here, orbit, b, b.orbit, sb)
        legs.append(gm)
        return Hop(tuple(legs), known and ok, len(path), tuple(g.name for g in path))

    def _gates(self, frm: str, to: str) -> list[Gate] | None:
        """The gateways from one system to another: fewest jumps, then shortest."""
        best = None
        for n in range(1, 4):
            for path in itertools.product(self.gates, repeat=n):
                if path[0].frm != frm or path[-1].to != to:
                    continue
                if any(path[i].to != path[i + 1].frm for i in range(n - 1)):
                    continue
                systems = [frm, *(g.to for g in path)]
                if len(set(systems)) != len(systems):
                    continue
                inner = sum(
                    self.orbits(path[i].orbit_in, path[i + 1].orbit_out) or SYSTEM_GM
                    for i in range(n - 1)
                )
                key = (inner, [g.name for g in path])
                if best is None or key < best[0]:
                    best = (key, list(path))
            if best is not None:
                return best[1]
        return None


_GATE_SPOT = Spot("", "", None, "none", 0, "", "gateway")  # a gateway is never on a moon


# -- what to fetch --
def systems_of(spots, index) -> dict[str, int]:
    """System name -> UEX system id, for the systems the spots are in (from the orbits
    UEX lists)."""
    want = {s.system for s in spots if s.system}
    out = {}
    for o in index.orbits:
        if o.system in want and o.system not in out and o.system_id:
            out[o.system] = o.system_id
    return out


def wanted(spots, index) -> list[tuple[str, dict]]:
    """(resource, params) for every UEX call these spots' distances need, cheapest
    and most useful first: gateways, one call per system, then terminal pairs that
    share an orbit."""
    out: list[tuple[str, dict]] = [("jump_points", {})]
    systems = systems_of(spots, index)
    if len(systems) > 1:  # a trip between systems may cross one in between
        for o in index.orbits:
            if o.gateway and o.system_id:
                systems.setdefault(o.system, o.system_id)
    for name in sorted(systems):
        out.append(("orbits_distances", {"id_star_system": systems[name]}))
    seen = set()
    pairs = sorted({s.name: s for s in spots}.values(), key=lambda s: s.name)
    for a, b in itertools.combinations(pairs, 2):
        ta, tb = a.terminal, b.terminal
        if ta and tb and ta != tb and a.orbit and a.orbit == b.orbit and a.moon != b.moon:
            key = (min(ta, tb), max(ta, tb))
            if key not in seen:
                seen.add(key)
                out.append(
                    (
                        "terminals_distances",
                        {"id_terminal_origin": key[0], "id_terminal_destination": key[1]},
                    )
                )
    return out


def load_network(cache, spots, index, *, calls: int = 0) -> tuple[Network, int]:
    """The network from the cache, fetching up to `calls` missing answers. Returns it and
    how many answers are still missing."""
    net = Network(orbit_system={o.id: o.system for o in index.orbits})
    missing = 0
    budget = [calls]
    for resource, params in wanted(spots, index):
        ans = None
        if not cache.fresh(resource, **params) and budget[0] > 0:
            budget[0] -= 1
            try:
                ans = cache.get(resource, **params)
            except Exception:  # noqa: BLE001 - offline, or UEX has nothing: what's stored
                ans = None
        ans = ans or cache.cached(resource, **params)
        if ans is None:
            missing += 1
            continue
        if resource == "jump_points":
            net.add_gates(ans.data)
        elif resource == "orbits_distances":
            net.add_orbits(ans.data)
        else:
            for row in ans.data:
                try:
                    net.add_terminals(
                        params["id_terminal_origin"],
                        params["id_terminal_destination"],
                        float(row.get("distance")),
                    )
                except (TypeError, ValueError):
                    pass
    return net, missing
