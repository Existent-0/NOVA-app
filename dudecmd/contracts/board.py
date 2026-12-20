"""From the game log to the board, and the board's views (spec 7.2, 7.5).

`from_log` folds what the log reader knows into the store. The views answer "what do I
do where?" (Stops), "what goes from where to where?" (Routes), "what's in each
contract?" (Contracts) and "how much of each cargo?" (Cargo). They're plain data, so
the overlay only draws.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from dudecmd.contracts.gamedata import Found, GameData, find, read_objective
from dudecmd.contracts.model import Contract, ContractStore

OUTCOMES = (("abandon", "abandoned"), ("fail", "failed"))


def _status(outcome: str) -> str:
    low = outcome.lower()
    return next((s for word, s in OUTCOMES if word in low), "complete")


def from_log(
    store: ContractStore, logged, game: GameData, *, revive: bool = False
) -> Contract | None:
    """Add or update a contract from the log reader's Contract. Returns the store's one.
    `revive`: the game named it after the player came back, so one cleared for being
    away is held after all."""
    cid = logged.mission_id
    c = store.get(cid)
    if c is not None and c.status in ("away", "gone") and revive and logged.outcome is None:
        store.revive(c)  # taken off as not held, but the game still names it
    if c is not None and c.status != "active":
        return c  # ended, cleared or removed: the log only fills in its history
    if c is None:
        c = Contract(cid, accepted_at=logged.accepted.isoformat() if logged.accepted else "")
        store.active[cid] = c
    c.title = c.title or logged.title
    c.shared = c.shared or logged.shared
    c.tags = c.tags or list(logged.tags)
    c.template = c.template or getattr(logged, "template", "")
    for text in logged.objectives:
        if not _objective(c, text, game) and text not in c.objectives:
            c.objectives.append(text)  # not hauling: shown as it is
    _title_route(c, game)
    _drop_title_echoes(c)
    _merge_twins(c)
    _template_cargo(c, game)
    nyx_gateway(c, game)
    if logged.outcome is not None and c.status == "active":
        when = logged.ended.isoformat() if logged.ended else ""
        store.end(c, _status(logged.outcome), when)
    return c


NYX_GATEWAY = "Nyx Gateway"
# What a place reads as when the game didn't fill it in.
_PLACEHOLDER = re.compile(
    r"~mission\(|[\[\]<>{}%]|^\W*$|^(location|locationname|destination|unknown)$", re.I
)


def template_cargo(template: str, cargo) -> str:
    """The one cargo a hauling contract's own name gives away: "Stims" from
    HaulCargo_AToB_Processed_Stims_Stanton1_SmallGrade2. "" for a mixed load, or a name
    with no cargo the game knows, word for word."""
    if "haul" not in template.lower():
        return ""
    words = template.split("_")
    if any(w.lower() == "mixed" for w in words):
        return ""
    known = {_flat(n): n for n in sorted(cargo)}
    found = {known[_flat(w)] for w in words if _flat(w) in known}
    return found.pop() if len(found) == 1 else ""


def _flat(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _template_cargo(c: Contract, game: GameData) -> None:
    """Stops whose cargo the log never said get the contract name's cargo, as a guess."""
    name = template_cargo(c.template, game.cargo)
    if not name:
        return
    for lg in c.legs:
        if lg.sureness("cargo") == "unknown":
            lg.put("cargo", name, "guess", "title")


def _title_only(leg) -> bool:
    """A stop that only has what the title said (and the contract name's cargo guess):
    nothing from the log."""
    return (
        (not leg.cargo or leg.source.get("cargo") == "title")
        and leg.scu is None
        and all(src == "title" for src in (leg.source or {}).values())
    )


# "Sunset Mesa on Pyro II" is "Sunset Mesa": the game names a place both ways, in titles,
# objectives and mobiGlas pages alike.
_PLACE_TAIL = re.compile(r"\s+(?:on|above|at|near|orbiting)\s+\S.*$", re.IGNORECASE)


