"""What a UEX Lookup result shows, as plain rows (spec 7B.5). No widgets here."""

from __future__ import annotations

import time
from dataclasses import dataclass

THIN = 3  # a going rate from fewer listings than this is marked as thin


@dataclass(frozen=True)
class Place:
    terminal: str
    where: str  # the station, city or outpost, and its planet
    system: str
    price: float  # aUEC: per SCU for commodities, each for items
    scu: int | None = None  # commodities: stock to buy, or demand when selling
    updated: int = 0  # UEX's date_modified (epoch seconds)


@dataclass(frozen=True)
class Rate:
    operation: str  # buy | sell (what the lister wants to do)
    quality: int
    average: float
    week: float
    month: float
    listings: int

    @property
    def thin(self) -> bool:
        return self.listings < THIN


@dataclass(frozen=True)
class Listing:
    operation: str
    price: float
    quality: int
    location: str
    seller: str
    expires: int  # epoch seconds, 0 when unknown
    slug: str = ""


def _where(r: dict) -> str:
    near = (
        r.get("space_station_name")
        or r.get("city_name")
        or r.get("outpost_name")
        or r.get("poi_name")
        or ""
    )
    body = r.get("moon_name") or r.get("planet_name") or ""
    if near and body and body not in near:
        return f"{near}, {body}"
    return near or body or r.get("terminal_name") or ""


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def places(rows: list, side: str, system: str = "", need: int = 0) -> list[Place]:
    """Where to `sell` (best price first), `buy` or `rent` (cheapest first), optionally
    in one star system. With `need` (SCU), only places that can take (or have) that much;
    a place that doesn't say how much stays in."""
    price_key = {"sell": "price_sell", "buy": "price_buy", "rent": "price_rent"}[side]
    scu_key = {"sell": "scu_sell_stock", "buy": "scu_buy"}.get(side, "")
    out = []
    for r in rows:
        price = _num(r.get(price_key))
        if price <= 0:
            continue
        if system and (r.get("star_system_name") or "").lower() != system.lower():
            continue
        scu = r.get(scu_key) if scu_key else None
        out.append(
            Place(
                str(r.get("terminal_name") or ""),
                _where(r),
                str(r.get("star_system_name") or ""),
                price,
                int(_num(scu)) if scu not in (None, "") else None,
                int(_num(r.get("date_modified"))),
            )
        )
    if need > 0:
        out = [p for p in out if p.scu is None or p.scu >= need]
    out.sort(key=lambda p: -p.price if side == "sell" else p.price)
    return out


def better_elsewhere(rows: list, side: str, system: str, need: int = 0) -> Place | None:
    """The best place in another star system, when it beats the best in `system`: a
    higher sell price, or a lower buy or rent price. None when `system` is best, or has
    no place at all (then the best anywhere is the answer, not a note)."""
    if not system:
        return None
    local = places(rows, side, system, need)
    if not local:
        return None
    best = next(
        (p for p in places(rows, side, "", need) if p.system.lower() != system.lower()), None
    )
    if best is None:
        return None
    beats = best.price > local[0].price if side == "sell" else best.price < local[0].price
    return best if beats else None


@dataclass(frozen=True)
class Trade:
    buy: Place
    sell: Place

    @property
    def margin(self) -> float:
        return self.sell.price - self.buy.price


def trade(rows: list, system: str = "", need: int = 0) -> Trade | None:
    """A commodity's best run: the cheapest place to buy it and the best place to sell
    it, for `need` SCU, within one star system (a run never needs a jump). With no
    system, the best run in any one system. None when it loses money."""
    if not system:
        runs = [t for s in systems(rows) if (t := trade(rows, s, need)) is not None]
        return max(runs, key=lambda t: t.margin, default=None)
    buy = places(rows, "buy", system, need)
    sell = places(rows, "sell", system, need)
    if not buy or not sell or sell[0].price <= buy[0].price:
        return None
    return Trade(buy[0], sell[0])


def old_note(p: Place, now: float | None = None) -> str:
    """ "3 days old" for a price over a day old, else ""."""
    if not p.updated:
        return ""
    s = (now or time.time()) - p.updated
    if s < 2 * FRESH_S:  # a day or so is normal for UEX: only older is worth saying
        return ""
    days = round(s / 86400)
    return f"{days} day{'s' if days != 1 else ''} old"


