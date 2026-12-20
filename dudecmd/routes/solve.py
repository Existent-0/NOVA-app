"""The stop order (spec 5): a small pickup and delivery problem with capacity.

Visit every stop once, every pickup before its drop, never more aboard than the ship
holds, end anywhere. At a stop, drop-offs happen before pickups.

- **Exact** up to EXACT_MAX visits: dynamic programming over (visits done, last visit),
  keeping only states where every drop's pickup is done and the load fits. Whether a
  state is allowed depends only on which visits are done, which keeps it small.
- **Above that:** cheapest insertion, then 2-opt and or-opt moves that keep every
  pickup before its drop, until nothing improves.
- **The same answer every time.** Visits are numbered in a fixed order (the caller sorts
  them by place name, then acceptance order). The exact solver takes, of equally good
  orders, the one that comes first in that numbering; the search loops in index order and
  draws its random numbers from a fixed seed. Nothing depends on dictionary or set order.
- **Pinned visits** stay at their position; the rest are ordered around them.
- **Too much cargo:** when no order fits the hold, the order with the smallest peak load
  is used, and the solution says by how much it's over.

Costs are whole numbers (the caller rounds), so float noise can't change a tie.
"""

from __future__ import annotations

from dataclasses import dataclass, field

EXACT_MAX = 15  # visits solved exactly; measured well under a second (tests/test_routes.py)
MOVES_MAX = 400_000  # local search moves tried at most, as a backstop
KICKS = 600  # shake-ups, shared out by board size (a fixed count, never a clock)


@dataclass(frozen=True)
class Problem:
    """`cost[i][j]`: going from visit i to visit j. `start[i]`: from where the player is
    to visit i (all 0 when it isn't known). `before[i]`: visits that must come before i
    (the pickups of what's dropped at i). `delta[i]`: SCU aboard after i minus before.
    `capacity`: SCU the ship holds, None when not checked. `pins`: position -> visit."""

    cost: list[list[int]]
    start: list[int]
    before: list[tuple[int, ...]]
    delta: list[int]
    capacity: int | None = None
    pins: dict[int, int] = field(default_factory=dict)

    @property
    def n(self) -> int:
        return len(self.cost)


@dataclass
class Solution:
    order: list[int]
    cost: int
    peak: int  # the most aboard at once
    over: int = 0  # SCU over capacity at the peak, 0 when it fits
    exact: bool = True
    pins_dropped: bool = False  # the pinned stops couldn't be kept (a drop before its pickup)


def solve(p: Problem) -> Solution:
    n = p.n
    if n == 0:
        return Solution([], 0, 0)
    pins = {k: v for k, v in sorted(p.pins.items()) if 0 <= k < n and 0 <= v < n}
    if len(set(pins.values())) != len(pins):
        pins = {}
    if pins and not _pins_possible(p, pins):
        sol = solve(Problem(p.cost, p.start, p.before, p.delta, p.capacity))
        sol.pins_dropped = True
        return sol
    if n <= EXACT_MAX:
        return _exact(p, pins)
    return _heuristic(p, pins)


# -- shared --
def peak_of(p: Problem, order: list[int]) -> int:
    load = peak = 0
    for v in order:
        load += p.delta[v]
        peak = max(peak, load)
    return peak


def cost_of(p: Problem, order: list[int]) -> int:
    if not order:
        return 0
    total = p.start[order[0]]
    for a, b in zip(order, order[1:], strict=False):
        total += p.cost[a][b]
    return total


def valid(p: Problem, order: list[int]) -> bool:
    seen = set()
    for v in order:
        if any(b not in seen for b in p.before[v]):
            return False
        seen.add(v)
    return True


def _pins_possible(p: Problem, pins: dict[int, int]) -> bool:
    """Whether some order keeps every pin and every pickup before its drop."""
    pinned = set(pins.values())
    done: set[int] = set()
    free = [v for v in range(p.n) if v not in pinned]
    for k in range(p.n):
        if k in pins:
            v = pins[k]
            if any(b not in done for b in p.before[v]):
                # Free visits it needs could still come first, if they fit before k.
                need = _closure(p, v) - done
                if any(x in pinned for x in need) or len(done) + len(need) > k:
                    return False
                done |= need
                free = [x for x in free if x not in need]
            done.add(v)
            continue
        nxt = next((v for v in free if all(b in done for b in p.before[v])), None)
        if nxt is None:
            continue
        free.remove(nxt)
        done.add(nxt)
    return True


