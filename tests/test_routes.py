"""The hauling route planner: place matching,
distances, travel time, the solver, and the board's Plan view.

UEX fixtures in samples/uex/routes are trimmed real answers (December 2026). No test
touches the network.
"""

from __future__ import annotations

import functools
import itertools
import json
import random
import time
from pathlib import Path

import pytest

from dudecmd.contracts.gamedata import GameData
from dudecmd.contracts.model import Contract, ContractStore
from dudecmd.market import api
from dudecmd.market.cache import Cache
from dudecmd.routes import distance, places, plan, solve, travel
from dudecmd.routes.places import Body, PlaceIndex, Spot, codes, core

SAMPLES = Path(__file__).parent / "samples" / "uex" / "routes"
FILES = {
    "terminals": "terminals.json",
    "space_stations": "space_stations.json",
    "cities": "cities.json",
    "outposts": "outposts.json",
    "poi": "poi.json",
    "orbits": "orbits.json",
    "moons": "moons.json",
    "jump_points": "jump_points.json",
    "orbits_distances?id_star_system=68": "orbits_distances_68.json",
    "orbits_distances?id_star_system=64": "orbits_distances_64.json",
    "orbits_distances?id_star_system=55": "orbits_distances_55.json",
    "terminals_distances?id_terminal_origin=1&id_terminal_destination=2": (
        "terminals_distances_1_2.json"
    ),
    "terminals_distances?id_terminal_origin=6&id_terminal_destination=12": (
        "terminals_distances_6_12.json"
    ),
    "terminals_distances?id_terminal_origin=6&id_terminal_destination=13": (
        "terminals_distances_6_13.json"
    ),
}
# What global.ini says (place -> system), with the longer names that say where a place is.
GAME_PLACES = {
    "Port Tressler": "stanton",
    "Everus Harbor": "stanton",
    "Seraphim Station": "stanton",
    "Baijini Point": "stanton",
    "Area18": "stanton",
    "Lorville": "stanton",
    "New Babbage": "stanton",
    "HDMS-Oparei": "stanton",
    "HDMS-Edmond": "stanton",
    "ArcCorp Mining Area 045": "stanton",
    "HDPC-Cassillo": "stanton",
    "HDPC-Cassillo on Hurston": "stanton",
    "Ruin Station": "pyro",
    "Checkmate": "pyro",
    "Pyro Gateway": "stanton",
    "Stanton Gateway": "pyro",
    "Feo Canyon Depot": "pyro",
    "Levski": "nyx",
    "Orison": "stanton",
    "Crusader": "stanton",
}


def _rows(name: str) -> list:
    return json.loads((SAMPLES / name).read_text("utf-8"))["data"]


@functools.lru_cache(maxsize=1)
def _index() -> PlaceIndex:
    rows = {r: _rows(FILES[r]) for r in places.RESOURCES}
    return PlaceIndex.from_rows(rows, GAME_PLACES)


class FakeUex:
    def __init__(self) -> None:
        self.urls: list[str] = []
        self.down = False

    def __call__(self, url: str, headers: dict):
        self.urls.append(url)
        if self.down:
            raise OSError("no network")
        name = FILES.get(url.removeprefix(api.BASE))
        if name is None:
            return 404, {}, b'{"status":"not_found"}'
        return 200, {"Cache-Control": "public, max-age=86400"}, (SAMPLES / name).read_bytes()


@pytest.fixture
def uex(tmp_path):
    fake = FakeUex()
    now = [1000.0]
    client = api.UexClient(
        fetch=fake, clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s)
    )
    return fake, Cache(client, tmp_path / "market.sqlite")


def _game() -> GameData:
    g = GameData.empty()
    g.places = dict(GAME_PLACES)
    return g


# -- R0: places --
def test_board_names_match_uex_places_exactly_whatever_the_spacing():
    idx = _index()
    a18 = idx.match("Area18", "stanton")
    assert (a18.how, a18.uex.name, a18.kind, a18.orbit) == ("exact", "Area 18", "city", 4)
    pt = idx.match("Port Tressler", "stanton")
    assert (pt.kind, pt.uex.orbit_name, pt.terminal > 0) == ("station", "MicroTech", True)
    assert idx.match("port tressler").uex is pt.uex  # case and system don't matter


