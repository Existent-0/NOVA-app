"""The UEX Lookup overlay (spec 7B.5, 7B.6, F3 to F5). Overlay only (Q16).

An overlay you can click (PanelOverlay). Type to search the local list of commodities and
items, then pick one. Three tiles sum it up (best place to sell, cheapest place to buy,
what players ask) and each tile opens its full list below, in aligned columns with how old
every price is. The footer credits UEX.

UEX is asked only while UEX Lookup is open or a price was asked for (`PriceData`).
"""

from __future__ import annotations

import time
import webbrowser

from PySide6.QtCore import QEvent, QRect, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from dudecmd.market import results
from dudecmd.market.api import SITE, UexError, page_url
from dudecmd.market.catalog import Entry
from dudecmd.ui.overlays.panel import GRIP, PanelOverlay
from dudecmd.ui.overlays.price_data import (
    ANSWER_FOR,
    NONE_TEXT,
    VIEWS,
    PriceData,
    elsewhere,
    prices_cfg,
    resources,
    summarize,
)
from dudecmd.ui.overlays.price_parts import (
    ResultRow,
    Tile,
    listings_table,
    places_table,
    rates_table,
)
from dudecmd.ui.widgets.common import PALETTE, label

ROWS = 25  # places shown per list
CAUTION = (
    "UEX prices are reported by players. They're usually close, but can be days old or "
    "wrong, and shops change their prices. Check the terminal before a big trade."
)
ALL_SYSTEMS = "All systems"
__all__ = ["PriceCheck", "prices_cfg"]


SEARCH_HINT = "Search commodities, items and ships"