def _closure(p: Problem, v: int) -> set[int]:
    out, todo = set(), list(p.before[v])
    while todo:
        x = todo.pop()
        if x not in out:
            out.add(x)
            todo.extend(p.before[x])
    return out


# -- exact --
def _exact(p: Problem, pins: dict[int, int]) -> Solution:
    n = p.n
    full = (1 << n) - 1
    size = full + 1
    before = [sum(1 << b for b in p.before[v]) for v in range(n)]
    pinned_mask = sum(1 << v for v in pins.values())
    free = [v for v in range(n) if not pinned_mask >> v & 1]
    cands = [[pins[k]] if k in pins else free for k in range(n)]
    pop = [0] * size
    load = [0] * size
    for m in range(1, size):
        low = (m & -m).bit_length() - 1
        pop[m] = pop[m & (m - 1)] + 1
        load[m] = load[m & (m - 1)] + p.delta[low]
    # The smallest peak load any allowed order can reach each set with (min of max). It
    # says whether the hold is big enough, and by how much it isn't.
    big = 1 << 62
    peak = [big] * size
    peak[0] = 0
    for mask in range(size):
        pk = peak[mask]
        if pk == big or mask == full:
            continue
        for v in cands[pop[mask]]:
            if mask >> v & 1 or before[v] & ~mask:
                continue
            m2 = mask | 1 << v
            val = pk if pk > load[m2] else load[m2]
            if val < peak[m2]:
                peak[m2] = val
    if peak[full] == big:  # no order at all (can't happen once pins were checked)
        order = list(range(n))
        return Solution(order, cost_of(p, order), peak_of(p, order), exact=False)
    cap = p.capacity
    over = 0
    if cap is not None and max(0, peak[full]) > cap:
        over = peak[full] - cap
        cap = peak[full]
    limit = big if cap is None else cap
    # togo[mask * n + last]: the least it costs to finish from `last` with `mask` done.
    # Worked out from the end, so the order can then be read from the start, taking the
    # lowest-numbered visit wherever two choices cost the same: ties go to the order that
    # comes first by place name.
    togo = [big] * (size * n)
    base = full * n
    for last in range(n):
        togo[base + last] = 0
    cost = p.cost

    def nexts(mask: int) -> list[int]:
        return [
            v
            for v in cands[pop[mask]]
            if not mask >> v & 1 and not before[v] & ~mask and load[mask | 1 << v] <= limit
        ]

    for mask in range(full - 1, 0, -1):
        if peak[mask] > limit:
            continue
        nxt = nexts(mask)
        if not nxt:
            continue
        here = mask * n
        m, last = mask, 0
        while m:
            if m & 1:
                row = cost[last]
                best = big
                for v in nxt:
                    rest = togo[(mask | 1 << v) * n + v]
                    if rest != big and row[v] + rest < best:
                        best = row[v] + rest
                togo[here + last] = best
            m >>= 1
            last += 1
    order: list[int] = []
    mask, last, total = 0, -1, 0
    for _k in range(n):
        options = nexts(mask)
        pick, pick_cost = -1, big
        for v in options:
            step = p.start[v] if last < 0 else cost[last][v]
            rest = togo[(mask | 1 << v) * n + v]
            if rest != big and step + rest < pick_cost:
                pick, pick_cost = v, step + rest
        if pick < 0:  # can't happen: the peak above was reachable
            order = list(range(n))
            return Solution(order, cost_of(p, order), peak_of(p, order), exact=False)
        total += p.start[pick] if last < 0 else cost[last][pick]
        order.append(pick)
        mask |= 1 << pick
        last = pick
    return Solution(order, total, peak_of(p, order), over)


# -- heuristic --
def _score(p: Problem, order: list[int]) -> tuple[int, int]:
    over = max(0, peak_of(p, order) - p.capacity) if p.capacity is not None else 0
    return over, cost_of(p, order)


def _merge(free: list[int], pins: dict[int, int]) -> list[int]:
    out = list(free)
    for k, v in sorted(pins.items()):
        out.insert(min(k, len(out)), v)
    return out