def test_gateways_are_told_apart_by_system():
    idx = _index()
    here = idx.match("Pyro Gateway", "stanton")
    there = idx.match("Pyro Gateway", "nyx")
    assert here.kind == there.kind == "gateway"
    assert here.uex.system == "Stanton" and there.uex.system == "Nyx"
    assert here.orbit == 360 and there.orbit == 396


def test_fuzzy_matching_never_crosses_a_number_or_code():
    rows = {
        "space_stations": [
            {"id": 1, "name": "PYAM-FARSTAT-2-3", "star_system_name": "Pyro", "id_orbit": 9},
        ],
        "outposts": [
            {
                "id": 2,
                "name": "Covalex Distribution Centre S1DC06",
                "star_system_name": "Stanton",
                "id_orbit": 116,
            },
            {
                "id": 3,
                "name": "Greycat Stanton IV Production Complex-A",
                "star_system_name": "Stanton",
                "id_orbit": 190,
            },
        ],
    }
    idx = PlaceIndex.from_rows(rows)
    assert idx.match("PYAM-FARSTAT-2-0", "pyro").how == "none"
    near = idx.match("Covalex Distribution Center S1DC06", "stanton")
    assert (near.how, near.uex.id) == ("fuzzy", 2)  # Center and Centre
    assert idx.match("Covalex Distribution Center S1DC11", "stanton").uex is None
    assert idx.match("Greycat Stanton I Production Complex-B", "stanton").uex is None
    assert codes("Complex-B S1DC06 Pyro IV") == ("b", "iv", "s1dc06")


def test_longer_mission_names_find_the_place_inside():
    idx = _index()
    assert core("the clinic inside Checkmate at the L4 Lagrange of Pyro II") == "Checkmate"
    assert core("Ruin Station Habs") == "Ruin Station"
    assert core("Cafe Musain in Levski") == "Levski"
    assert core("Grim HEX within Yela's asteroid belt") == "Grim HEX"
    hit = idx.match("Hangar 13 inside Ruin Station above Pyro VI", "pyro")
    assert (hit.how, hit.uex.name) == ("exact", "Ruin Station")
    prefixed = idx.match("Ambitious Dream Station at Crusader's L1 Lagrange point", "stanton")
    assert prefixed.uex.name == "CRU-L1 Ambitious Dream Station"


def test_places_uex_doesnt_list_get_a_spot_from_the_games_own_names():
    idx = _index()
    cas = idx.match("HDPC-Cassillo", "stanton")  # seen on a real board, and not on UEX
    assert (cas.how, cas.uex, cas.orbit) == ("tree", None, 116)  # Hurston
    assert idx.locate(Body("Pyro II", 4), "pyro") == (392, "")  # Monox L4
    assert idx.locate(Body("Crusader", 1), "stanton") == (331, "")
    assert idx.locate(Body("Wala"), "stanton") == (4, "Wala")
    assert idx.locate(Body("Pyro 5d"), "pyro") == (244, "Fairo")  # through the aliases
    lost = idx.match("Nowhere In Particular", "stanton")
    assert (lost.how, lost.orbit, lost.system) == ("none", 0, "stanton")


def test_bodies_come_from_every_wording_the_game_uses():
    b = places.bodies(
        [
            "HDPC-Cassillo on Hurston",
            "Gaslight at the L2 Lagrange of Pyro V",
            "Green Glade Station at Hurston's L1 Lagrange point",
            "Covalex Station Gundo around Daymar",
            "Grim HEX within Yela's asteroid belt",
        ]
    )
    assert b["hdpccassillo"] == Body("Hurston")
    assert b["gaslight"] == Body("Pyro V", 2)
    assert b["greengladestation"] == Body("Hurston", 1)
    assert b["covalexstationgundo"] == Body("Daymar")
    assert b["grimhex"] == Body("Yela")


def test_index_loads_from_the_cache_and_fetches_only_when_allowed(uex):
    fake, cache = uex
    assert places.load_index(cache).places == []  # no calls allowed, nothing stored
    assert fake.urls == []
    idx = places.load_index(cache, GAME_PLACES, calls=len(places.RESOURCES))
    assert len(fake.urls) == len(places.RESOURCES) and idx.places
    assert places.missing_lists(cache) == []
    again = places.load_index(cache, GAME_PLACES, calls=10)
    assert len(fake.urls) == len(places.RESOURCES)  # kept: no second call
    assert [p.name for p in again.places] == [p.name for p in idx.places]