def same_place(a: str, b: str) -> bool:
    if not a or not b:
        return False
    la, lb = " ".join(a.lower().split()), " ".join(b.lower().split())
    return la == lb or _PLACE_TAIL.sub("", la) == _PLACE_TAIL.sub("", lb)


def _as_known(c: Contract, name: str) -> str:
    """A place as the contract already spells it, so one place is one stop."""
    frm, to = route_from_title(c.title)
    known = [x for lg in c.legs for x in (lg.pickup, lg.dropoff)] + [frm or "", to or ""]
    same = sorted({k for k in known if same_place(k, name)}, key=len)
    return same[0] if same else name


def _merge_twins(c: Contract) -> None:
    """Two stops of one contract with the same cargo between the same places are one
    stop seen twice (once as "Sunset Mesa", once as "Sunset Mesa on Pyro II"): keep one,
    with everything either knew."""
    i = 0
    while i < len(c.legs):
        a = c.legs[i]
        for b in c.legs[i + 1 :]:
            if not (a.dropoff and same_place(a.dropoff, b.dropoff)):
                continue
            if a.cargo and b.cargo and a.cargo != b.cargo:
                continue
            if a.pickup and b.pickup and not same_place(a.pickup, b.pickup):
                continue
            for name in ("cargo", "scu", "pickup"):
                mine, theirs = getattr(a, name), getattr(b, name)
                better = a.sureness(name) != "sure" and b.sureness(name) == "sure"
                if theirs not in ("", None) and (mine in ("", None) or better):
                    a.put(name, theirs, b.sureness(name), b.source.get(name, "log"))
            if b.scu_done is not None:
                a.scu_done = max(a.scu_done or 0, b.scu_done)
            a.done = a.done or b.done
            c.legs.remove(b)
            break
        else:
            i += 1


def _drop_contradicted(c: Contract, seen: list) -> None:
    """The page lists every delivery with where to collect it. A stop with a delivery the
    page shows, but picked up somewhere the page doesn't say, was guessed wrong: drop it.
    Anything the player set by hand stays."""
    shown = [lg for lg in seen if lg in c.legs and lg.pickup]
    for lg in list(c.legs):
        if lg in seen or not lg.pickup or "hand" in lg.source.values():
            continue
        if any(
            s.cargo == lg.cargo
            and same_place(s.dropoff, lg.dropoff)
            and not same_place(s.pickup, lg.pickup)
            for s in shown
        ) and not any(same_place(s.pickup, lg.pickup) for s in shown):
            c.legs.remove(lg)


def _drop_title_echoes(c: Contract) -> None:
    """A title-only stop whose places a real stop already covers is the same stop seen
    twice (it showed as an extra line with "?" cargo): drop it."""
    real = [lg for lg in c.legs if not _title_only(lg)]
    for lg in [x for x in c.legs if _title_only(x)]:
        covered = any(
            all(
                not getattr(lg, k) or same_place(getattr(lg, k), getattr(r, k))
                for k in ("pickup", "dropoff")
            )
            for r in real
        )
        if covered:
            c.legs.remove(lg)


def route_from_title(title: str) -> tuple[str | None, str | None]:
    """The places in a hauling title's last part: "Gaslight > Ruin Station", "to Ruin
    Station", "from Port Tressler". None: the title doesn't say; "": it's left blank."""
    route = title.split("|")[-1].strip() if "|" in title else ""
    if ">" in route:
        a, b = route.split(">", 1)
        return a.strip(), b.strip()
    low = route.lower()
    if low.startswith("to ") or low == "to":
        return None, route[3:].strip()
    if low.startswith("from ") or low == "from":
        return route[5:].strip(), None
    return None, None


def _title_route(c: Contract, game: GameData) -> None:
    """Fill places the objectives didn't give from the title. Untracked and shared
    contracts log no objectives, but their titles often name the route."""
    frm, to = route_from_title(c.title)
    if frm is None and to is None:
        return
    if not c.legs:
        c.add_leg()
    many = len(c.legs) > 1  # the title doesn't say which leg: only a guess then
    for name, read in (("pickup", frm), ("dropoff", to)):
        if not read or _PLACEHOLDER.search(read):
            continue
        found = find(read, game.places)
        if found.sure != "sure":
            # The title is the game's own text: a place its list spells differently
            # ("MIC-L2 Long Forest Station") is still that place, not the nearest name.
            found = Found(" ".join(read.split()), "sure")
        sure = "guess" if many else found.sure
        for leg in c.legs:
            if not getattr(leg, name):
                leg.put(name, found.name, sure, "title")


