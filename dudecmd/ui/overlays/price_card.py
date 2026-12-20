"""UEX Lookup's small size (spec Epic F): say "price check quantainium" and UEX Lookup
opens small, with the three numbers that matter, then hides itself.

It isn't an overlay of its own: it sits in UEX Lookup's spot, at UEX Lookup's width, and
has no box in Arrange All. The UEX Lookup key opens the full size on the same item;
closing that brings the small size back while its lookup is still up. Passive like the
pinned board: it never takes the mouse or the keyboard, so it never pulls you out of
the game.
"""

from __future__ import annotations

from PySide6.QtCore import QRect, QTimer
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout

from dudecmd.market import results
from dudecmd.market.api import NOTHING, UexError
from dudecmd.market.catalog import Entry
from dudecmd.ui.overlays.panel import PanelOverlay
from dudecmd.ui.overlays.price_data import (
    VIEWS,
    PriceData,
    elsewhere,
    prices_cfg,
    resources,
    summarize,
)
from dudecmd.ui.overlays.price_parts import Elided, Tile
from dudecmd.ui.widgets.common import label

SHOW_S = 15  # how long the small size stays up
MORE = "Press your UEX Lookup key for every place to buy and sell."
CHOICES = 3


class PriceCard(PanelOverlay):
    MIN_W, MIN_H = 380, 150
    DEFAULT = QRect(80, 520, 520, 176)
    FOOT_GAP = 6  # on top of the layout's spacing, so the footer doesn't touch the tiles

    def __init__(self, service, data: PriceData, parent=None, *, panel=None) -> None:
        super().__init__(service, "price_card", "UEX Lookup", parent)
        self.data = data
        self.panel = panel  # the full size: the small size takes its spot
        self.entry: Entry | None = None
        self.answers: dict[str, object] = {}
        self.words = ""
        self.showing_pin = False
        self.setAccessibleName("UEX Lookup, small")
        data.pin_changed.connect(lambda: self.show_pinned(fetch=True))
        self._hide = QTimer(self)
        self._hide.setSingleShot(True)
        self._hide.timeout.connect(self._time_up)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(8)
        title = label("UEX Lookup", "noteTitle")
        lay.addWidget(title)
        head = QHBoxLayout()
        self.name = Elided("", "priceName")
        head.addWidget(self.name, 1)
        self.kind = label("", "tableHeading")
        head.addWidget(self.kind)
        lay.addLayout(head)
        self.tiles_row = QHBoxLayout()
        self.tiles_row.setSpacing(8)
        self.tiles = [Tile("", tab=False) for _ in range(3)]
        for t in self.tiles:
            self.tiles_row.addWidget(t)
        lay.addLayout(self.tiles_row)
        self.far = label("", "priceTrade", wrap=True)  # a better price in another system
        self.far.setVisible(False)
        lay.addWidget(self.far)
        self.note = label("", "muted", wrap=True)
        lay.addWidget(self.note)
        self.foot = Elided("", "priceFoot")
        lay.addSpacing(self.FOOT_GAP)
        lay.addWidget(self.foot)
        self.more = label(MORE, "priceFoot")
        lay.addWidget(self.more)
        lay.addStretch(1)
        self._set_interactive(False)
        self.setGeometry(self.saved_geometry())

    @property
    def cfg(self) -> dict:
        return prices_cfg(self.service.config).setdefault("card_overlay", {})

    def saved_geometry(self) -> QRect:
        """UEX Lookup's top-left corner and width; its own height."""
        if self.panel is None:
            return super().saved_geometry()
        g = self.panel.saved_geometry()
        return self.fit(QRect(g.x(), g.y(), max(self.MIN_W, g.width()), self.DEFAULT.height()))

    def _full_open(self) -> bool:
        return self.panel is not None and (self.panel.editing or self.panel.arranging)

    @property
    def status(self) -> str:
        return "shown" if self.isVisible() and not self.arranging else "idle"

    def start_editing(self) -> None:
        """Never clickable: only Arrange All moves it."""

    def show_when_closed(self) -> None:
        """The full size closed: back to small while the lookup is up, else the pin."""
        if self._hide.isActive() and self.entry is not None:
            self._show(timed=False)  # its time keeps running
            return
        self.show_pinned(fetch=False)

    def _on(self) -> bool:
        return bool(prices_cfg(self.service.config).get("enabled"))

    # -- the pin --
    def show_pinned(self, fetch: bool = False) -> None:
        """Show the pinned result, if there is one; hide when there isn't."""
        e = self.data.pinned() if self._on() else None
        if self._full_open():
            if e is None:
                self.showing_pin = False
            self.hide()  # one box: the full size is showing
            return
        if e is None:
            self.showing_pin = False
            if not self._hide.isActive() and not self.arranging:
                self.hide()
            return
        if self._hide.isActive():
            return  # after the lookup that's up
        self.show_entry(e, remember=False, fetch=fetch, pinned=True)

    # -- a lookup --
    def lookup(self, words: str) -> None:
        self.showing_pin = False
        self.words = words
        self.entry = None
        self.answers = {}
        self._head(f"“{words}”", "")
        self.foot.setText("")
        self._tiles_visible(False)
        self.note.setText("Looking it up.")
        self._show()

        def answered(entry, hits):
            if self.words != words:
                return  # a newer lookup
            if entry is not None:
                self.show_entry(entry)
                return
            if hits:
                names = ", ".join(h.entry.name for h in hits[:CHOICES])
                self.note.setText(
                    f"Did you mean {names}? Say “price check” and the full name, or open "
                    "UEX Lookup to pick one."
                )
            else:
                self.note.setText("Nothing by that name on UEX. Try another name.")
            self._show()

        self.data.resolve(words, answered)

    def show_entry(
        self, e: Entry, *, remember: bool = True, fetch: bool = True, pinned: bool = False
    ) -> None:
        self.entry = e
        self.answers = {}
        self.showing_pin = pinned
        self.more.setVisible(not pinned)
        if remember:
            self.data.remember(e)
        self._head(e.name, e.group)
        self.note.setText("")
        self.note.setVisible(False)
        self._tiles_visible(True)
        views = VIEWS[e.kind]
        for n, t in enumerate(self.tiles):
            t.setVisible(n < len(views))
            if n < len(views):
                t.heading.setText(views[n][1])
                t.show_value("", "", "Asking UEX")
        for key, req in resources(e).items():
            if key == "listings":
                continue
            if not fetch:  # the pin at start-up: what's stored, no call
                self.answers[key] = self.data.stored(req[0], req[1]) or UexError(
                    "Open UEX Lookup to update"
                )
                continue

            def done(answer, key=key, e=e):
                if e is not self.entry:
                    return
                self.answers[key] = answer
                self._render()

            self.data.fetch(req[0], req[1], done)
        self._render()
        self._show(timed=not pinned)

    def _render(self) -> None:
        e = self.entry
        if e is None:
            return
        here = self.data.here
        said = summarize(e, self.answers, here, fallback=True, short=True)
        why = {s[4] for s in said if s[0] != "players"}
        if all(s[2] == "–" for s in said) and len(why) == 1 and NOTHING in why:
            self._tiles_visible(False)  # UEX has nothing at all: say it once
            self.note.setText(why.pop())
            return
        self._tiles_visible(True)
        for n, t in enumerate(self.tiles):
            t.setVisible(n < len(said))
        for t, (_v, heading, value, unit, sub) in zip(self.tiles, said, strict=False):
            t.heading.setText(heading)
            t.show_value(value, unit, sub)
        far = elsewhere(e, self.answers, here)
        self.far.setText(far)
        self.far.setVisible(bool(far))
        shops = self.answers.get("shops")
        if shops is not None and not isinstance(shops, (UexError, str)):
            text = f"aUEC from UEX, reported by players, asked {results.age(shops.age_s())}"
            if self.showing_pin:
                text = "Pinned · " + text
            self.foot.setText(text + (", offline" if shops.error else ""))
        self._room()

    # -- showing and hiding --
    def _head(self, name: str, group: str) -> None:
        self.name.setText(name)
        self.kind.setText(group)
        self.foot.setText("Pinned" if self.showing_pin else "From UEX")

    def _room(self) -> None:
        """Tall enough for what it shows: a shorter saved size, or tiles arriving after
        "Looking it up", never squeeze the tiles into the footer."""
        self.layout().activate()
        need = self.layout().minimumSize().height()
        if self.height() < need:
            self.resize(self.width(), need)

    def _tiles_visible(self, on: bool) -> None:
        for t in self.tiles:
            t.setVisible(on)
        if not on:
            self.far.setVisible(False)
        self.note.setVisible(not on)

    def _show(self, timed: bool = True) -> None:
        if timed:
            seconds = float(prices_cfg(self.service.config).get("card_s") or SHOW_S)
            self._hide.start(int(seconds * 1000))
        if self.suppressed or self.arranging or self._full_open():
            return
        if not self.isVisible():
            self.setGeometry(self.saved_geometry())
        self._room()
        self.show()
        self.raise_()

    def _time_up(self) -> None:
        """A lookup's time is up: back to the pin, or away."""
        if self.arranging:
            return
        self._hide.stop()
        self.words = ""
        self.show_pinned(fetch=False)

    def dismiss(self) -> None:
        self._hide.stop()
        self._time_up()

    def arranging_changed(self) -> None:
        if self.arranging and self.entry is None:
            self._head("Quantainium", "Commodity")  # a sample to place
            self._tiles_visible(True)
            for t, (h, v, s) in zip(
                self.tiles,
                (
                    ("Best sell", "88", "Shubin SAL-5, Pyro"),
                    ("Best buy", "–", "No shop sells it"),
                    ("Players ask", "–", "No listings lately"),
                ),
                strict=True,
            ):
                t.heading.setText(h)
                t.show_value(v, "/ SCU" if v != "–" else "", s)
            self._room()
        elif not self.arranging:
            self.words = ""
            self._hide.stop()
            self.hide()
            self.show_pinned(fetch=False)

    def geometry_kept(self) -> None:
        self.data.save()

    def opacity(self) -> float:
        """The small size looks like the full size: UEX Lookup's opacity."""
        return self.panel.opacity() if self.panel is not None else super().opacity()