# -- R0: distances --
def _net(uex, spots):
    fake, cache = uex
    idx = places.load_index(cache, GAME_PLACES, calls=len(places.RESOURCES))
    return distance.load_network(cache, spots, idx, calls=50), idx


def test_orbit_distances_take_the_latest_measurement():
    net = distance.Network()
    net.add_orbits(
        [
            {
                "id": 1,
                "id_star_system_origin": 68,
                "id_star_system_destination": 68,
                "id_orbit_origin": 4,
                "id_orbit_destination": 59,
                "distance": "40",
                "date_modified": 100,
            },
            {
                "id": 2,
                "id_star_system_origin": 68,
                "id_star_system_destination": 68,
                "id_orbit_origin": 59,
                "id_orbit_destination": 4,
                "distance": "42",
                "date_modified": 200,
            },
            {
                "id": 3,
                "id_star_system_origin": 68,
                "id_star_system_destination": 64,
                "id_orbit_origin": 4,
                "id_orbit_destination": 245,
                "distance": "90",
            },
        ]
    )
    assert net.orbits(4, 59) == net.orbits(59, 4) == 42.0
    assert net.orbits(4, 245) is None  # between systems: through the gateways instead


def test_hops_inside_a_system_and_through_a_gateway(uex):
    idx = _index()
    spots = [idx.match(p, s) for p, s in GAME_PLACES.items()]
    (net, missing), _idx = _net(uex, spots)
    assert missing == 0
    pt, everus, lorville = (
        idx.match(n, "stanton") for n in ("Port Tressler", "Everus Harbor", "Lorville")
    )
    hop = net.hop(pt, everus)
    assert hop.known and hop.jumps == 0 and hop.gm == net.orbits(190, 116) > 1
    local = net.hop(everus, lorville)  # both around Hurston, no moon: no quantum
    assert local.known and local.gm == 0.0 and not local.same_place
    ruin = idx.match("Ruin Station", "pyro")
    far = net.hop(pt, ruin)
    assert (far.jumps, far.via, far.known) == (1, ("Pyro Gateway",), True)
    assert far.legs == (net.orbits(190, 360), net.orbits(398, 245))
    assert net.hop(pt, pt).same_place


def test_same_orbit_places_use_terminal_distances_when_uex_has_them(uex):
    idx = _index()
    mine, a18 = idx.match("ArcCorp Mining Area 045", "stanton"), idx.match("Area18", "stanton")
    assert mine.moon == "Wala" and a18.moon == "" and mine.orbit == a18.orbit == 4
    asks = distance.wanted([mine, a18], idx)
    assert ("terminals_distances", {"id_terminal_origin": 6, "id_terminal_destination": 12}) in asks
    (net, missing), _ = _net(uex, [mine, a18])
    assert missing == 0
    guess = net.hop(mine, a18)  # UEX answered with nothing for this pair
    assert (guess.gm, guess.known) == (distance.LOCAL_GM, False)
    net.add_terminals(12, 6, 0.4)
    assert net.hop(a18, mine).legs == (0.4,) and net.hop(a18, mine).known


def test_offline_the_tree_still_orders_places(uex):
    fake, cache = uex
    fake.down = True
    idx = PlaceIndex()
    a, b = Spot("Here", "stanton"), Spot("There", "pyro")
    net, missing = distance.load_network(cache, [a, b], idx, calls=5)
    assert missing >= 1
    hop = net.hop(a, b)
    assert not hop.known and hop.jumps == 1 and hop.gm == distance.GATE_GM
    near = net.hop(a, Spot("Elsewhere", "stanton"))
    assert near.gm == distance.SYSTEM_GM < hop.gm


def test_distances_are_fetched_once_and_kept(uex):
    fake, cache = uex
    idx = _index()
    spots = [idx.match("Port Tressler", "stanton"), idx.match("Ruin Station", "pyro")]
    _net(uex, spots)
    calls = len(fake.urls)
    assert any("orbits_distances?id_star_system=68" in u for u in fake.urls)
    assert any("orbits_distances?id_star_system=64" in u for u in fake.urls)
    _net(uex, spots)
    assert len(fake.urls) == calls