def nyx_gateway(c: Contract, game: GameData) -> None:
    """A game bug on Red Wind hauling in Pyro: a destination that shows the same station
    as the pickup, or a placeholder, is really Nyx Gateway. Marked as a guess, so the
    board shows ~Nyx Gateway; anything the player set stays."""
    places = [p for lg in c.legs for p in (lg.pickup, lg.dropoff) if p]
    frm, to = route_from_title(c.title)
    places += [p for p in (frm, to) if p]
    in_pyro = any(game.places.get(p) == "pyro" for p in places)
    if not (in_pyro or game.is_red_wind(c.title)):
        return
    title_blank = to is not None and (not to or bool(_PLACEHOLDER.search(to)))
    title_twice = bool(frm and to and frm.lower() == to.lower())
    for leg in c.legs:
        if leg.source.get("dropoff") == "hand" or leg.dropoff == NYX_GATEWAY:
            continue
        twice = bool(leg.dropoff) and leg.dropoff == leg.pickup
        unreadable = bool(leg.dropoff) and (
            leg.sure.get("dropoff") == "unknown" or bool(_PLACEHOLDER.search(leg.dropoff))
        )
        missing = not leg.dropoff and title_blank
        if twice or unreadable or missing or (title_twice and leg.dropoff == to):
            leg.dropoff = NYX_GATEWAY
            leg.sure["dropoff"] = "guess"
            leg.source["dropoff"] = "fix"


def _objective(c: Contract, text: str, game: GameData, *, literal: bool = False) -> bool:
    """A hauling objective onto the contract's stops. False: it isn't one. `literal`:
    read off the screen, so a place the game's list doesn't spell that way (it has no
    "CRU-L1 Ambitious Dream Station") is kept as read rather than guessed."""
    o = read_objective(text, game.patterns)
    if o is None:
        return False
    item = find(o.item, game.cargo) if o.item else None
    place = find(o.place, game.places) if o.place else None
    if literal and place is not None and place.sure != "sure":
        place = Found(_known_place(c, " ".join(o.place.split())), "sure")
    if place is not None:
        place = Found(_as_known(c, place.name), place.sure)
    cargo = item.name if item else ""
    where = "dropoff" if o.kind == "deliver" else "pickup"
    leg = None
    if cargo and place:
        leg = next(
            (
                lg
                for lg in c.legs
                if lg.cargo == cargo and same_place(getattr(lg, where), place.name)
            ),
            None,
        )
    if leg is None and cargo:  # the same cargo, the other end already known
        leg = next((lg for lg in c.legs if lg.cargo == cargo and not getattr(lg, where)), None)
    if leg is None:  # a stop made from the title alone, before the objective came
        here = place.name if place else ""
        leg = next(
            (
                lg
                for lg in c.legs
                if _title_only(lg)
                and (not getattr(lg, where) or same_place(getattr(lg, where), here))
            ),
            None,
        )
    if leg is None:
        leg = c.add_leg()
    if item:
        leg.put("cargo", item.name, item.sure)
    if place:
        leg.put(where, place.name, place.sure)
    if o.total is not None:
        leg.put("scu", o.total)
    if o.amount is not None:
        leg.scu_done = o.amount
        if o.total and o.amount >= o.total:
            leg.done = True
    return True


# -- views --
@dataclass
class Step:
    what: str  # pickup | dropoff
    cargo: str
    scu: int | None
    contract: str  # its title
    leg_id: str
    done: bool = False
    unsure: list[str] = field(default_factory=list)  # fields that aren't sure


@dataclass
class Stop:
    place: str  # "" when nobody knows yet
    steps: list[Step]

    @property
    def done(self) -> bool:
        return all(s.done for s in self.steps)