def systems(rows: list) -> list[str]:
    return sorted({str(r["star_system_name"]) for r in rows if r.get("star_system_name")})


def rates(rows: list) -> list[Rate]:
    """Player market going rates, by what the listers want and quality tier."""
    out = [
        Rate(
            str(r.get("operation") or ""),
            int(_num(r.get("quality_tier"))),
            _num(r.get("price_avg")),
            _num(r.get("price_avg_week")),
            _num(r.get("price_avg_month")),
            int(_num(r.get("listings_count"))),
        )
        for r in rows
        if (r.get("currency") or "UEC") == "UEC" and _num(r.get("listings_count")) > 0
    ]
    out.sort(key=lambda x: (x.operation != "sell", x.quality))  # players selling first
    return out


def listings(rows: list) -> list[Listing]:
    out = [
        Listing(
            str(r.get("operation") or ""),
            _num(r.get("price")),
            int(_num(r.get("quality"))),
            str(r.get("location") or ""),
            str(r.get("user_username") or r.get("user_name") or ""),
            int(_num(r.get("date_expiration"))),
            str(r.get("slug") or ""),
        )
        for r in rows
        if not r.get("is_sold_out") and (r.get("currency") or "UEC") == "UEC"
    ]
    out.sort(key=lambda x: (x.operation, x.price))
    return out


def money(v: float) -> str:
    """12345.6 -> "12,346 aUEC"; big numbers shortened: 3.2M."""
    if v >= 1_000_000:
        return f"{v / 1_000_000:.1f}M aUEC".replace(".0M", "M")
    return f"{v:,.0f} aUEC"


def age(seconds: float) -> str:
    """How old, in words: "just now", "40 min ago", "3 h ago", "2 days ago"."""
    s = max(0, int(seconds))
    if s < 90:
        return "just now"
    if s < 90 * 60:
        return f"{round(s / 60)} min ago"
    if s < 36 * 3600:
        return f"{round(s / 3600)} h ago"
    return f"{round(s / 86400)} days ago"


def since(epoch: float, now: float | None = None) -> str:
    return age((now or time.time()) - epoch) if epoch else ""


FRESH_S = 24 * 3600  # reported in the last day
OLD_S = 7 * 86400  # a week or more: worth a warning


def shop(terminal: str) -> str:
    """ "Admin - ARC-L4" -> "Admin"; "TDD - Trade and Development Division - Area 18" ->
    "TDD". The rest repeats the place."""
    return terminal.split(" - ")[0].strip() or terminal


def amount(v: float) -> str:
    """A price without its unit, for a column headed aUEC: 12,000; 3.2M."""
    if v <= 0:
        return "–"
    if v >= 1_000_000:
        return f"{v / 1_000_000:.2f}".rstrip("0").rstrip(".") + "M"  # 2.01M, 1.5M, 10M
    if v >= 100_000:
        return f"{v / 1000:.0f}k"
    return f"{v:,.0f}" if v >= 100 else f"{v:,.2f}".rstrip("0").rstrip(".")


def short_age(epoch: float, now: float | None = None) -> str:
    """ "now", "40 min", "3 h", "2 d": for an age column."""
    if not epoch:
        return ""
    s = max(0, int((now or time.time()) - epoch))
    if s < 90:
        return "now"
    if s < 90 * 60:
        return f"{round(s / 60)} min"
    if s < 36 * 3600:
        return f"{round(s / 3600)} h"
    return f"{round(s / 86400)} d"


def freshness(epoch: float, now: float | None = None) -> str:
    """fresh | normal | old, for the age's color."""
    if not epoch:
        return "normal"
    s = (now or time.time()) - epoch
    return "fresh" if s < FRESH_S else ("old" if s >= OLD_S else "normal")


def going_rate(rs: list[Rate]) -> Rate | None:
    """The one rate to quote: players selling, from the most listings."""
    selling = [r for r in rs if r.operation == "sell"] or rs
    return max(selling, key=lambda r: r.listings, default=None)
