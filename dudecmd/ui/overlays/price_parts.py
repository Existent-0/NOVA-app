"""Pieces UEX Lookup and the quick lookup card are built from (spec Epic F).

- `Tile`: a summary box: a small heading, a big price, and where. In UEX Lookup a tile is
  also the tab for its list.
- `Table`: prices in aligned columns, with a heading row and a hairline between rows.
- `ResultRow`: one search result: the name, and its group on the right.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from dudecmd.market import results
from dudecmd.market.results import Place, Rate


def _label(text: str, name: str, *, wrap: bool = False, align=None) -> QLabel:
    w = QLabel(text)
    w.setObjectName(name)
    w.setIndent(0)
    w.setWordWrap(wrap)
    w.setTextFormat(Qt.TextFormat.PlainText)
    if align is not None:
        w.setAlignment(align)
    return w


def repolish(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)


RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter


class Elided(QLabel):
    """One line that ends in "…" when it doesn't fit, with the whole text as a tooltip."""

    def __init__(self, text: str, name: str) -> None:
        super().__init__(text)
        self.setObjectName(name)
        self.setToolTip(text)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(40)

    def setText(self, text: str) -> None:  # noqa: N802 - Qt override
        super().setText(text)
        self.setToolTip(text)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        p = QPainter(self)
        p.setPen(self.palette().color(self.foregroundRole()))
        r = self.contentsRect()
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, r.width())
        p.drawText(r, int(self.alignment() | Qt.AlignmentFlag.AlignVCenter), text)
        p.end()


class Tile(QPushButton):
    """Heading, price, where. Checkable when it's a tab; a plain box on the card."""

    def __init__(self, heading: str, parent=None, *, tab: bool = True) -> None:
        super().__init__(parent)
        self.setObjectName("priceTile")
        self.setCheckable(tab)
        if not tab:
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 7, 10, 8)
        lay.setSpacing(1)
        self.heading = _label(heading, "tileHeading")
        self.value = _label("", "tileValue")
        self.unit = _label("", "tileUnit")
        row = QHBoxLayout()
        row.setSpacing(4)
        row.addWidget(self.value)
        row.addWidget(self.unit, 0, Qt.AlignmentFlag.AlignBottom)
        row.addStretch(1)
        self.sub = Elided("", "tileSub")
        lay.addWidget(self.heading)
        lay.addLayout(row)
        lay.addWidget(self.sub)
        for w in (self.heading, self.value, self.unit, self.sub):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.toggled.connect(self._mark)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override: the labels decide the height
        return self.layout().sizeHint()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(80, self.layout().sizeHint().height())  # never squeezed: the list gives

    def show_value(self, value: str, unit: str = "", sub: str = "") -> None:
        self.value.setText(value)
        self.unit.setText(unit)
        self.unit.setVisible(bool(unit))
        self.sub.setText(sub)
        self.setMinimumHeight(self.layout().sizeHint().height())  # never squeezed
        name = f"{self.heading.text()}: {value} {unit}. {sub}".strip()
        self.setAccessibleName(name)

    def _mark(self, on: bool) -> None:
        # On the tinted fill, muted text is too faint: the labels switch to `text`.
        for w in (self.heading, self.unit, self.sub):
            w.setProperty("on", on)
            repolish(w)


