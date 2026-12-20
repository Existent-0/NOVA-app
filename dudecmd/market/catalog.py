"""What can be looked up: commodities, items and vehicles, from UEX's catalog in the cache.

Commodities and vehicles come in one call each. Items need one call per category, so they
arrive a few at a time while UEX Lookup is open, and search works on what's there so far.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from dudecmd.market.cache import Cache

COMMODITIES_CATEGORY = 36  # items that are commodities: the commodity list has them


@dataclass(frozen=True)
class Entry:
    kind: str  # commodity | item | vehicle
    id: int
    name: str
    slug: str = ""
    code: str = ""  # commodities: "QUAN"
    group: str = ""  # "Commodity", the item's category ("Helmets"), "Ship", "Ground vehicle"
    id_item: int = 0  # a commodity's item id, for the player market


@dataclass
class Catalog:
    entries: list[Entry] = field(default_factory=list)
    item_categories: list[tuple[int, str]] = field(default_factory=list)  # (id, name)
    loaded: set[int] = field(default_factory=set)  # item categories in `entries`
    vehicles: bool = False  # the vehicle list is in `entries`

    @property
    def complete(self) -> bool:
        return (
            bool(self.item_categories)
            and self.vehicles
            and all(c in self.loaded for c, _n in self.item_categories)
        )

    def by_id(self, kind: str, entry_id: int) -> Entry | None:
        return next((e for e in self.entries if e.kind == kind and e.id == entry_id), None)


def commodity_entries(rows: list) -> list[Entry]:
    return [
        Entry(
            "commodity",
            int(r["id"]),
            str(r["name"]),
            str(r.get("slug") or ""),
            str(r.get("code") or ""),
            "Commodity",
            int(r.get("id_item") or 0),
        )
        for r in rows
        if r.get("name") and r.get("is_visible", 1)
    ]


def item_entries(rows: list, group: str) -> list[Entry]:
    return [
        Entry("item", int(r["id"]), str(r["name"]), str(r.get("slug") or ""), "", group)
        for r in rows
        if r.get("name")
    ]


def vehicle_entries(rows: list) -> list[Entry]:
    """Ships and ground vehicles, by their full name: "Drake Cutlass Black"."""
    return [
        Entry(
            "vehicle",
            int(r["id"]),
            str(r.get("name_full") or r["name"]),
            str(r.get("slug") or ""),
            "",
            "Ground vehicle" if r.get("is_ground_vehicle") else "Ship",
        )
        for r in rows
        if r.get("name")
    ]


def item_categories(rows: list) -> list[tuple[int, str]]:
    return [
        (int(r["id"]), str(r["name"]))
        for r in rows
        if r.get("type") == "item"
        and r.get("is_game_related")
        and int(r["id"]) != COMMODITIES_CATEGORY
    ]


def load(cache: Cache, *, calls: int = 0) -> Catalog:
    """The catalog from the cache. With `calls`, up to that many fetches for what's
    missing or out of date (commodities and categories first, then item categories)."""
    cat = Catalog()
    budget = [calls]

    def take(resource: str, **params):
        if cache.fresh(resource, **params) or budget[0] <= 0:
            return cache.cached(resource, **params)
        budget[0] -= 1
        try:
            return cache.get(resource, **params)
        except Exception:  # noqa: BLE001 - offline: whatever is stored
            return cache.cached(resource, **params)

    for resource in ("commodities", "categories", "vehicles"):
        ans = take(resource)
        if ans is None:
            continue
        if resource == "commodities":
            cat.entries += commodity_entries(ans.data)
        elif resource == "categories":
            cat.item_categories = item_categories(ans.data)
        else:
            cat.entries += vehicle_entries(ans.data)
            cat.vehicles = True
    for cid, name in cat.item_categories:
        ans = take("items", id_category=cid)
        if ans is not None:
            cat.entries += item_entries(ans.data, name)
            cat.loaded.add(cid)
    return cat
