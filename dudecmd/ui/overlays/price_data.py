"""What UEX Lookup and the quick lookup card share: the UEX client, the cache, the
commodity and item list, and calls on a worker thread (spec Epic F).

UEX is asked only while UEX Lookup is open or a price was asked for. Answers come back on
the Qt thread through a signal.
"""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QTimer, Signal

from dudecmd.market import catalog as catalog_mod
from dudecmd.market.api import UexClient, UexError
from dudecmd.market.catalog import Catalog, Entry
from dudecmd.market.search import Hit, Index

RECENT = 8


def prices_cfg(config: dict) -> dict:
    return config.setdefault("prices", {})


# Per kind, the tiles in order: (view, tile heading, list heading). The view is also the
# side passed to results.places.
VIEWS = {
    "commodity": (
        ("sell", "Best sell", "Where to sell"),
        ("buy", "Best buy", "Where to buy"),
        ("players", "Players ask", "What players ask"),
    ),
    "item": (
        ("buy", "Cheapest", "Where to buy"),
        ("sell", "Sells for", "Where to sell"),
        ("players", "Players ask", "What players ask"),
    ),
    "vehicle": (
        ("buy", "Cheapest", "Where to buy"),
        ("rent", "Rent from", "Where to rent"),
    ),
}
ANSWER_FOR = {"players": "players", "rent": "rentals"}  # view -> answer key; else "shops"
NONE_TEXT = {"sell": "No shop buys it", "buy": "No shop sells it", "rent": "No shop rents it"}


def summarize(
    e: Entry, answers: dict, system: str = "", *, fallback: bool = False, short=False, need=0
):
    """What each tile says: [(view, heading, value, unit, sub)].

    `system` limits shops to one star system; with `fallback`, a view with nothing there
    quotes the best anywhere and names its system. `short` units are for the card, which
    says aUEC once. `need` (SCU) leaves out places that can't take or supply that much.
    A price over a day old says so in its heading ("Best sell · 3 days old")."""
    from dudecmd.market import results

    unit = "aUEC / SCU" if e.kind == "commodity" else "aUEC"
    if short:
        unit = "/ SCU" if e.kind == "commodity" else ""
    out = []
    for view, heading, _title in VIEWS[e.kind]:
        ans = answers.get(ANSWER_FOR.get(view, "shops"))
        if ans is None:
            out.append((view, heading, "", "", "Asking UEX"))
            continue
        ok = ans if not isinstance(ans, (str, UexError)) else None
        if view == "players":
            r = results.going_rate(results.rates(ok.data)) if ok else None
            if r is None:
                out.append((view, heading, "–", "", "No listings lately"))
            else:
                n = f"{r.listings} listing{'s' if r.listings != 1 else ''}"
                rough = (", rough" if short else ", a rough guide") if r.thin else ""
                out.append(
                    (view, heading, results.amount(r.average), "" if short else "aUEC", n + rough)
                )
            continue
        if ok is None:
            why = str(ans) if isinstance(ans, UexError) else "UEX can't be reached"
            out.append((view, heading, "–", "", why))
            continue
        rows = results.places(ok.data, view, system, need)
        if not rows and fallback and system:
            rows = results.places(ok.data, view, "", need)
        if not rows:
            out.append((view, heading, "–", "", NONE_TEXT[view]))
            continue
        p = rows[0]
        where = p.where if not system or p.system == system else f"{p.where}, {p.system}"
        old = results.old_note(p)
        out.append(
            (view, f"{heading} · {old}" if old else heading, results.amount(p.price), unit, where)
        )
    return out


FAR = {"sell": "Sells for more in", "buy": "Cheaper in", "rent": "Cheaper to rent in"}


def elsewhere(e: Entry, answers: dict, system: str, need: int = 0) -> str:
    """A line for each price another star system beats the best in `system`: "Sells for
    more in Stanton: 12,000 at Area18." Empty when `system` has the best of each."""
    from dudecmd.market import results

    lines = []
    for view, _heading, _title in VIEWS[e.kind]:
        ans = answers.get(ANSWER_FOR.get(view, "shops"))
        if view == "players" or ans is None or isinstance(ans, (str, UexError)):
            continue
        far = results.better_elsewhere(ans.data, view, system, need)
        if far is not None:
            lines.append(f"{FAR[view]} {far.system}: {results.amount(far.price)} at {far.where}.")
    return "\n".join(lines)


def resources(e: Entry) -> dict[str, tuple[str, dict]]:
    """What to ask UEX for one entry: its shops, and what players ask."""
    if e.kind == "vehicle":
        return {
            "shops": ("vehicles_purchases_prices", {"id_vehicle": e.id}),
            "rentals": ("vehicles_rentals_prices", {"id_vehicle": e.id}),
        }
    shops = (
        ("commodities_prices", {"id_commodity": e.id})
        if e.kind == "commodity"
        else ("items_prices", {"id_item": e.id})
    )
    out = {"shops": shops}
    item = e.id_item if e.kind == "commodity" else e.id
    if item:
        out["players"] = ("marketplace_prices_averages", {"id_item": item})
        out["listings"] = ("marketplace_listings", {"id_item": item})
    return out


