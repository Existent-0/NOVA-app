"""The board's contracts as a route (spec 3, 5, and 9): visits, solved, laid out.

Each place with something left to do is one visit: drop-offs first, then pickups. When
two places feed each other (pick up at A for B, and at B for A) one visit each can't
work, so each of those places becomes two visits, one to drop off and one to pick up.

Only SCU with a known pickup counts toward the load: the log rarely says where cargo
was collected, and counting it as aboard from the start would call most boards too full.
The plan says so when it matters.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from dudecmd.routes import solve as solver
from dudecmd.routes import travel
from dudecmd.routes.distance import Hop, Network
from dudecmd.routes.places import PlaceIndex, Spot

GOALS = ("time", "distance", "jumps")
JUMP_WEIGHT = 10**7  # fewest jumps first: one jump outweighs any time inside a system


@dataclass
class Step:
    leg_id: str
    cargo: str
    scu: int | None
    other: str  # where it goes to (a pickup) or came from (a drop-off), "" unknown
    contract: str  # its contract's id


@dataclass
class PlanStop:
    place: str
    role: str  # "" (everything there) | "dropoff" | "pickup" (a place visited twice)
    drops: list[Step]
    picks: list[Step]
    hop: Hop | None  # from the stop before, or from Start From; None for the first
    hop_s: float  # seconds for that hop, 0 for the first without a start
    load: int  # SCU aboard when leaving (known pickups only)
    pinned: bool = False
    located: bool = True  # UEX or the tree knows where it is


@dataclass
class Plan:
    stops: list[PlanStop] = field(default_factory=list)
    start: str = ""
    total_s: float = 0.0
    gm: float = 0.0
    jumps: int = 0
    known: bool = True  # every distance from UEX's data
    capacity: int | None = None
    peak: int = 0
    over: int = 0
    exact: bool = True
    drive: str = ""
    warnings: list[str] = field(default_factory=list)  # ⚠ lines
    notes: list[str] = field(default_factory=list)  # quiet lines

    @property
    def places(self) -> list[str]:
        """Each place once, in the planned order, for the board's stop order."""
        return list(dict.fromkeys(s.place for s in self.stops))


@dataclass
class _Visit:
    place: str
    role: str
    accepted: str  # the earliest acceptance of a contract with something here
    drops: list = field(default_factory=list)  # (leg, contract)
    picks: list = field(default_factory=list)

    @property
    def key(self) -> tuple:
        return (self.place.casefold(), self.place, self.accepted, self.role)


def _legs(contracts):
    """Legs with something left to do and a place to take it, with their contract."""
    for c in contracts:
        for lg in sorted(c.legs, key=lambda lg: lg.order):
            if lg.done or not lg.dropoff or lg.pickup == lg.dropoff:
                continue
            yield lg, c


def _cycles(edges: set[tuple[str, str]], places: list[str]) -> set[str]:
    """Places on a loop of pickups and drops (Tarjan's strongly connected parts)."""
    nxt: dict[str, list[str]] = {p: [] for p in places}
    for a, b in sorted(edges):
        nxt[a].append(b)
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on: set[str] = set()
    out: set[str] = set()
    counter = [0]

    def visit(v: str) -> None:
        index[v] = low[v] = counter[0]
        counter[0] += 1
        stack.append(v)
        on.add(v)
        for w in nxt[v]:
            if w not in index:
                visit(w)
                low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            part = []
            while True:
                w = stack.pop()
                on.discard(w)
                part.append(w)
                if w == v:
                    break
            if len(part) > 1:
                out.update(part)

    for p in places:
        if p not in index:
            visit(p)
    return out


def visits(contracts) -> list[_Visit]:
    legs = list(_legs(contracts))
    places = sorted(
        {p for lg, _c in legs for p in (lg.pickup, lg.dropoff) if p},
        key=lambda p: (p.casefold(), p),
    )
    split = _cycles({(lg.pickup, lg.dropoff) for lg, _c in legs if lg.pickup}, places)
    out: dict[tuple[str, str], _Visit] = {}

    def at(place: str, role: str, c) -> _Visit:
        key = (place, role if place in split else "")
        v = out.get(key)
        if v is None:
            v = out[key] = _Visit(place, key[1], c.accepted_at)
        v.accepted = min(v.accepted, c.accepted_at)
        return v

    for lg, c in legs:
        at(lg.dropoff, "dropoff", c).drops.append((lg, c))
        if lg.pickup:
            at(lg.pickup, "pickup", c).picks.append((lg, c))
    return sorted(out.values(), key=lambda v: v.key)


def spot_for(place: str, game, index: PlaceIndex | None) -> Spot:
    system = (game.places.get(place) or "") if game is not None else ""
    if index is None:
        return Spot(place, system)
    return index.match(place, system)