def _heuristic(p: Problem, pins: dict[int, int]) -> Solution:
    pinned = set(pins.values())
    todo = _topological(p, [v for v in range(p.n) if v not in pinned])
    free: list[int] = []
    for v in todo:  # cheapest insertion, after everything it needs
        best = None
        for i in range(len(free) + 1):
            trial = free[:i] + [v] + free[i:]
            full = _merge(trial, pins)
            if not _needs_met(p, full):
                continue
            key = (_score(p, full), i)
            if best is None or key < best[0]:
                best = (key, trial)
        free = best[1] if best else free + [v]
    order = _shake(p, free, pins)
    over, cost = _score(p, order)
    return Solution(order, cost, peak_of(p, order), over, exact=False)


def _needs_met(p: Problem, order: list[int]) -> bool:
    """Every pickup before its drop, among the visits placed so far."""
    seen: set[int] = set()
    placed = set(order)
    for v in order:
        if any(b in placed and b not in seen for b in p.before[v]):
            return False
        seen.add(v)
    return True


def _topological(p: Problem, visits: list[int]) -> list[int]:
    """Visits so each comes after what it needs; ties by index."""
    left = list(visits)
    out: list[int] = []
    done: set[int] = set()
    while left:
        ready = [v for v in left if all(b in done or b not in left for b in p.before[v])]
        v = ready[0] if ready else left[0]
        out.append(v)
        done.add(v)
        left.remove(v)
    return out


def _shake(p: Problem, free: list[int], pins: dict[int, int]) -> list[int]:
    """Local search, then KICKS times: move a few stretches about at random and search
    again, keeping whatever is best. The random numbers come from a fixed seed, so the
    same board gives the same order every time."""
    import random

    rng = random.Random(len(free) * 7919 + sum(free))
    pinned_set = set(pins.values())
    best = _improve(p, free, pins)
    best_score = _score(p, best)
    cur = [v for v in best if v not in pinned_set]
    m = len(cur)
    for _ in range(max(8, KICKS // m) if m >= 4 else 0):
        a, b, c = sorted(rng.sample(range(1, m), 3)) if m > 3 else (1, 2, 3)
        cand = cur[:a] + cur[b:c] + cur[a:b] + cur[c:]  # swap two stretches
        if not valid(p, _merge(cand, pins)):
            cand = _repair(p, cand, pins)
        found = _improve(p, cand, pins)
        score = _score(p, found)
        if valid(p, found) and score < best_score:
            best, best_score = found, score
            cur = [v for v in found if v not in pinned_set]
    return best


def _repair(p: Problem, free: list[int], pins: dict[int, int]) -> list[int]:
    """Move each visit back after what it needs, keeping the rest in order."""
    out: list[int] = []
    waiting = list(free)
    pinned = set(pins.values())
    while waiting:
        done = set(out) | pinned
        v = next((x for x in waiting if all(b in done for b in p.before[x])), waiting[0])
        waiting.remove(v)
        out.append(v)
    return out


def _improve(p: Problem, free: list[int], pins: dict[int, int]) -> list[int]:
    best_free = list(free)
    best = _merge(best_free, pins)
    best_score = _score(p, best) if valid(p, best) else ((1 << 60), 0)
    tries = 0
    improved = True
    m = len(free)
    while improved and tries < MOVES_MAX:
        improved = False
        for cand in _moves(best_free, m):
            tries += 1
            full = _merge(cand, pins)
            if valid(p, full):
                score = _score(p, full)
                if score < best_score:
                    best_free, best, best_score = cand, full, score
                    improved = True
                    break
            if tries >= MOVES_MAX:
                break
    return best


def _moves(order: list[int], m: int):
    """2-opt (reverse a stretch), then or-opt (move a run of 1 to 3), in a fixed order."""
    for i in range(m - 1):
        for j in range(i + 1, m):
            yield order[:i] + order[i : j + 1][::-1] + order[j + 1 :]
    for size in (1, 2, 3):
        for i in range(m - size + 1):
            run = order[i : i + size]
            rest = order[:i] + order[i + size :]
            for k in range(len(rest) + 1):
                if k != i:
                    yield rest[:k] + run + rest[k:]