def by_stop(contracts: list[Contract], order: list[str] | None = None) -> list[Stop]:
    """Each place with what to pick up and drop off there. The player's own order first
    (places they dragged); then pickups before the drops they feed. Finished stops last."""
    stops: dict[str, Stop] = {}
    rank_of: dict[str, int] = {}
    for c in contracts:
        for lg in sorted(c.legs, key=lambda lg: lg.order):
            unsure = [f for f in ("cargo", "scu") if lg.sureness(f) != "sure"]
            for what, place in (("pickup", lg.pickup), ("dropoff", lg.dropoff)):
                if what == "pickup" and not place:
                    continue  # pickups aren't in the log; most legs never have one
                stop = stops.setdefault(place, Stop(place, []))
                rank = lg.order + (0 if what == "pickup" else 1000)
                rank_of[place] = min(rank_of.get(place, rank), rank)
                extra = [] if lg.sureness(what) == "sure" else [what]
                stop.steps.append(
                    Step(what, lg.cargo, lg.scu, c.title, lg.id, lg.done, unsure + extra)
                )
    mine = {p: i for i, p in enumerate(order or [])}
    return sorted(
        stops.values(),
        key=lambda s: (s.done, mine.get(s.place, len(mine)), rank_of[s.place]),
    )


@dataclass
class CargoLine:
    cargo: str  # "" when the game didn't say
    scu: int | None  # every leg's SCU added up; None when any is unknown
    froms: list[str]
    tos: list[str]
    leg_ids: list[str] = field(default_factory=list)
    guess: bool = False  # the cargo is a guess for some leg


def by_cargo(contracts: list[Contract]) -> list[CargoLine]:
    lines: dict[str, CargoLine] = {}
    for c in contracts:
        for lg in c.legs:
            if lg.done:
                continue
            line = lines.setdefault(lg.cargo, CargoLine(lg.cargo, 0, [], []))
            # One unknown leg makes the total unknown: a part never passes for the whole.
            line.scu = None if line.scu is None or lg.scu is None else line.scu + lg.scu
            line.leg_ids.append(lg.id)
            line.guess = line.guess or lg.sureness("cargo") == "guess"
            for place, into in ((lg.pickup, line.froms), (lg.dropoff, line.tos)):
                if place and place not in into:
                    into.append(place)
    return sorted(lines.values(), key=lambda line: (line.scu is None, -(line.scu or 0)))


@dataclass
class RouteLine:
    cargo: str  # "" when the game didn't say
    scu: int | None  # every leg's SCU added up; None when any is unknown
    leg_ids: list[str]
    contracts: int
    done: bool


@dataclass
class Route:
    frm: str  # "" when nobody knows yet
    to: str
    lines: list[RouteLine]

    @property
    def done(self) -> bool:
        return all(line.done for line in self.lines)


def by_route(contracts: list[Contract]) -> list[Route]:
    """Each From → To with what goes along it. The same cargo on the same route is one
    line, however many contracts carry it. Finished routes last."""
    routes: dict[tuple[str, str], Route] = {}
    lines: dict[tuple[str, str, str, bool], RouteLine] = {}
    seen: dict[tuple, set[str]] = {}
    for c in contracts:
        for lg in sorted(c.legs, key=lambda lg: lg.order):
            key = (lg.pickup or "", lg.dropoff or "")
            route = routes.setdefault(key, Route(key[0], key[1], []))
            cargo = lg.cargo if lg.sureness("cargo") != "unknown" else ""
            lkey = (*key, cargo, lg.done)
            line = lines.get(lkey)
            if line is None:
                line = lines[lkey] = RouteLine(cargo, 0, [], 0, lg.done)
                route.lines.append(line)
            line.leg_ids.append(lg.id)
            line.scu = None if line.scu is None or lg.scu is None else line.scu + lg.scu
            ids = seen.setdefault(lkey, set())
            if c.id not in ids:
                ids.add(c.id)
                line.contracts += 1
    for r in routes.values():
        r.lines.sort(key=lambda line: line.done)
    return sorted(routes.values(), key=lambda r: r.done)