class Table(QFrame):
    """Rows of prices under a heading row. Columns are set per table."""

    def __init__(self, headings: list[tuple[str, Qt.AlignmentFlag]], parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("priceTable")
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(10, 6, 10, 6)
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(5)
        self.align = [a for _h, a in headings]
        for col, (text, align) in enumerate(headings):
            self.grid.addWidget(_label(text, "tableHeading", align=align), 0, col)
        self.grid.setColumnStretch(1, 1)
        self.rows = 0

    def add(self, *cells: QWidget | str) -> None:
        r = self.grid.rowCount()
        rule = QFrame()
        rule.setObjectName("priceRule")
        rule.setFixedHeight(1)
        self.grid.addWidget(rule, r, 0, 1, len(self.align))
        for col, cell in enumerate(cells):
            w = cell if isinstance(cell, QWidget) else _label(cell, "cellText")
            if col == 1:  # the wide column: the cell fills it, and its text ends in "…"
                self.grid.addWidget(w, r + 1, col)
            else:
                self.grid.addWidget(w, r + 1, col, self.align[col])
        self.rows += 1


def price_cell(v: float) -> QLabel:
    return _label(results.amount(v), "cellPrice", align=RIGHT)


def place_cell(title: str, sub: str) -> QWidget:
    w = QWidget()
    w.setObjectName("cell")
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    lay.addWidget(Elided(title, "cellText"))
    if sub:
        lay.addWidget(Elided(sub, "cellSub"))
    return w


def age_cell(epoch: float) -> QLabel:
    text = results.short_age(epoch) or "?"
    fresh = results.freshness(epoch)
    w = _label(text, {"fresh": "ageFresh", "old": "ageOld"}.get(fresh, "cellSub"), align=RIGHT)
    w.setToolTip(
        {
            "fresh": "Reported in the last day",
            "old": "Reported over a week ago: it may have changed",
        }.get(fresh, "When a player last reported it")
    )
    return w


def places_table(rows: list[Place], side: str, kind: str, system: str, limit: int) -> Table:
    unit = "aUEC / SCU" if kind == "commodity" else "aUEC"
    qty = "Demand" if side == "sell" else "Stock"
    heads = [(unit, RIGHT), ("Where", LEFT)]
    if kind == "commodity":
        heads.append((qty, RIGHT))
    heads.append(("Updated", RIGHT))
    t = Table(heads)
    for p in rows[:limit]:
        sub = results.shop(p.terminal) + ("" if system else f" · {p.system}")
        cells = [price_cell(p.price), place_cell(p.where, sub)]
        if kind == "commodity":
            cells.append(_label(f"{p.scu:,} SCU" if p.scu else "?", "cellSub", align=RIGHT))
        cells.append(age_cell(p.updated))
        t.add(*cells)
    return t


def rates_table(rates: list[Rate]) -> Table:
    t = Table([("aUEC", RIGHT), ("Players", LEFT), ("Listings", RIGHT)])
    for r in rates:
        who = "Selling" if r.operation == "sell" else "Buying"
        if r.quality:
            who += f", quality {r.quality}"
        sub = f"7 days {results.amount(r.week)} · 30 days {results.amount(r.month)}"
        n = _label(str(r.listings), "ageOld" if r.thin else "cellSub", align=RIGHT)
        if r.thin:
            n.setText(f"{r.listings} · few")
            n.setToolTip("Few listings: a rough guide")
        t.add(price_cell(r.average), place_cell(who, sub), n)
    return t


def listings_table(rows: list[results.Listing], limit: int, until) -> Table:
    t = Table([("aUEC", RIGHT), ("Listing", LEFT), ("Ends", RIGHT)])
    for x in rows[:limit]:
        what = "Selling" if x.operation == "sell" else "Buying"
        if x.quality:
            what += f", quality {x.quality}"
        sub = " · ".join(s for s in (x.location, x.seller) if s)
        t.add(
            price_cell(x.price),
            place_cell(what, sub),
            _label(until(x.expires) if x.expires else "?", "cellSub", align=RIGHT),
        )
    return t


class ResultRow(QWidget):
    """A search result: the name on the left, its group on the right."""

    def __init__(self, name: str, group: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("resultRow")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 5, 10, 5)
        lay.setSpacing(10)
        lay.addWidget(Elided(name, "resultName"), 1)
        lay.addWidget(_label(group, "resultGroup"))
        for w in self.findChildren(QLabel):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override: room for the text, polished
        tallest = 0
        for w in self.findChildren(QLabel):
            w.ensurePolished()  # the stylesheet's font, at the player's text size
            tallest = max(tallest, w.fontMetrics().height())
        return QSize(200, tallest + 14)