class PriceData(QObject):
    _done = Signal(object)  # (callback, result) from a worker thread
    catalog_changed = Signal()
    status = Signal(str)  # a line about the list: loading, or UEX can't be reached
    pin_changed = Signal()  # pinned, unpinned, or worth asking UEX again

    def __init__(self, service, client: UexClient | None = None, cache=None) -> None:
        super().__init__()
        self.service = service
        self.client = client or UexClient()
        self._cache = cache
        self.catalog: Catalog | None = None
        self.index = Index([])
        self.loading = False
        self.here = ""  # your star system, from the game log; "" when it hasn't said
        self.keep_loading = lambda: False  # set by UEX Lookup: True while it's open
        self._waiting: list[tuple[str, object]] = []  # (words, callback)
        self._done.connect(lambda pair: pair[0](pair[1]))

    @property
    def cache(self):
        if self._cache is None:
            from dudecmd.market.cache import Cache

            self._cache = Cache(self.client)
        return self._cache

    @property
    def cfg(self) -> dict:
        return prices_cfg(self.service.config)

    # -- the list --
    def load_saved(self) -> None:
        """The list as stored, without asking UEX."""
        if self.catalog is None:
            self.catalog = catalog_mod.load(self.cache)
            self.index = Index(self.catalog.entries)

    def ensure_catalog(self) -> None:
        self.load_saved()
        if self.loading:
            return
        if (
            not self.catalog.entries
            or not self.catalog.complete
            or not self.cache.fresh("commodities")
        ):
            self.loading = True
            self._step(first=True)

    def _step(self, first: bool = False) -> None:
        before = (len(self.catalog.entries), len(self.catalog.loaded))

        def done(cat):
            if isinstance(cat, UexError):
                cat = self.catalog
            moved = (len(cat.entries), len(cat.loaded)) != before
            if len(cat.entries) != len(self.index.entries):
                self.index = Index(cat.entries)
            self.catalog = cat
            self.catalog_changed.emit()
            stalled = not moved and not first
            self._answer_waiting(final=cat.complete or stalled or not cat.entries)
            wanted = self.keep_loading() or bool(self._waiting)
            if not cat.entries:
                self.status.emit(
                    "UEX can't be reached right now, and there's no saved list yet. "
                    "Try again in a minute."
                )
                self.loading = False
            elif cat.complete or not wanted:
                self.status.emit("")
                self.loading = False  # carry on next time
            elif stalled:
                self.status.emit("UEX can't be reached right now. Searching the saved list.")
                self.loading = False
            else:
                # One quiet line, the same each step: no count ticking up while it works.
                self.status.emit(
                    "First time: still getting UEX's item list. Some items may not show yet."
                )
                QTimer.singleShot(0, self._step)

        self.run(lambda: catalog_mod.load(self.cache, calls=2 if first else 1), done)

    # -- names --
    def resolve(self, words: str, callback) -> None:
        """callback(entry or None, hits), once the list can answer."""
        self.ensure_catalog()
        entry, hits = self.index.resolve(words)
        if entry is not None or (self.catalog.complete and not self.loading):
            callback(entry, hits)
            return
        if not self.loading:  # the list is as full as it gets for now
            callback(entry, hits)
            return
        self._waiting.append((words, callback))

    def _answer_waiting(self, final: bool) -> None:
        still = []
        for words, callback in self._waiting:
            entry, hits = self.index.resolve(words)
            if entry is not None or final:
                callback(entry, hits)
            else:
                still.append((words, callback))
        self._waiting = still

    def remember(self, e: Entry) -> None:
        recent = [r for r in self.cfg.get("recent") or [] if r != [e.kind, e.id]]
        self.cfg["recent"] = [[e.kind, e.id], *recent][:RECENT]
        self.save()

    def recent(self) -> list[Entry]:
        if self.catalog is None:
            return []
        out = []
        for kind, entry_id in self.cfg.get("recent") or []:
            e = self.catalog.by_id(kind, int(entry_id))
            if e is not None:
                out.append(e)
        return out

    # -- the pin: one result kept on screen (spec 7B.6) --
    def pinned(self) -> Entry | None:
        key = self.cfg.get("pinned")
        if not key:
            return None
        self.load_saved()
        return self.catalog.by_id(key[0], int(key[1]))

    def set_pinned(self, e: Entry | None) -> None:
        self.cfg["pinned"] = [e.kind, e.id] if e is not None else None
        self.save()
        self.pin_changed.emit()

    def stored(self, resource: str, params: dict):
        """The last answer for this, however old, without a call; None if there's none."""
        try:
            return self.cache.cached(resource, **params)
        except Exception:  # noqa: BLE001 - a damaged store just means nothing to show
            return None

    # -- prices --
    def fetch(self, resource: str, params: dict, callback) -> None:
        def work():
            try:
                return self.cache.get(resource, **params)
            except UexError as exc:
                return exc

        self.run(work, callback)

    # -- plumbing --
    def run(self, work, done) -> None:
        def go():
            try:
                result = work()
            except Exception as exc:  # noqa: BLE001 - shown, never raised in a thread
                result = UexError(str(exc) or "Something went wrong.")
            self._done.emit((done, result))

        threading.Thread(target=go, daemon=True, name="price-check").start()

    def save(self) -> None:
        from dudecmd.store.config import save_config

        try:
            save_config(self.service.config)
        except OSError:
            pass


__all__ = ["Hit", "PriceData", "prices_cfg", "resources"]