def make_plan(
    contracts,
    *,
    game=None,
    index: PlaceIndex | None = None,
    net: Network | None = None,
    start: str = "",
    here: str | None = None,
    capacity: int | None = None,
    drive: str | None = None,
    goal: str = "time",
    pinned: dict[str, int] | None = None,
) -> Plan:
    """The route for the board. `here`: where the player is, once the game reports it
    (telemetry); until then `start`, the player's Start From. `pinned`: place -> the
    position the player moved it to."""
    net = net or Network()
    table = travel.table()
    drv = table.drive(drive)
    times = table.times
    vs = visits(contracts)
    origin = (here or start or "").strip()
    plan = Plan(start=origin, capacity=capacity or None, drive=drv.name)
    if not vs:
        return plan
    spots = [spot_for(v.place, game, index) for v in vs]
    begin = spot_for(origin, game, index) if origin else None
    n = len(vs)
    pick_at: dict[str, int] = {}
    for i, v in enumerate(vs):
        for lg, _c in v.picks:
            pick_at[lg.id] = i
    before = [
        tuple(sorted({pick_at[lg.id] for lg, _c in v.drops if lg.id in pick_at} - {i}))
        for i, v in enumerate(vs)
    ]
    delta = [0] * n
    for i, v in enumerate(vs):
        for lg, _c in v.picks:
            delta[i] += lg.scu or 0
        for lg, _c in v.drops:
            if lg.id in pick_at:
                delta[i] -= lg.scu or 0
    moved = [sum(lg.scu or 0 for lg, _c in v.drops + v.picks) for v in vs]
    hops = [[net.hop(spots[i], spots[j]) for j in range(n)] for i in range(n)]
    secs = [
        [
            travel.hop_s(hops[i][j], drv, times, spots[i], spots[j])
            + travel.stop_s(times, moved[j])
            for j in range(n)
        ]
        for i in range(n)
    ]
    first = [net.hop(begin, spots[j]) if begin else None for j in range(n)]
    first_s = [
        (travel.hop_s(first[j], drv, times, begin, spots[j]) if begin else 0.0)
        + travel.stop_s(times, moved[j])
        for j in range(n)
    ]

    def weigh(hop: Hop | None, seconds: float) -> int:
        if goal == "distance":
            return round((hop.gm if hop else 0.0) * 1000)
        jumps = hop.jumps if hop else 0
        return (jumps * JUMP_WEIGHT if goal == "jumps" else 0) + round(seconds)

    cost = [[weigh(hops[i][j], secs[i][j]) for j in range(n)] for i in range(n)]
    start_cost = [weigh(first[j], first_s[j]) for j in range(n)]
    pins = {}
    for place, pos in sorted((pinned or {}).items(), key=lambda kv: (kv[1], kv[0])):
        hit = next((i for i, v in enumerate(vs) if v.place == place), None)
        if hit is not None and hit not in pins.values():
            pins[min(pos, n - 1)] = hit
    sol = solver.solve(solver.Problem(cost, start_cost, before, delta, plan.capacity, pins))
    plan.exact, plan.peak, plan.over = sol.exact, sol.peak, sol.over
    load = 0
    pinned_visits = set(pins.values()) if not sol.pins_dropped else set()
    for k, i in enumerate(sol.order):
        v = vs[i]
        hop = first[i] if k == 0 else hops[sol.order[k - 1]][i]
        seconds = first_s[i] if k == 0 else secs[sol.order[k - 1]][i]
        load += delta[i]
        if plan.stops and plan.stops[-1].place == v.place:  # a place visited twice in a row
            last = plan.stops[-1]
            last.role = ""
            last.drops += [_step(lg, c, lg.pickup if lg.id in pick_at else "") for lg, c in v.drops]
            last.picks += [_step(lg, c, lg.dropoff) for lg, c in v.picks]
            last.load = load
            last.pinned = last.pinned or i in pinned_visits
            continue
        plan.stops.append(
            PlanStop(
                v.place,
                v.role,
                [_step(lg, c, lg.pickup if lg.id in pick_at else "") for lg, c in v.drops],
                [_step(lg, c, lg.dropoff) for lg, c in v.picks],
                hop,
                seconds,
                load,
                i in pinned_visits,
                spots[i].orbit > 0 or spots[i].uex is not None,
            )
        )
        plan.total_s += seconds
        if hop is not None:
            plan.gm += hop.gm
            plan.jumps += hop.jumps
            plan.known = plan.known and hop.known
    _messages(plan, sol, vs, pick_at)
    return plan


def _step(lg, c, other: str) -> Step:
    return Step(lg.id, lg.cargo, lg.scu, other, c.id)


def _messages(plan: Plan, sol, vs, pick_at) -> None:
    if plan.over and plan.capacity:
        where = _peak_place(plan)
        plan.warnings.append(
            f"⚠ Too much cargo: {plan.peak} SCU aboard at once after {where}, and your "
            f"ship holds {plan.capacity}. Split the run or take one contract off."
        )
    if sol.pins_dropped:
        plan.warnings.append(
            "⚠ The stops you moved can't stay there: a drop-off would come before its "
            "pickup. This order leaves them out of place."
        )
    lost = sorted({s.place for s in plan.stops if not s.located}, key=str.casefold)
    if lost:
        names = ", ".join(lost[:3]) + (f", and {len(lost) - 3} more" if len(lost) > 3 else "")
        plan.notes.append(f"Not on UEX's map yet, so placed by system only: {names}.")
    if plan.capacity:
        no_pickup = sum(1 for v in vs for lg, _c in v.drops if lg.id not in pick_at)
        no_scu = sum(1 for v in vs for lg, _c in v.drops + v.picks if lg.scu is None)
        if no_pickup:
            plan.notes.append(
                f"{no_pickup} drop-off{'s' if no_pickup != 1 else ''} with no pickup "
                "logged, so the load counts only cargo picked up on this run."
            )
        if no_scu:
            plan.notes.append("Some SCU isn't logged, so the load may be higher.")


def _peak_place(plan: Plan) -> str:
    best = max(plan.stops, key=lambda s: s.load, default=None)
    return best.place if best else "a pickup"


def total_text(plan: Plan) -> str:
    """ "about 52 min · 2 jumps · 38 Gm" for the foot of the Route view."""
    if not plan.stops:
        return ""
    parts = [travel.about(plan.total_s)]
    if plan.jumps:
        parts.append(f"{plan.jumps} jump{'s' if plan.jumps != 1 else ''}")
    if plan.gm >= 0.05:
        parts.append(f"{plan.gm:.0f} Gm" if plan.gm >= 10 else f"{plan.gm:.1f} Gm")
    text = " · ".join(parts)
    return text if plan.known else text + " (some distances guessed)"