# -- R1: travel time --
def test_the_drive_model_matches_the_wikis_figures():
    d = travel.table().drive("Huracan")
    assert round(d.t1, 1) == 10.6 and round(d.t2, 1) == 23.2  # Guide: Quantum travel 4.10
    assert round(d.accel_distance / travel.GM, 1) == 4.8
    times = [d.quantum_s(g) for g in (0.1, 1, 4, 9.6, 9.7, 20, 60)]
    assert times == sorted(times) and times[0] > 0
    full = 2 * d.accel_time + (20 * travel.GM - 2 * d.accel_distance) / d.top_speed
    assert d.quantum_s(20) == pytest.approx(full)
    edge = 2 * d.accel_distance / travel.GM  # just short of and just past top speed
    assert d.quantum_s(edge - 1e-6) == pytest.approx(d.quantum_s(edge), abs=0.01)
    assert travel.table().drive("nonsense").name == travel.table().default


def test_hop_times_follow_how_a_run_is_flown():
    t = travel.table()
    d, times = t.drive(None), t.times
    station = Spot("Everus Harbor", "stanton", None, "exact", 116, "", "station")
    city = Spot("Lorville", "stanton", None, "exact", 116, "", "city")
    outpost = Spot("HDPC-Cassillo", "stanton", None, "tree", 116, "", "outpost")
    moon = Spot("Moon Base", "stanton", None, "exact", 116, "Aberdeen", "outpost")
    far = Spot("Port Tressler", "stanton", None, "exact", 190, "", "station")
    same = distance.Hop((), True, same_place=True)
    assert travel.hop_s(same, d, times, city, city) == 0
    # On one planet: off one pad and onto the next, no climb out of the atmosphere.
    across = travel.hop_s(distance.Hop((0.0,), True), d, times, city, outpost)
    assert across == times.dock_s("city") + times.dock_s("outpost") + times.surface
    # From a station down to its own planet: the descent, but no long jump.
    down = travel.hop_s(distance.Hop((0.0,), True), d, times, station, city)
    assert down == 60 + 150 + times.climb["planet"] + times.orbital
    # Off the planet to its moon: up and out, a jump, and down the moon's shorter way.
    away = travel.hop_s(distance.Hop((0.6,), False), d, times, outpost, moon)
    assert away == pytest.approx(
        45
        + 45
        + times.climb["planet"]
        + times.climb["moon"]
        + d.quantum_s(0.6)
        + d.spool
        + times.quantum
    )
    jump = travel.hop_s(distance.Hop((5.0, 7.0), True, 1), d, times, station, far)
    assert jump == pytest.approx(
        120 + d.quantum_s(5) + d.quantum_s(7) + 2 * (d.spool + times.quantum) + times.jump
    )
    # Staying on the planet always beats leaving it and coming back.
    leave = travel.hop_s(distance.Hop((38.0,), True), d, times, city, far)
    back = travel.hop_s(distance.Hop((38.0,), True), d, times, far, outpost)
    assert across < leave + back
    assert travel.about(30) == "about 1 min" and travel.about(17.6 * 60) == "about 18 min"
    assert travel.about(85 * 60) == "about 1 h 25 min" and travel.short(120 * 60) == "2 h"


# -- R2: the solver --
def _random_problem(n: int, seed: int, cap: int | None = None, pairs: bool = True):
    r = random.Random(seed)
    pts = [(r.random() * 100, r.random() * 100) for _ in range(n)]
    cost = [
        [round(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 * 10) for b in pts] for a in pts
    ]
    before: list[tuple[int, ...]] = [()] * n
    delta = [0] * n
    if pairs:
        order = list(range(n))
        r.shuffle(order)
        for i in range(0, n - 1, 2):
            a, b = order[i], order[i + 1]
            before[b] = (*before[b], a)
            scu = r.randint(1, 30)
            delta[a] += scu
            delta[b] -= scu
    start = [r.randint(0, 300) for _ in range(n)]
    return solve.Problem(cost, start, before, delta, cap)


def _brute(p: solve.Problem):
    best = None
    for perm in itertools.permutations(range(p.n)):
        order = list(perm)
        if not solve.valid(p, order):
            continue
        if p.capacity is not None and solve.peak_of(p, order) > p.capacity:
            continue
        key = solve.cost_of(p, order)
        best = key if best is None else min(best, key)
    return best


