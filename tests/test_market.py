"""UEX Lookup's data layer (spec 7B): the UEX client, the cache, search, result rows.
Fixtures are trimmed real UEX answers (December 2026); the listings are made up."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dudecmd.market import api, catalog, results
from dudecmd.market.cache import Cache
from dudecmd.market.search import Index

SAMPLES = Path(__file__).parent / "samples" / "uex"
FILES = {
    "commodities": "commodities.json",
    "categories": "categories.json",
    "items?id_category=3": "items_3.json",
    "items?id_category=18": None,  # an empty category
    "commodities_prices?id_commodity=1": "commodities_prices_1.json",
    "items_prices?id_item=170": "items_prices_170.json",
    "marketplace_prices_averages?id_item=5848": "averages_5848.json",
    "marketplace_listings?id_item=5848": "listings_made_up.json",
    "vehicles": "vehicles.json",
    "vehicles_purchases_prices?id_vehicle=52": "vehicles_purchases_prices_52.json",
    "vehicles_rentals_prices?id_vehicle=52": "vehicles_rentals_prices_52.json",
}


class FakeUex:
    """Answers from the fixtures; counts and records every call."""

    def __init__(self) -> None:
        self.urls: list[str] = []
        self.headers: list[dict] = []
        self.down = False
        self.status = 200

    def __call__(self, url: str, headers: dict):
        self.urls.append(url)
        self.headers.append(headers)
        if self.down:
            raise OSError("no network")
        key = url.removeprefix(api.BASE)
        name = FILES.get(key, "missing")
        if name == "missing":
            return 404, {}, b'{"status":"not_found"}'
        body = (SAMPLES / name).read_bytes() if name else b'{"status":"ok","data":[]}'
        return self.status, {"Cache-Control": "public, max-age=1800"}, body


@pytest.fixture
def uex(tmp_path):
    fake = FakeUex()
    now = [1000.0]
    client = api.UexClient(
        fetch=fake, clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s)
    )
    return fake, client, Cache(client, tmp_path / "market.sqlite"), now


def test_calls_name_void_command_and_keep_their_distance(uex):
    fake, client, cache, now = uex
    cache.get("commodities")
    cache.get("categories")
    assert fake.headers[0]["User-Agent"].startswith("NOVA/")
    assert fake.headers[0]["X-Client-Version"]
    assert now[0] - 1000.0 >= api.MIN_GAP_S  # waited before the second call
    assert client.calls_since(3600) == 2


def test_a_fresh_answer_costs_no_call_and_offline_keeps_the_last_one(uex, monkeypatch):
    fake, client, cache, now = uex
    first = cache.get("commodities_prices", id_commodity=1)
    cache.get("commodities_prices", id_commodity=1)
    assert len(fake.urls) == 1 and first.data and not first.error
    import dudecmd.market.cache as cache_mod

    real = cache_mod.time.time
    monkeypatch.setattr(cache_mod.time, "time", lambda: real() + 3600)  # past max-age 1800
    fake.down = True
    old = cache.get("commodities_prices", id_commodity=1)
    assert old.data == first.data and old.error == api.OFFLINE and old.age_s() >= 3600
    with pytest.raises(api.UexError):
        cache.get("items_prices", id_item=170)  # nothing stored: nothing to show


def test_errors_back_off_instead_of_retrying(uex):
    fake, client, cache, now = uex
    fake.status = 429
    with pytest.raises(api.UexError) as e:
        client.get("commodities")
    assert str(e.value) == api.BUSY
    with pytest.raises(api.UexError):
        client.get("commodities")
    assert len(fake.urls) == 1  # the second didn't call: it's waiting
    now[0] += 61
    fake.status = 200
    assert client.get("commodities").data


def test_cache_control_sets_how_long_an_answer_lasts():
    assert api._max_age("x", "public, max-age=3600, must-revalidate") == 3600
    assert api._max_age("marketplace_listings", "no-cache, no-store") == 0
    assert api._max_age("items_prices", None) == 86400


def test_catalog_loads_on_demand_a_few_calls_at_a_time(uex):
    fake, client, cache, now = uex
    assert catalog.load(cache).entries == []  # no calls allowed: nothing yet
    assert fake.urls == []
    cat = catalog.load(cache, calls=3)  # commodities, categories, vehicles
    assert len(fake.urls) == 3 and not cat.complete
    assert cat.item_categories == [(3, "Helmets"), (18, "Personal Weapons")]
    cat = catalog.load(cache, calls=3)
    assert cat.complete and len(fake.urls) == 5  # only what was missing: the item categories
    names = {e.name for e in cat.entries}
    assert {"Quantainium", "Agricium", "Venture Helmet White"} <= names


def _index(uex) -> Index:
    return Index(catalog.load(uex[2], calls=10).entries)


def test_search_finds_names_codes_and_aliases(uex):
    idx = _index(uex)
    assert idx.search("quantainium")[0].entry.name == "Quantainium"
    assert idx.search("quant")[0].entry.name == "Quantainium"
    assert idx.search("AGRI")[0].entry.name == "Agricium"
    assert idx.search("larinite")[0].entry.name == "Laranite"
    assert idx.search("venture helmet")[0].entry.name.startswith("Venture Helmet")
    assert idx.search("venture helmet")[0].entry.kind == "item"
    assert idx.search("zzzz qqqq") == []
    assert idx.search("quant") == idx.search("quant")  # the same words, the same answer


def test_a_spoken_lookup_opens_one_result_or_offers_the_close_ones(uex):
    idx = _index(uex)
    entry, _hits = idx.resolve("laranite")
    assert idx.resolve("venture helmet")[0].name == "Venture Helmet White"
    assert entry is not None and entry.name == "Laranite"
    entry, hits = idx.resolve("orc mkx helmet")  # several helmets match equally
    assert entry is None and len(hits) > 1


def test_result_rows(uex):
    rows = json.loads((SAMPLES / "commodities_prices_1.json").read_text("utf-8"))["data"]
    sell = results.places(rows, "sell")
    assert sell and all(a.price >= b.price for a, b in zip(sell, sell[1:], strict=False))
    buy = results.places(rows, "buy")
    assert all(a.price <= b.price for a, b in zip(buy, buy[1:], strict=False))
    system = results.systems(rows)[0]
    assert all(p.system == system for p in results.places(rows, "sell", system))

    avg = json.loads((SAMPLES / "averages_5848.json").read_text("utf-8"))["data"]
    rates = results.rates(avg)
    assert rates and any(r.thin for r in rates)
    lst = json.loads((SAMPLES / "listings_made_up.json").read_text("utf-8"))["data"]
    shown = results.listings(lst)
    assert [x.seller for x in shown] == ["test_buyer", "test_seller_one", "test_seller_two"]

    assert results.money(12345.6) == "12,346 aUEC" and results.money(3_000_000) == "3M aUEC"
    assert results.age(30) == "just now" and results.age(2400) == "40 min ago"
    assert results.age(3 * 3600) == "3 h ago" and results.age(3 * 86400) == "3 days ago"
    assert api.page_url("commodity", "agricium").endswith("/commodities/info/name/agricium/")


# -- the overlay and voice ----------------------------------------------------------------
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QLabel  # noqa: E402
from test_ui import qapp, service  # noqa: E402, F401
from test_voice import index  # noqa: E402, F401


def _wait(cond, seconds: float = 5.0) -> bool:
    import time as _t

    from PySide6.QtWidgets import QApplication

    end = _t.monotonic() + seconds
    while _t.monotonic() < end:
        QApplication.processEvents()
        if cond():
            return True
        _t.sleep(0.01)
    return False


@pytest.fixture
def price_check(service, qapp, tmp_path, monkeypatch):  # noqa: F811
    from dudecmd import system
    from dudecmd.ui.overlays.prices import PriceCheck

    monkeypatch.setattr(system, "active_window", lambda: 0)
    monkeypatch.setattr(system, "focus_window", lambda h: True)
    fake = FakeUex()
    client = api.UexClient(fetch=fake, sleep=lambda s: None)
    pc = PriceCheck(service, client=client, cache=Cache(client, tmp_path / "market.sqlite"))
    yield pc, fake
    pc.stop_editing()


def test_nothing_asks_uex_until_price_check_opens(price_check):
    pc, fake = price_check
    assert fake.urls == [] and not pc.isVisible()
    pc.start_editing()
    assert _wait(lambda: pc.catalog is not None and pc.catalog.complete)
    assert len(fake.urls) == 5  # commodities, categories, vehicles, two item categories
    assert not pc.status_label.isVisible()


def test_type_a_name_and_see_where_to_sell(price_check):
    pc, fake = price_check
    pc.start_editing()
    assert _wait(lambda: pc.catalog is not None and pc.catalog.complete)
    pc.search.setText("agri")
    assert pc.list.item(0).data(256).name == "Agricium"
    pc._open_selected()
    assert pc.stack.currentIndex() == 1 and pc.view == "sell"
    assert _wait(lambda: "12,000" in _text(pc))
    assert "aUEC / SCU" in _text(pc) and "Prices from" in pc.footer.text()
    best = pc.tiles[0]  # the tile sums up the list under it
    assert best.value.text() == "12,000" and "ARC-L4" in best.sub.text()
    assert pc.tiles[1].value.text() == "6,840"  # cheapest to buy, worked out from the same rows
    pc.tiles[2].click()  # Players
    assert pc.view == "players"
    assert _wait(lambda: "7 days" in _text(pc))
    assert "few" in _text(pc) and "rough guide" in pc.tiles[2].sub.text()
    from PySide6.QtWidgets import QPushButton

    [more] = [
        b for b in pc.scroll.widget().findChildren(QPushButton) if b.text() == "Show Listings"
    ]
    more.click()
    assert _wait(lambda: "test_seller_one" in _text(pc))
    assert "sold_already" not in _text(pc)
    assert pc.service.config["prices"]["recent"][0] == ["commodity", 1]


def test_a_spoken_lookup_opens_on_the_answer(price_check):
    pc, fake = price_check
    pc.lookup("quant")  # before the list has arrived: answered once it does
    assert _wait(lambda: pc.entry is not None)
    assert pc.entry.name == "Quantainium" and pc.stack.currentIndex() == 1


def test_offline_with_nothing_saved_says_so(price_check):
    pc, fake = price_check
    fake.down = True
    pc.start_editing()
    assert _wait(lambda: pc.status_label.isVisible())
    assert "can't be reached" in pc.status_label.text()


def _text(pc) -> str:
    from PySide6.QtWidgets import QLabel

    w = pc.scroll.widget()
    return " | ".join(x.text() for x in w.findChildren(QLabel)) if w else ""


@pytest.fixture
def card(price_check):
    from dudecmd.ui.overlays.price_card import PriceCard

    pc, fake = price_check
    c = PriceCard(pc.service, pc.data)
    yield c, fake
    c.dismiss()


def test_a_spoken_lookup_shows_the_quick_card(card):
    c, fake = card
    c.lookup("agri")
    assert c.isVisible()  # straight away, saying it's looking
    assert _wait(lambda: c.tiles[0].value.text() == "12,000")
    assert c.name.text() == "Agricium" and c.tiles[1].value.text() == "6,840"
    assert _wait(lambda: c.tiles[2].value.text() not in ("", "–"))
    assert "from UEX" in c.foot.text()
    assert c.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents) or not c.editing
    c._time_up()
    assert not c.isVisible()


def test_the_small_size_is_part_of_uex_lookup(price_check):
    """One box: the small size sits in UEX Lookup's spot, the full size takes over on
    the same item, and closing it brings the small size back while its lookup is up."""
    from dudecmd.ui.overlays.manager import OverlayManager
    from dudecmd.ui.overlays.price_card import MORE, PriceCard

    pc, fake = price_check
    c = PriceCard(pc.service, pc.data, panel=pc)
    pc.editing_changed.connect(lambda on: c.hide() if on else c.show_when_closed())
    c.lookup("agri")
    assert _wait(lambda: c.tiles[0].value.text() == "12,000")
    full = pc.saved_geometry()
    assert c.geometry().topLeft() == full.topLeft() and c.width() == full.width()
    assert c.more.isVisible() and c.more.text() == MORE
    pc.start_editing()
    pc.show_entry(c.entry)
    assert not c.isVisible() and pc.entry.name == "Agricium"
    assert c._hide.isActive()  # its time keeps running while the full size is open
    pc.stop_editing()
    assert c.isVisible() and c.name.text() == "Agricium"
    c._time_up()
    assert not c.isVisible()
    pc.start_editing()
    c.lookup("agri")  # the full size is open: the small size stays out of the way
    assert not c.isVisible()
    pc.stop_editing()
    c.dismiss()

    m = OverlayManager(pc.service)
    m.register(pc, "UEX Lookup")
    m.register(c, "UEX Lookup", arranged=False)
    assert m.arrangeable() == [pc] and c in m.windows()  # Hide All still covers it
    m.save_layout("Mining")
    assert "price_card" not in m.layouts()["Mining"]


def test_the_card_offers_choices_when_it_isnt_sure(card):
    c, fake = card
    c.lookup("orc helmet")
    assert _wait(lambda: "Did you mean" in c.note.text())
    assert "ORC-mkX" in c.note.text() and c.entry is None


def test_the_card_stays_hidden_under_hide_all(card):
    c, fake = card
    c.suppressed = True
    c.lookup("agri")
    assert not c.isVisible()


def test_saying_price_check_and_a_name_looks_it_up(index, tmp_path):  # noqa: F811
    import numpy as np
    from test_voice import make_pipeline

    from dudecmd.store.commands import Command, CommandSet

    cs = CommandSet([Command("c_01", "ship_general/v_toggle_gear", ["landing gear"])])
    p, sender, _fb = make_pipeline(index, "Price check, quantainium.", cs, tmp_path)
    asked = []
    p.on_price = asked.append
    p.prices_on = True
    d = p.process(np.zeros(16000, np.float32), 0.0)
    assert asked == ["Quantainium"] and d.note == "price check" and not sender.events

    p.engine.text = "Going rate for the laranite?"
    p.process(np.zeros(16000, np.float32), 0.0)
    assert asked[-1] == "laranite"
    asked.pop()

    p.prices_on = False  # turned off: just a command attempt like any other
    p.process(np.zeros(16000, np.float32), 0.0)
    assert asked == ["Quantainium"]


def test_loading_stops_when_uex_stops_answering(price_check):
    pc, fake = price_check
    catalog.load(pc.cache, calls=1)  # only the commodities were saved last time
    fake.down = True
    pc.start_editing()
    assert _wait(lambda: not pc.data.loading)
    assert "Searching the saved list" in pc.status_label.text()
    calls = len(fake.urls)
    assert not _wait(lambda: len(fake.urls) > calls, 0.5)  # no more tries in a loop
    pc.search.setText("quant")
    assert pc.list.count() and pc.list.item(0).data(256).name == "Quantainium"


def test_where_you_are_comes_first(card, price_check):
    c, fake = card
    pc, _fake = price_check
    pc.data.here = "Pyro"
    c.lookup("agri")
    assert _wait(lambda: c.tiles[0].value.text() not in ("", "–"))
    assert c.tiles[0].value.text() == "10,000"  # Rod's Fuel 'N Supplies, the best in Pyro
    pc.start_editing()
    pc.search.setText("agri")
    pc._open_selected()
    assert _wait(lambda: pc.system.count() > 1)
    assert pc.system.currentText() == "Pyro"


def test_a_pinned_result_stays_on_screen(card, price_check):
    c, fake = card
    pc, _ = price_check
    pc.service.config.setdefault("prices", {})["enabled"] = True
    pc.start_editing()
    assert _wait(lambda: pc.catalog is not None and pc.catalog.complete)
    pc.search.setText("agri")
    pc._open_selected()
    assert _wait(lambda: pc.tiles[0].value.text() == "12,000")
    assert pc.pin.text() == "Pin"
    pc.pin.click()
    assert pc.pin.text() == "Unpin" and pc.service.config["prices"]["pinned"] == ["commodity", 1]
    assert _wait(lambda: c.isVisible() and c.tiles[0].value.text() == "12,000")
    assert c.showing_pin and not c._hide.isActive()  # no timer: it stays
    assert "Pinned" in c.foot.text() and c.status == "shown"

    c.lookup("venture")  # a spoken lookup goes over it for a while
    assert _wait(lambda: c.name.text() == "Venture Helmet White")
    assert c._hide.isActive()
    c._time_up()
    assert c.isVisible() and c.name.text() == "Agricium" and c.showing_pin

    pc.back()
    pc.search.setText("")
    assert "Pinned" in pc.list.itemWidget(pc.list.item(0)).findChildren(QLabel)[1].text()
    pc._open_selected()
    pc.pin.click()  # Unpin
    assert not c.isVisible() and pc.service.config["prices"]["pinned"] is None


def test_the_pin_comes_back_at_start_without_asking_uex(card, price_check):
    c, fake = card
    pc, _ = price_check
    pc.service.config.setdefault("prices", {})["enabled"] = True
    catalog.load(pc.cache, calls=9)
    pc.cache.get("commodities_prices", id_commodity=1)
    pc.service.config["prices"]["pinned"] = ["commodity", 1]
    calls = len(fake.urls)
    c.show_pinned()
    assert c.isVisible() and c.name.text() == "Agricium"
    assert c.tiles[0].value.text() == "12,000"
    assert len(fake.urls) == calls  # what's stored, no call

    pc.service.config["prices"]["enabled"] = False  # turned off: the pin goes too
    c.show_pinned()
    assert not c.isVisible()


def test_vehicles_show_where_to_buy_and_rent(price_check, card):
    pc, fake = price_check
    c, _ = card
    pc.start_editing()
    assert _wait(lambda: pc.catalog is not None and pc.catalog.complete)
    pc.search.setText("cutlass")
    assert pc.list.item(0).data(256).name == "Drake Cutlass Black"
    pc._open_selected()
    assert pc.kind.text() == "Ship" and not pc.tiles[2].isVisible()
    assert _wait(lambda: pc.tiles[0].value.text() not in ("", "–"))
    head = pc.tiles[0].heading.text()  # its price is old (the fixture's date): said
    assert head.startswith("Cheapest · ") and head.endswith(" days old")
    assert pc.tiles[1].heading.text().startswith("Rent from")
    assert _wait(lambda: pc.tiles[1].value.text() not in ("", "–"))
    assert pc.tiles[0].value.text() == "2.01M"
    pc.tiles[1].click()
    assert pc.view == "rent" and _wait(lambda: "Where to rent" == pc.section.text())
    assert "Traveler" in _text(pc) or "Baijini" in _text(pc)
    assert not any("marketplace" in u for u in fake.urls)  # vehicles have no player market

    c.lookup("cutlass black")
    assert _wait(lambda: c.tiles[1].value.text() not in ("", "–"))
    assert c.name.text() == "Drake Cutlass Black" and not c.tiles[2].isVisible()


def test_a_missing_answer_holds_back_nothing_else(uex):
    fake, client, cache, now = uex
    with pytest.raises(api.UexError) as e:
        client.get("commodities_prices", id_commodity=999)  # no such thing: a 404
    assert str(e.value) == api.NOTHING and client.quiet_until == 0
    assert client.get("commodities").data  # the next one goes straight through
    fake.status = 503
    with pytest.raises(api.UexError) as e:
        client.get("categories")
    assert str(e.value) == api.OFFLINE and client.quiet_until > now[0]
    with pytest.raises(api.UexError) as e:
        client.get("categories")  # backing off, and it says why: not "slow down"
    assert str(e.value) == api.OFFLINE


def test_amount_trade_run_and_old_prices():
    import time

    from dudecmd.market import results

    now = time.time()
    rows = [
        {"terminal_name": "A", "star_system_name": "Stanton", "price_buy": 100, "scu_buy": 900,
         "date_modified": now},
        {"terminal_name": "B", "star_system_name": "Stanton", "price_buy": 90, "scu_buy": 50,
         "date_modified": now},
        {"terminal_name": "C", "star_system_name": "Stanton", "price_sell": 200,
         "scu_sell_stock": 99, "date_modified": now - 3 * 86400},
        {"terminal_name": "D", "star_system_name": "Stanton", "price_sell": 180,
         "scu_sell_stock": 450, "date_modified": now},
    ]  # fmt: skip
    t = results.trade(rows)
    assert (t.buy.terminal, t.sell.terminal, t.margin) == ("B", "C", 110)
    t = results.trade(rows, need=300)  # B has only 50, C takes only 99
    assert (t.buy.terminal, t.sell.terminal, t.margin) == ("A", "D", 80)
    assert results.old_note(results.places(rows, "sell")[0]) == "3 days old"
    assert results.old_note(results.places(rows, "sell", need=300)[0]) == ""
    assert results.trade(rows, need=1000) is None  # nowhere has that much


def test_one_reason_for_every_tile_is_said_once(card):
    from dudecmd.market.api import NOTHING, UexError
    from dudecmd.ui.overlays.price_data import resources

    c, fake = card
    c.lookup("agri")
    assert _wait(lambda: c.tiles[0].value.text() == "12,000")
    # Every answer in first: a late one would land after the made-up ones below.
    want = {k for k in resources(c.entry) if k != "listings"}
    assert _wait(lambda: set(c.answers) >= want)
    c.answers = {k: UexError(NOTHING) for k in c.answers}
    c._render()
    assert c.note.text() == NOTHING and not c.note.isHidden()
    assert all(t.isHidden() for t in c.tiles)


def test_clear_starts_uex_lookup_again(price_check):
    """Clear: no search, no result open, any amount, and the recent ones listed."""
    pc, fake = price_check
    pc.start_editing()
    assert _wait(lambda: pc.catalog is not None and pc.catalog.complete)
    assert not pc.clear_button.isEnabled()  # nothing to clear yet
    pc.search.setText("agri")
    assert pc.clear_button.isEnabled()
    pc._open_selected()
    assert _wait(lambda: pc.entry is not None)
    pc.amount.setValue(50)
    pc.clear()
    assert pc.search.text() == "" and pc.entry is None and pc.stack.currentIndex() == 0
    assert pc.amount.value() == 0 and not pc.clear_button.isEnabled()


def test_uex_says_click_to_type_when_windows_keeps_the_keys_with_the_game(price_check, monkeypatch):
    """Opened by voice, a hotkey or a macro pad button, Windows can refuse to give it the
    keyboard. Then it says so and shows no cursor, so a word isn't typed into the game;
    a click in the box takes the keys."""
    from dudecmd import system
    from dudecmd.ui.overlays import panel

    pc, fake = price_check
    monkeypatch.setattr(panel, "_real_windows", lambda: True)
    monkeypatch.setattr(system, "take_foreground", lambda h: False)
    pc.start_editing()
    assert pc.editing and not pc.has_keys
    assert pc.search.placeholderText() == "Click here to type"
    assert not pc.search.hasFocus()
    monkeypatch.setattr(system, "take_foreground", lambda h: True)
    pc.take_keys()  # what a click in the box does
    assert pc.has_keys and pc.search.placeholderText() != "Click here to type"
    pc.stop_editing()


def test_better_in_another_system_is_noted():
    from dudecmd.ui.overlays.price_data import summarize

    rows = [
        {"terminal_name": "TDD", "star_system_name": "Stanton", "price_sell": 90, "price_buy": 70},
        {"terminal_name": "Ruin", "star_system_name": "Pyro", "price_sell": 102, "price_buy": 75},
    ]
    far = results.better_elsewhere(rows, "sell", "Stanton")
    assert far is not None and far.system == "Pyro" and far.price == 102
    assert results.better_elsewhere(rows, "buy", "Stanton") is None  # Stanton is cheapest
    assert results.better_elsewhere(rows, "sell", "Pyro") is None  # Pyro is best
    assert results.better_elsewhere(rows, "sell", "") is None  # no system chosen
    assert results.better_elsewhere(rows, "sell", "Nyx") is None  # nothing there: no note

    from dudecmd.ui.overlays.price_data import elsewhere

    class Ans:
        data = rows

    e = catalog.Entry("commodity", 1, "Agricium")
    answers = {"shops": Ans()}
    tiles = {t[0]: t for t in summarize(e, answers, "Stanton", fallback=True)}
    assert tiles["sell"][4] == "TDD"  # the tile keeps your system's best
    assert elsewhere(e, answers, "Stanton") == "Sells for more in Pyro: 102 at Ruin."
    assert elsewhere(e, answers, "Pyro") == "Cheaper in Stanton: 70 at TDD."
    assert elsewhere(e, answers, "") == ""