def others(contracts: list[Contract]) -> list[Contract]:
    """Contracts with nothing to haul (bounties, salvage, deliveries without stops):
    they have no place in the stop, route and cargo views, so they're listed apart."""
    return [c for c in contracts if not c.legs]


def short_name(c: Contract, contracts: list[Contract]) -> str:
    """The middle of the title ("Small Haul"), and when another contract has the very
    same title, when this one was accepted, so the two can be told apart."""
    parts = [p.strip() for p in (c.title or "Contract").split("|") if p.strip()]
    name = parts[1] if len(parts) >= 3 else (parts[0] if parts else "Contract")
    if any(o is not c and o.title == c.title for o in contracts) and c.accepted_at:
        from datetime import datetime

        try:
            when = datetime.fromisoformat(c.accepted_at).astimezone()
            name += f" · {when:%H:%M}"
        except ValueError:
            pass
    return name


def _known_place(c: Contract, read: str) -> str:
    """A place read off the screen as the contract already spells it ("MiC-L2 Long
    Forest Station" is the title's "MIC-L2 Long Forest Station"), or as read."""
    from rapidfuzz import fuzz, process

    known = {p for lg in c.legs for p in (lg.pickup, lg.dropoff) if p}
    best = process.extractOne(read, list(known), scorer=fuzz.ratio, processor=str.lower)
    return best[0] if best and best[1] >= 85 else read


# Words mobiGlas puts in a title that the game's log leaves out (5.0: "Trainee | DIRECT
# Local Small Haul | …" on the page, "Trainee | Local Small Haul | …" in the log).
PAGE_ONLY_WORDS = re.compile(r"\bdirect\b", re.IGNORECASE)
CUT_SHORT_MIN = 18  # a page title cut short still has this many letters to go on