@pytest.mark.parametrize("seed", range(12))
def test_exact_solver_finds_the_best_valid_order(seed):
    p = _random_problem(6 + seed % 2, seed, cap=40 if seed % 3 else None)
    want = _brute(p)
    got = solve.solve(p)
    if want is None:  # nothing fits the hold: the least-overfull order
        assert got.over > 0 and solve.valid(p, got.order)
        return
    assert got.exact and got.cost == want == solve.cost_of(p, got.order)
    assert solve.valid(p, got.order) and got.over == 0
    if p.capacity is not None:
        assert solve.peak_of(p, got.order) <= p.capacity


def test_capacity_changes_the_order_and_says_when_nothing_fits():
    # Two pickups (0, 1) and their drops (2, 3). Cheapest is both pickups first, but the
    # hold only takes one load at a time.
    cost = [[0, 1, 50, 50], [1, 0, 50, 50], [50, 50, 0, 1], [50, 50, 1, 0]]
    p = solve.Problem(cost, [0, 0, 0, 0], [(), (), (0,), (1,)], [30, 30, -30, -30])
    free = solve.solve(p)
    assert free.peak == 60 and free.order[:2] in ([0, 1], [1, 0])
    tight = solve.solve(solve.Problem(p.cost, p.start, p.before, p.delta, 40))
    assert tight.peak == 30 and tight.over == 0
    assert solve.valid(p, tight.order) and tight.cost > free.cost
    small = solve.solve(solve.Problem(p.cost, p.start, p.before, p.delta, 20))
    assert small.over == 10 and small.peak == 30  # the least it can carry at once


def test_the_same_board_always_gives_the_same_order():
    for n in (5, 9, 14, 18, 24):
        p = _random_problem(n, n)
        runs = [solve.solve(p).order for _ in range(3)]
        assert runs[0] == runs[1] == runs[2]
    flat = solve.Problem([[0, 5, 5], [5, 0, 5], [5, 5, 0]], [0, 0, 0], [(), (), ()], [0, 0, 0])
    assert solve.solve(flat).order == [0, 1, 2]  # all equal: the fixed order wins


def test_pinned_stops_stay_put_and_impossible_pins_are_dropped():
    p = _random_problem(8, 3, pairs=False)
    pinned = solve.solve(solve.Problem(p.cost, p.start, p.before, p.delta, None, {0: 5, 4: 2}))
    assert pinned.order[0] == 5 and pinned.order[4] == 2 and not pinned.pins_dropped
    chain = solve.Problem(
        p.cost, p.start, [(), (0,), (), (), (), (), (), ()], p.delta, None, {0: 1}
    )
    out = solve.solve(chain)  # 1's pickup is 0: 1 can't go first
    assert out.pins_dropped and solve.valid(chain, out.order)


def test_big_boards_use_the_local_search_and_keep_every_rule():
    p = _random_problem(24, 7, cap=60)
    sol = solve.solve(p)
    assert not sol.exact and sorted(sol.order) == list(range(24))
    assert solve.valid(p, sol.order) and sol.over == 0
    pinned = solve.solve(solve.Problem(p.cost, p.start, p.before, p.delta, 60, {3: sol.order[3]}))
    assert pinned.order[3] == sol.order[3]
    # On a board the exact solver can do, the search lands close to the best.
    small = _random_problem(12, 1)
    exact = solve.solve(small).cost
    assert solve._heuristic(small, {}).cost <= exact * 1.1


def test_fifteen_stops_solve_well_under_a_second():
    for pairs in (True, False):  # no pickups known is the hardest for the exact solver
        p = _random_problem(solve.EXACT_MAX, 99, pairs=pairs)
        t = time.perf_counter()
        sol = solve.solve(p)
        assert sol.exact and time.perf_counter() - t < 1.0
    t = time.perf_counter()
    solve.solve(_random_problem(30, 5))
    assert time.perf_counter() - t < 3.0


# -- R2: the board's contracts as a plan --
def _contract(cid: str, legs, accepted: str = "", title: str = "") -> Contract:
    c = Contract(cid, title=title or f"Hauling | Haul | {cid}", accepted_at=accepted or cid)
    for cargo, scu, frm, to in legs:
        lg = c.add_leg()
        lg.put("cargo", cargo)
        if scu is not None:
            lg.put("scu", scu)
        lg.put("pickup", frm)
        lg.put("dropoff", to)
    return c