class PriceCheck(PanelOverlay):
    MIN_W, MIN_H = 460, 340
    DEFAULT = QRect(80, 120, 560, 560)

    def __init__(self, service, data: PriceData | None = None, parent=None, **kw):
        super().__init__(service, "prices", "UEX Lookup", parent)
        self.data = data or PriceData(service, kw.get("client"), kw.get("cache"))
        self.data.keep_loading = lambda: self.editing
        self.data.catalog_changed.connect(self._catalog_changed)
        self.data.status.connect(self._say)
        self.entry: Entry | None = None
        self.view = ""
        self.answers: dict[str, object] = {}  # "shops" | "players" | "listings" -> Answer
        self.setAccessibleName("UEX Lookup")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(GRIP + 4, GRIP, GRIP + 4, GRIP + 2)
        lay.setSpacing(8)
        self.bar = QFrame()
        self.bar.setObjectName("noteBar")
        bl = QHBoxLayout(self.bar)
        bl.setContentsMargins(6, 2, 2, 2)
        title = QLabel("UEX Lookup")
        title.setObjectName("noteTitle")
        title.setCursor(Qt.CursorShape.SizeAllCursor)
        bl.addWidget(title, 1)
        bl.addWidget(self.opacity_button())
        close = QPushButton("✕")
        close.setObjectName("noteTool")
        close.setFixedSize(28, 26)
        close.setToolTip("Close (Esc)")
        close.setAccessibleName("Close UEX Lookup")
        close.clicked.connect(self.stop_editing)
        bl.addWidget(close)
        lay.addWidget(self.bar)

        self.search = QLineEdit()
        self.search.setObjectName("priceSearch")
        self.search.setPlaceholderText(SEARCH_HINT)
        self.search.setAccessibleName("Search commodities, items and ships")
        self.search.textChanged.connect(self._typed)
        self.search.textChanged.connect(lambda _t: self._clear_sync())
        self.search.returnPressed.connect(self._open_selected)
        self.search.installEventFilter(self)
        self.clear_button = QPushButton("Clear")
        self.clear_button.setObjectName("boardAction")
        self.clear_button.setToolTip("Clear the search and start again")
        self.clear_button.setAccessibleName("Clear UEX Lookup")
        self.clear_button.clicked.connect(self.clear)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.search, 1)
        row.addWidget(self.clear_button)
        lay.addLayout(row)
        self.status_label = label("", "muted", wrap=True)
        self.status_label.setVisible(False)
        lay.addWidget(self.status_label)
        self.caution = QFrame()
        self.caution.setObjectName("priceCaution")
        ch = QHBoxLayout(self.caution)
        ch.setContentsMargins(10, 8, 8, 8)
        ch.setSpacing(10)
        ch.addWidget(label(CAUTION, "warnText", wrap=True), 1)
        seen = QPushButton("Got It")
        seen.setObjectName("boardAction")
        seen.clicked.connect(self._caution_seen)
        ch.addWidget(seen, 0, Qt.AlignmentFlag.AlignVCenter)
        self.caution.setVisible(not self.cfg.get("caution_seen"))
        lay.addWidget(self.caution)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._results_page())
        self.stack.addWidget(self._detail_page())
        lay.addWidget(self.stack, 1)

        rule = QFrame()
        rule.setObjectName("priceRule")
        rule.setFixedHeight(1)
        lay.addWidget(rule)
        foot = QHBoxLayout()
        foot.setContentsMargins(2, 0, 2, 0)
        credit = QLabel(
            f'Prices from <a href="{SITE}" style="color:{PALETTE["accent_light"]}">UEX</a> '
            "are community reported and may be incorrect."
        )
        credit.setToolTip(CAUTION)
        credit.setWordWrap(True)  # large text: wraps rather than cuts off
        credit.setObjectName("priceFoot")
        credit.setTextFormat(Qt.TextFormat.RichText)
        credit.setOpenExternalLinks(True)
        foot.addWidget(credit, 1)
        self.updated = QLabel()
        self.updated.setObjectName("priceFoot")
        foot.addWidget(self.updated)
        lay.addLayout(foot)
        self.footer = credit

        self.drag_by(self.bar, title)
        self._set_interactive(False)
        self.setGeometry(self.saved_geometry())
        self._clear_sync()

    def _results_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("priceBody")
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        self.list_heading = label("", "tableHeading")
        v.addWidget(self.list_heading)
        self.list = QListWidget()
        self.list.setObjectName("priceList")
        self.list.setAccessibleName("Results")
        self.list.itemActivated.connect(self._open_item)
        self.list.itemClicked.connect(self._open_item)
        v.addWidget(self.list, 1)
        self.empty = label(
            "Type a commodity, item or ship, like Quantainium, P8-SC or Cutlass Black. Or say "
            "“price check” and the name.",
            "muted",
            wrap=True,
        )
        v.addWidget(self.empty)
        self.spare = QWidget()  # takes the height when the list is hidden
        v.addWidget(self.spare, 1)
        return page

    def _detail_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("priceBody")
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(8)
        back = QPushButton("←")
        back.setObjectName("priceBack")
        back.setFixedSize(30, 30)
        back.setToolTip("Back to the results")
        back.setAccessibleName("Back to the results")
        back.clicked.connect(self.back)
        head.addWidget(back, 0, Qt.AlignmentFlag.AlignTop)
        names = QVBoxLayout()
        names.setSpacing(0)
        self.name = label("", "priceName", wrap=True)
        self.kind = label("", "tableHeading")
        names.addWidget(self.name)
        names.addWidget(self.kind)
        head.addLayout(names, 1)
        self.pin = QPushButton("Pin")
        self.pin.setObjectName("boardAction")
        self.pin.setToolTip("Keeps this one on screen while you play, as a small card")
        self.pin.clicked.connect(self._toggle_pin)
        head.addWidget(self.pin, 0, Qt.AlignmentFlag.AlignTop)
        self.open_uex = QPushButton("Open on UEX")
        self.open_uex.setObjectName("boardAction")
        self.open_uex.setToolTip("Opens its page on uexcorp.space in your browser")
        self.open_uex.clicked.connect(self._open_on_uex)
        head.addWidget(self.open_uex, 0, Qt.AlignmentFlag.AlignTop)
        v.addLayout(head)

        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self.tile_group = QButtonGroup(self)
        self.tiles: list[Tile] = []
        for n in range(3):
            t = Tile("")
            t.clicked.connect(lambda _=False, n=n: self._pick_view(n))
            self.tile_group.addButton(t)
            self.tiles.append(t)
            tiles.addWidget(t)
        v.addLayout(tiles)

        section = QHBoxLayout()
        section.setSpacing(8)
        self.section = label("", "priceSection")
        section.addWidget(self.section)
        self.count = label("", "muted")
        section.addWidget(self.count)
        section.addStretch(1)
        self.system = QComboBox()
        self.system.setAccessibleName("Star system")
        self.system.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.system.currentTextChanged.connect(lambda _t: self._render())
        self.amount = QSpinBox()
        self.amount.setRange(0, 100_000)
        self.amount.setSingleStep(10)
        self.amount.setSuffix(" SCU")
        self.amount.setSpecialValueText("Any amount")
        self.amount.setAccessibleName("How much you're trading, in SCU")
        self.amount.setToolTip(
            "How much you're buying or selling. Places that can't take it all drop off the list."
        )
        self.amount.valueChanged.connect(lambda _n: self._render())
        self.amount.valueChanged.connect(lambda _n: self._clear_sync())
        section.addWidget(self.amount)
        section.addWidget(self.system)
        v.addLayout(section)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("boardScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.viewport().setAutoFillBackground(False)
        v.addWidget(self.scroll, 1)
        return page

    # -- the panel's side --
    @property
    def cfg(self) -> dict:
        return prices_cfg(self.service.config).setdefault("overlay", {})

    @property
    def status(self) -> str:
        return "idle"  # closed, it's hidden; Hide All brings nothing back

    @property
    def client(self):
        return self.data.client

    @property
    def cache(self):
        return self.data.cache

    @property
    def catalog(self):
        return self.data.catalog

    def opened(self) -> None:
        self.data.ensure_catalog()
        if self.data.pinned() is not None:
            self.data.pin_changed.emit()  # open: a good moment to bring the pin up to date
        if self.has_keys:  # no cursor while the game has the keyboard: it would mislead
            self.search.setFocus()
            self.search.selectAll()
        if not self.search.text() and self.entry is None:
            self._show_recent()

    def geometry_kept(self) -> None:
        self.data.save()

    # -- looking things up --
    def lookup(self, words: str) -> None:
        """Open on the answer, or on the choices when it isn't clear."""
        self.start_editing()
        self.entry = None
        self.stack.setCurrentIndex(0)
        self.search.blockSignals(True)
        self.search.setText(words)
        self.search.blockSignals(False)
        self._say("")

        def answered(entry, hits):
            if self.search.text() != words:
                return  # the player typed something else meanwhile
            if entry is not None:
                self.show_entry(entry)
            else:
                self._typed(words)
                if not hits:
                    self._say(f"Nothing called “{words}” on UEX. Try another name.")

        self.data.resolve(words, answered)

    def _catalog_changed(self) -> None:
        if self.stack.currentIndex() == 0 and self.isVisible():
            self._typed(self.search.text())

    def _typed(self, text: str) -> None:
        self._active()
        if self.stack.currentIndex() == 1 and text:
            self.entry = None
            self.stack.setCurrentIndex(0)
        if not text.strip():
            self._show_recent()
            return
        hits = self.data.index.search(text)
        self._fill([h.entry for h in hits])
        n = len(hits)
        self.list_heading.setText(f"{n} match{'es' if n != 1 else ''}" if n else "No matches")
        self.list_heading.setVisible(True)
        self.empty.setVisible(False)

    def _fill(self, entries: list[Entry], pinned: Entry | None = None) -> None:
        self.list.clear()
        for e in entries:
            group = f"Pinned · {e.group}" if pinned is not None and e == pinned else e.group
            it = QListWidgetItem()
            it.setData(Qt.ItemDataRole.UserRole, e)
            it.setToolTip(f"{e.name}, {group}")
            it.setData(Qt.ItemDataRole.AccessibleTextRole, f"{e.name}, {group}")
            row = ResultRow(e.name, group)
            it.setSizeHint(row.sizeHint())
            self.list.addItem(it)
            self.list.setItemWidget(it, row)
        if self.list.count():
            self.list.setCurrentRow(0)
        self.list.setVisible(bool(self.list.count()))
        self.spare.setVisible(not self.list.count())

    def _show_recent(self) -> None:
        pinned = self.data.pinned()
        recent = [e for e in self.data.recent() if e != pinned]
        if pinned is not None:
            recent.insert(0, pinned)
        self._fill(recent, pinned)
        self.list_heading.setText("Recent")
        self.list_heading.setVisible(bool(recent))
        self.empty.setVisible(not recent)

    def _open_item(self, it) -> None:
        self.show_entry(it.data(Qt.ItemDataRole.UserRole))

    def _open_selected(self) -> None:
        it = self.list.currentItem() or (self.list.item(0) if self.list.count() else None)
        if it is not None:
            self._open_item(it)

    def keys_refused(self) -> None:
        """Windows kept the keyboard with the game (it can, when this opened by voice, a
        hotkey or a macro pad button): say so in the box, so nothing is typed into the
        game by mistake."""
        self.search.setPlaceholderText("Click here to type")

    def take_keys(self) -> None:
        super().take_keys()
        if self.has_keys:
            self.search.setPlaceholderText(SEARCH_HINT)
            self.search.setFocus()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt override
        if obj is self.search and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up) and self.list.count():
                row = self.list.currentRow() + (1 if event.key() == Qt.Key.Key_Down else -1)
                self.list.setCurrentRow(max(0, min(row, self.list.count() - 1)))
                return True
            self._active()
        return super().eventFilter(obj, event)

    def clear(self) -> None:
        """Back to the start: no search, no result open, and any amount."""
        self.entry = None
        self.stack.setCurrentIndex(0)
        self.updated.setText("")
        self.amount.setValue(0)
        self._say("")
        self.search.clear()  # shows the recent ones
        self._typed("")
        self.search.setFocus()
        self._clear_sync()

    def _clear_sync(self) -> None:
        self.clear_button.setEnabled(
            bool(self.search.text()) or self.entry is not None or self.amount.value() > 0
        )

    def back(self) -> None:
        self.entry = None
        self.stack.setCurrentIndex(0)
        self.search.setFocus()
        self.updated.setText("")
        self._typed(self.search.text())

    # -- one entry --
    def show_entry(self, e: Entry) -> None:
        if e is None:
            return
        self._active()
        self.entry = e
        self._clear_sync()
        self.data.remember(e)
        self.name.setText(e.name)
        self.kind.setText(e.group)
        self._pin_text()
        views = VIEWS[e.kind]
        for n, t in enumerate(self.tiles):
            t.setVisible(n < len(views))
            if n < len(views):
                t.heading.setText(views[n][1])
        self.answers = {}
        self.system.blockSignals(True)
        self.system.clear()
        self.system.addItem(ALL_SYSTEMS)
        self.system.blockSignals(False)
        self.stack.setCurrentIndex(1)
        for key in resources(e):
            if key != "listings":  # only on request
                self._fetch(key)
        if "players" not in resources(e):
            self.answers["players"] = "none"
        self._pick_view(0)

    def _pick_view(self, n: int) -> None:
        self._active()
        self.tiles[n].setChecked(True)
        self.view = VIEWS[self.entry.kind][n][0]
        self.scroll.verticalScrollBar().setValue(0)
        self._render()

    def _fetch(self, key: str) -> None:
        req = resources(self.entry).get(key)
        if req is None:
            self.answers[key] = "none"
            return
        self.answers[key] = None  # on its way
        entry = self.entry

        def done(answer):
            if entry is not self.entry:
                return  # the player moved on
            self.answers[key] = answer
            self._active()
            self._render()

        self.data.fetch(req[0], req[1], done)

    def _system(self) -> str:
        chosen = self.system.currentText()
        return "" if chosen in ("", ALL_SYSTEMS) else chosen

    @staticmethod
    def _ok(answer):
        return answer if answer is not None and not isinstance(answer, (UexError, str)) else None

    def _render(self) -> None:
        if self.entry is None:
            return
        ok_shops = self._ok(self.answers.get("shops"))
        if ok_shops is not None and self.system.count() <= 1:
            names = results.systems(ok_shops.data)
            if len(names) > 1:
                self.system.blockSignals(True)
                self.system.addItems(names)
                if self.data.here in names:  # start where you are (from the game log)
                    self.system.setCurrentText(self.data.here)
                self.system.blockSignals(False)
        system = self._system()
        commodity = self.entry.kind == "commodity"
        need = self.amount.value() if commodity else 0
        for t, (_v, heading, value, unit, sub) in zip(
            self.tiles, summarize(self.entry, self.answers, system, need=need), strict=False
        ):
            t.heading.setText(heading)
            t.show_value(value, unit, sub)

        body = QWidget()
        body.setObjectName("priceBody")
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 4, 0)
        v.setSpacing(8)
        if self.view in ("sell", "buy"):
            run = self._trade(ok_shops, system, need)
            if run:
                v.addWidget(label(run, "priceTrade", wrap=True))
        far = elsewhere(self.entry, self.answers, system, need) if self.view != "players" else ""
        if far:
            v.addWidget(label(far, "priceTrade", wrap=True))
        title = next(x[2] for x in VIEWS[self.entry.kind] if x[0] == self.view)
        self.section.setText(title)
        self.count.setText("")
        self.system.setVisible(self.view != "players" and self.system.count() > 1)
        self.amount.setVisible(commodity and self.view in ("sell", "buy"))
        answer = self.answers.get(ANSWER_FOR.get(self.view, "shops"))
        if answer is None:
            v.addWidget(label("Asking UEX.", "muted"))
        elif isinstance(answer, str):
            v.addWidget(label("UEX has no player market for it.", "muted", wrap=True))
        elif isinstance(answer, UexError):
            v.addWidget(label(str(answer), "warnText", wrap=True))
        elif self.view == "players":
            self._players(v, answer)
        else:
            self._places(v, answer)
        v.addStretch(1)
        bar = self.scroll.verticalScrollBar().value()
        # The old contents may hold the box or button being clicked right now: delete
        # them once the click is over. setWidget alone deletes at once, inside the click,
        # and Qt crashes.
        old = self.scroll.takeWidget()
        self.scroll.setWidget(body)
        if old is not None:
            old.hide()
            old.deleteLater()
        self.scroll.verticalScrollBar().setValue(bar)
        self._footer(self._ok(answer))

    def _trade(self, shops, system: str, need: int) -> str:
        """A commodity's run, in one line: buy here, sell there, what it makes."""
        t = (
            results.trade(shops.data, system, need)
            if shops and self.entry.kind == "commodity"
            else None
        )
        if t is None:
            return ""
        where = "" if system else f" in {t.buy.system}"
        text = (
            f"Best run{where}: buy at {t.buy.where} ({results.amount(t.buy.price)}), sell at "
            f"{t.sell.where} ({results.amount(t.sell.price)}). "
            f"{results.amount(t.margin)} aUEC profit a SCU"
        )
        if need:
            text += f", {results.money(t.margin * need)} on {need:,} SCU"
        return text + "."

    def _caution_seen(self) -> None:
        self.cfg["caution_seen"] = True
        self.caution.setVisible(False)
        self.data.save()

    def _places(self, v, ans) -> None:
        system = self._system()
        need = self.amount.value() if self.entry.kind == "commodity" else 0
        rows = results.places(ans.data, self.view, system, need)
        where = f" in {system}" if system else ""
        if need:
            where += f" for {need:,} SCU"
        if not rows:
            text = f"{NONE_TEXT[self.view]}{where}, as far as UEX knows."
            v.addWidget(label(text, "muted", wrap=True))
            return
        self.count.setText(f"{len(rows)} place{'s' if len(rows) != 1 else ''}")
        v.addWidget(places_table(rows, self.view, self.entry.kind, system, ROWS))
        if len(rows) > ROWS:
            v.addWidget(label(f"The best {ROWS} shown. Open on UEX for the rest.", "muted"))

    def _players(self, v, ans) -> None:
        rates = results.rates(ans.data)
        if not rates:
            v.addWidget(label("No player has listed it on UEX lately.", "muted", wrap=True))
        else:
            v.addWidget(rates_table(rates))
        row = QHBoxLayout()
        row.addWidget(label("Listings now", "priceSection"))
        row.addStretch(1)
        asked = "listings" in self.answers
        if not asked:
            more = QPushButton("Show Listings")
            more.setObjectName("boardAction")
            more.setToolTip("Asks UEX for the listings up right now")
            more.clicked.connect(lambda: (self._fetch("listings"), self._render()))
            row.addWidget(more)
        v.addLayout(row)
        if not asked:
            return
        live = self.answers.get("listings")
        if live is None:
            v.addWidget(label("Asking UEX.", "muted"))
        elif isinstance(live, UexError):
            v.addWidget(label(str(live), "warnText", wrap=True))
        elif not isinstance(live, str):
            shown = results.listings(live.data)
            if shown:
                v.addWidget(listings_table(shown, ROWS, self._until))
            else:
                v.addWidget(label("No listings up right now.", "muted"))

    @staticmethod
    def _until(epoch: int) -> str:
        left = epoch - time.time()
        if left <= 0:
            return "soon"
        if left < 36 * 3600:
            return f"{max(1, round(left / 3600))} h"
        return f"{round(left / 86400)} d"

    def _footer(self, ans=None) -> None:
        if ans is None:
            self.updated.setText("")
            return
        text = f"Asked UEX {results.age(ans.age_s())}"
        self.updated.setToolTip(ans.error or "")
        if ans.error:
            text += ", offline"
        self.updated.setText(text)

    def _pin_text(self) -> None:
        on = self.entry is not None and self.data.pinned() == self.entry
        self.pin.setText("Unpin" if on else "Pin")
        self.pin.setToolTip(
            "Takes the card off the screen"
            if on
            else "Keeps this one on screen while you play, as a small card"
        )

    def _toggle_pin(self) -> None:
        if self.entry is None:
            return
        self._active()
        on = self.data.pinned() == self.entry
        self.data.set_pinned(None if on else self.entry)
        self._pin_text()

    def _open_on_uex(self) -> None:
        if self.entry is not None:
            webbrowser.open(page_url(self.entry.kind, self.entry.slug))

    def _say(self, text: str) -> None:
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))