def _plain_title(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", PAGE_ONLY_WORDS.sub("", text).lower())


def same_title(a: str, b: str) -> bool:
    """A title read off the screen against the log's: close enough is the same. The
    page's heading cuts a long title short ("… | Jackson's" for "… | Jackson's Swap >
    Sunset Mesa"), so the start of the other one is enough when it's long enough."""
    from rapidfuzz import fuzz

    pa, pb = _plain_title(a), _plain_title(b)
    if not (pa and pb):
        return False
    if pa == pb or fuzz.ratio(pa, pb) >= 90:
        return True
    short, long_ = sorted((pa, pb), key=len)
    if len(short) < CUT_SHORT_MIN:
        return False
    return long_.startswith(short) or fuzz.ratio(short, long_[: len(short)]) >= 92


def from_screen(c: Contract, objectives: list[str], game: GameData) -> bool:
    """A contract page's objectives onto the contract. On the page each delivery is
    followed by where to collect it, so the two go on one stop together (the log's
    objectives come one at a time and can't say that). True if the board changed."""
    before = [(lg.cargo, lg.scu, lg.pickup, lg.dropoff, lg.done) for lg in c.legs]
    read = [read_objective(t, game.patterns) for t in objectives]
    seen = []  # the stops the page shows
    for i, o in enumerate(read):
        if o is None or o.kind != "deliver" or not o.place:
            continue
        nxt = read[i + 1] if i + 1 < len(read) else None
        pick = nxt if nxt is not None and nxt.kind == "pickup" else None
        item = find(o.item, game.cargo) if o.item else None
        cargo = item.name if item and item.sure != "unknown" else ""
        drop = _screen_place(c, o.place, game)
        frm = _screen_place(c, pick.place, game) if pick is not None and pick.place else ""
        leg = _screen_leg(c, cargo, frm, drop)
        seen.append(leg)
        if cargo:
            leg.put("cargo", cargo, item.sure, "log")
        leg.put("dropoff", drop, "sure", "log")
        if frm:
            leg.put("pickup", frm, "sure", "log")
        if o.total is not None:
            leg.put("scu", o.total, "sure", "log")
        if o.amount is not None:
            leg.scu_done = o.amount
            if o.total and o.amount >= o.total:
                leg.done = True
    _drop_title_echoes(c)
    _merge_twins(c)
    _drop_contradicted(c, seen)
    return before != [(lg.cargo, lg.scu, lg.pickup, lg.dropoff, lg.done) for lg in c.legs]


def _screen_place(c: Contract, read: str, game: GameData) -> str:
    found = find(read, game.places)
    name = found.name if found.sure == "sure" else _known_place(c, " ".join(read.split()))
    return _as_known(c, name)


def _screen_leg(c: Contract, cargo: str, frm: str, drop: str):
    """The stop a page objective is: the same cargo to the same place; else one made
    from the title alone that fits; else a new one."""

    def from_ok(lg) -> bool:
        return not lg.pickup or same_place(lg.pickup, frm)

    for lg in c.legs:
        if same_place(lg.dropoff, drop) and lg.cargo == cargo and from_ok(lg):
            return lg
    for lg in c.legs:
        if same_place(lg.dropoff, drop) and lg.sureness("cargo") != "sure" and from_ok(lg):
            return lg
    for lg in c.legs:
        if _title_only(lg) and (not lg.dropoff or same_place(lg.dropoff, drop)):
            return lg
    return c.add_leg()


def screen_match(
    store: ContractStore, title: str, objectives: list[str] | None = None
) -> Contract | None:
    """The held contract a page read is about: same title; of several (the game offers
    the same run more than once), the ones whose cargo the page names first, then the
    first still missing an amount. None when several are complete already: the page
    can't say which one it is."""
    same = [c for c in store.board() if same_title(c.title, title)]
    said = " ".join(objectives or []).lower()
    named = [c for c in same if any(lg.cargo and lg.cargo.lower() in said for lg in c.legs)]
    if named:
        same = named
    missing = [c for c in same if not c.legs or any(lg.scu is None for lg in c.legs)]
    if missing:
        return missing[0]
    return same[0] if len(same) == 1 else None


def one_place(contract: Contract) -> str:
    """ "4 pickups → Waukesha" for a contract that all goes to one place, else ""."""
    tos = {lg.dropoff for lg in contract.legs}
    if len(contract.legs) < 2 or len(tos) != 1 or "" in tos:
        return ""
    return f"{len(contract.legs)} pickups → {tos.pop()}"


def move_stop(order: list[str], stops: list[Stop], place: str, to: int) -> list[str]:
    """The new stop order after the player moves one stop to position `to`."""
    places = [s.place for s in stops]
    if place not in places:
        return order
    places.remove(place)
    places.insert(max(0, min(to, len(places))), place)
    return places


def summary(contracts: list[Contract], order: list[str] | None = None) -> str:
    """For the strip and "next stop": the next thing to do, or a count."""
    stops = [s for s in by_stop(contracts, order) if not s.done and s.place]
    if not stops:
        n = len(contracts)
        return f"{n} contract{'s' if n != 1 else ''}" if n else ""
    s = stops[0]
    todo = [x for x in s.steps if not x.done]
    picks = [x for x in todo if x.what == "pickup"]
    drops = [x for x in todo if x.what == "dropoff"]
    parts = []
    if picks:
        parts.append("pick up " + " · ".join(_amount(x) for x in picks))
    if drops:
        parts.append("drop off " + " · ".join(_amount(x) for x in drops))
    return f"Next: {s.place}: {', '.join(parts)}"


def _amount(step: Step) -> str:
    scu = f"{step.scu} SCU " if step.scu else ""
    return f"{scu}{step.cargo or 'cargo'}"


def pin_positions(contracts: list[Contract], order: list[str], pinned: list[str]) -> dict[str, int]:
    """Where each stop the player moved sits among the stops still to do, for the route
    planner to keep it there."""
    todo = [s.place for s in by_stop(contracts, order) if not s.done and s.place]
    return {p: todo.index(p) for p in pinned if p in todo}


def use_order(order: list[str], planned: list[str]) -> list[str]:
    """The board's stop order once the player takes the planned one: its places first,
    then any others the old order had (finished stops, for when they come back)."""
    return list(dict.fromkeys([*planned, *order]))