def _board():
    return [
        _contract("a", [("Waste", 12, "Port Tressler", "Lorville")]),
        _contract(
            "b",
            [
                ("Stims", 8, "Everus Harbor", "Area18"),
                ("Stims", 4, "Everus Harbor", "Baijini Point"),
            ],
        ),
        _contract("c", [("Agricium", 20, "Seraphim Station", "Port Tressler")]),
    ]


def _plan(uex, contracts, **kw):
    idx = _index()
    spots = [idx.match(p, GAME_PLACES.get(p, "")) for p in GAME_PLACES]
    (net, _m), _ = _net(uex, spots)
    return plan.make_plan(contracts, game=_game(), index=idx, net=net, **kw)


def test_a_plan_visits_each_place_once_pickups_first(uex):
    p = _plan(uex, _board(), start="Lorville")
    order = [s.place for s in p.stops]
    assert sorted(order) == sorted(
        [
            "Port Tressler",
            "Lorville",
            "Everus Harbor",
            "Area18",
            "Baijini Point",
            "Seraphim Station",
        ]
    )
    for frm, to in (
        ("Port Tressler", "Lorville"),
        ("Everus Harbor", "Area18"),
        ("Seraphim Station", "Port Tressler"),
    ):
        assert order.index(frm) < order.index(to)
    assert p.known and p.total_s > 0 and plan.total_text(p).startswith("about ")
    assert p.stops[0].hop is not None  # from Start From
    tressler = p.stops[order.index("Port Tressler")]
    assert [s.cargo for s in tressler.drops] == ["Agricium"]
    assert [s.cargo for s in tressler.picks] == ["Waste"]
    assert p.places == order


def test_each_planet_is_flown_once_not_back_and_forth(uex):
    """Stops around one planet (its stations, city, and outposts) are done together, the
    way a hauler flies it: climbing out of Hurston's atmosphere three times to save a few
    Gm of quantum travel is never the faster run."""
    board = [*_board(), _contract("d", [("Waste", 6, "", "HDPC-Cassillo")])]
    for start in ("", "Lorville", "Ruin Station", "Area18"):
        p = _plan(uex, board, start=start)
        bodies = [_index().match(s.place, GAME_PLACES[s.place]).orbit for s in p.stops]
        runs = [k for k, _g in itertools.groupby(bodies)]
        home = _index().match(start, GAME_PLACES[start]).orbit if start else None
        if runs and runs[0] == home:
            # Starting on Hurston, pick up there before leaving: the Waste for Lorville
            # still has to come from Port Tressler, so coming back is the only way.
            runs = runs[1:]
        assert len(runs) == len(set(runs)), (start, [s.place for s in p.stops])


def test_planets_moons_and_lagrange_points_can_be_a_start():
    idx = _index()
    cru = idx.match("Crusader", "stanton")
    assert (cru.how, cru.orbit, cru.kind) == ("body", 59, "orbit")
    daymar = idx.match("Daymar")  # no system given: found anyway
    assert (daymar.how, daymar.orbit, daymar.moon, daymar.system) == (
        "body",
        59,
        "Daymar",
        "stanton",
    )
    assert idx.match("ARC-L4", "stanton").orbit == 329  # no station of its own here
    names = places.body_names(idx)
    assert {"Crusader", "Daymar", "ARC-L1", "Monox"} <= set(names)
    assert not any("Gateway" in n or "(Star)" in n for n in names)


def test_start_from_turns_the_run_around_where_you_are(uex):
    """Drops all over Stanton: the run begins on the start's own planet when it has a
    stop there, and sweeps the rest from there."""
    drops = [
        "Port Tressler",
        "Lorville",
        "Area18",
        "Seraphim Station",
        "HDMS-Edmond",
        "Baijini Point",
    ]
    board = [_contract(c, [("Waste", 8, "", to)]) for c, to in zip("abcdef", drops, strict=True)]
    idx = _index()
    orders = set()
    for start in ("Crusader", "Orison", "New Babbage", "Lorville", "Area18", "Daymar"):
        p = _plan(uex, board, start=start)
        first = idx.match(p.stops[0].place, GAME_PLACES[p.stops[0].place])
        assert first.orbit == idx.match(start, GAME_PLACES.get(start, "")).orbit, start
        bodies = [idx.match(s.place, GAME_PLACES[s.place]).orbit for s in p.stops]
        runs = [k for k, _g in itertools.groupby(bodies)]
        assert len(runs) == len(set(runs)), (start, p.places)
        orders.add(tuple(p.places))
    assert len(orders) >= 4  # the start really changes the run


def test_plans_are_the_same_whatever_order_the_contracts_come_in(uex):
    one = _plan(uex, _board(), start="Lorville")
    two = _plan(uex, list(reversed(_board())), start="Lorville")
    assert one.places == two.places and one.total_s == two.total_s


def test_capacity_is_respected_and_too_much_cargo_is_explained(uex):
    p = _plan(uex, _board(), capacity=20)
    load = 0
    for s in p.stops:
        assert s.load <= 20
        load = s.load
    assert load == 0 and not p.warnings
    full = _plan(uex, _board(), capacity=10)
    assert full.over > 0 and full.warnings[0].startswith("⚠ Too much cargo: ")
    assert "your ship holds 10" in full.warnings[0]


def test_places_that_feed_each_other_get_two_visits(uex):
    loop = [
        _contract("x", [("Waste", 5, "Port Tressler", "Everus Harbor")]),
        _contract("y", [("Stims", 5, "Everus Harbor", "Port Tressler")]),
    ]
    p = _plan(uex, loop)
    assert len(p.stops) == 3 and len(p.places) == 2
    first, *_rest, last = p.stops
    assert first.place == last.place and first.role == "pickup" and last.role == "dropoff"


def test_unknown_pickups_and_places_are_said_plainly(uex):
    board = [
        _contract("a", [("Waste", 12, "", "Lorville")]),
        _contract("b", [("Waste", None, "Port Tressler", "Somewhere Unmapped")]),
    ]
    p = _plan(uex, board, capacity=30)
    text = " ".join(p.notes)
    assert "Somewhere Unmapped" in text
    assert "1 drop-off with no pickup logged" in text and "SCU isn't logged" in text
    assert not p.known  # the unmapped place's hops are guesses


def test_live_location_wins_over_start_from(uex):
    p = _plan(uex, _board(), start="Lorville", here="Ruin Station")
    assert p.start == "Ruin Station" and p.stops[0].hop.jumps == 1


def test_finished_legs_and_ended_contracts_drop_out(uex):
    board = _board()
    board[0].legs[0].done = True
    p = _plan(uex, board)
    assert "Lorville" not in p.places


def test_pin_positions_follow_the_stops_view():
    from dudecmd.contracts.board import by_stop, move_stop, pin_positions, use_order

    board = _board()
    stops = by_stop(board)
    order = move_stop([], stops, "Area18", 0)
    assert pin_positions(board, order, ["Area18"]) == {"Area18": 0}
    assert use_order(["Old Place", "Area18"], ["Lorville", "Area18"]) == [
        "Lorville",
        "Area18",
        "Old Place",
    ]


def test_pins_are_kept_by_the_plan(uex):
    p = _plan(uex, _board(), pinned={"Everus Harbor": 3})
    assert p.stops[3].place == "Everus Harbor" and p.stops[3].pinned and not p.warnings
    # Area18's cargo comes from Everus Harbor: it can't be first, and the plan says so.
    bad = _plan(uex, _board(), pinned={"Area18": 0})
    assert bad.stops[0].place != "Area18" and "can't stay there" in bad.warnings[0]


def test_store_keeps_pins(tmp_path):
    store = ContractStore(tmp_path / "contracts.json")
    store.pinned = ["Area18"]
    store.save()
    assert ContractStore(tmp_path / "contracts.json").pinned == ["Area18"]
    store.clear()
    assert store.pinned == []


# -- R3: the board's Plan view --
from test_ui import qapp, service  # noqa: E402, F401
from test_voice import index  # noqa: E402, F401


@pytest.fixture
def board(service, qapp, uex):  # noqa: F811
    from dudecmd.ui.overlays.contracts import ContractBoard
    from dudecmd.ui.overlays.route_data import RouteData

    fake, cache = uex
    idx = places.load_index(cache, GAME_PLACES, calls=len(places.RESOURCES))
    distance.load_network(cache, [idx.match(p, s) for p, s in GAME_PLACES.items()], idx, calls=50)
    fake.down = True  # everything's stored: the view must not need the network
    data = RouteData(service, cache=cache)
    store = ContractStore(Path(cache.path).with_name("contracts.json"))
    for c in _board():
        store.active[c.id] = c
    b = ContractBoard(service, store, game=_game, route_data=data)
    b.start_editing(keys=False)
    return b, store, fake


def _texts(b) -> str:
    from PySide6.QtWidgets import QLabel

    return " | ".join(w.text() for w in b.scroll.widget().findChildren(QLabel))


def test_plan_view_shows_numbered_stops_times_and_a_total(board):
    b, store, fake = board
    b.set_view("plan")
    text = _texts(b)
    assert "PICK UP" in text and "DROP OFF" in text and "about " in text
    assert "Huracan drive" in text
    assert b.plan is not None and len(b.plan.stops) == 6
    for i, s in enumerate(b.plan.stops, 1):
        assert f"<b>{i}</b>" in text and s.place in text
    assert not b.route_data.busy and fake.urls.count(fake.urls[-1]) >= 1
    again = b.plan.places
    b.refresh()
    assert b.plan.places == again  # the same every time


def test_use_this_order_reorders_the_board(board):
    from PySide6.QtWidgets import QPushButton

    b, store, _ = board
    b.set_view("plan")
    use = next(
        w for w in b.scroll.widget().findChildren(QPushButton) if w.text() == "Use This Order"
    )
    assert use.objectName() == "primary" and use.isEnabled()
    planned = b.plan.places
    use.click()
    assert store.stop_order[: len(planned)] == planned and store.pinned == []
    b.set_view("stop")
    assert [s.place for s in b._stops] == planned
    b.set_view("plan")
    use = next(
        w for w in b.scroll.widget().findChildren(QPushButton) if w.text() == "Use This Order"
    )
    assert not use.isEnabled()  # already the board's order


def test_a_dragged_stop_is_pinned_until_unpinned(board):
    from PySide6.QtWidgets import QPushButton

    b, store, _ = board
    b.set_view("stop")
    b.move_to("Everus Harbor", 4)  # put it fourth (counted before it's taken out)
    assert store.pinned == ["Everus Harbor"]
    at = [s.place for s in b._stops].index("Everus Harbor")
    b.set_view("plan")
    assert b.plan.stops[at].place == "Everus Harbor" and b.plan.stops[at].pinned
    unpin = next(
        w for w in b.scroll.widget().findChildren(QPushButton) if w.text() == "Unpin Moved Stops"
    )
    unpin.click()
    assert store.pinned == []


def test_start_from_capacity_and_drive_change_the_plan(board, qapp):  # noqa: F811
    b, store, _ = board
    b.set_view("plan")
    before = b.plan.total_s
    b.set_start("Ruin Station")
    qapp.processEvents()
    assert b.route_cfg["start"] == "Ruin Station" and b.plan.start == "Ruin Station"
    assert b.plan.jumps >= 1 and b.plan.total_s > before
    b.set_route("capacity", 10)
    qapp.processEvents()
    assert b.plan.over > 0 and "Too much cargo" in _texts(b)
    b.set_route("drive", "Atlas")
    qapp.processEvents()
    assert b.plan.drive == "Atlas" and "Atlas drive" in _texts(b)
    from PySide6.QtWidgets import QComboBox

    start = b.scroll.widget().findChild(QComboBox, "planStart")
    assert start.isEnabled() and start.currentText() == "Ruin Station"
    assert start.findText("Area18") >= 0 and start.findText("Crusader") >= 0
    assert start.findText("Daymar") >= 0  # planets and moons, not only places
    assert start.findText("Area18") < start.findText("Aberdeen")  # the board's own first


def test_live_location_takes_over_start_from(board):
    from PySide6.QtWidgets import QComboBox

    b, _store, _ = board
    b.set_view("plan")
    b.set_here("Ruin Station")
    start = b.scroll.widget().findChild(QComboBox, "planStart")
    assert not start.isEnabled() and start.currentText() == "Ruin Station"
    assert b.plan.start == "Ruin Station"
    b.set_here(None)
    assert b.scroll.widget().findChild(QComboBox, "planStart").isEnabled()


def test_plan_view_text_follows_the_writing_rules(board):
    b, _store, _ = board
    b.set_route("capacity", 10)
    b.set_view("plan")
    text = _texts(b)
    assert "—" not in text and "!" not in text
    from PySide6.QtWidgets import QPushButton

    for w in b.scroll.widget().findChildren(QPushButton):
        if w.text():
            assert w.text() == w.text().title()
            assert not w.text().endswith("…")
