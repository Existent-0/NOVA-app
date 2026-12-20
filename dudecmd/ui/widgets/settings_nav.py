"""The Settings sidebar: the pages, and under a page, its sections.

Click a page to open it: its sections show underneath, small and muted, so you get the
gist of what's on it, and fold away again when you move to another page. The small arrow
on the right opens or closes any page's sections; a page opened with its arrow stays
open until its arrow closes it. Click a section to jump straight to it. As you scroll a page, the
section you're in lights up. Rows are counted by page, like a plain list (item(row),
currentRow(), currentRowChanged), so callers don't need to know about the sections.
"""

from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QRect,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QLabel,
    QScrollArea,
    QStackedWidget,
    QStyle,
    QStyleOptionViewItem,
    QTreeWidget,
    QTreeWidgetItem,
    QWidget,
)

from dudecmd.ui.widgets.rows import SelectionEdge, _c, style_tree

SECTION_GAP = 8  # a jumped-to section sits this far below the top of the page
SLIDE_MS = 180  # how long sections take to slide open or closed
ARROW_W = 26  # the clickable strip on the right of a page with sections
SECTION_INDENT = 22  # a section's text starts under its page's name, past the icon


class _Item(QTreeWidgetItem):
    def text(self, column: int = 0) -> str:  # list-style item.text()
        return super().text(column)


class _NavDelegate(SelectionEdge):
    """Rows stay inside their own (possibly half-open) space, and pages with sections get a
    small arrow that turns as they open."""

    def __init__(self, nav: SettingsNav) -> None:
        super().__init__(nav)
        self.nav = nav

    def paint(self, painter, option, index) -> None:
        painter.save()
        painter.setClipRect(option.rect)
        item = self.nav.itemFromIndex(index)
        if item is not None and item.parent() is not None:
            top = item.parent()
            row = self.nav.indexOfTopLevelItem(top)
            painter.setOpacity(self.nav.openness(row) ** 2)
            full = self.nav.full_height(row, top.indexOfChild(item))
            if full > option.rect.height():
                # Half open: draw the row at its full size, sliding out from under the
                # one above, rather than squashed.
                o = QStyleOptionViewItem(option)
                o.rect = QRect(option.rect)
                o.rect.setTop(option.rect.bottom() + 1 - full)
                option = o
            # Sections are quieter than pages: muted until picked, and lined up with the
            # page names after their icons.
            o = QStyleOptionViewItem(option)
            o.rect = QRect(option.rect).adjusted(SECTION_INDENT, 0, 0, 0)
            picked = bool(o.state & QStyle.StateFlag.State_Selected)
            for role in (QPalette.ColorRole.Text, QPalette.ColorRole.HighlightedText):
                o.palette.setColor(role, QColor(_c("text" if picked else "muted", "#9D96AE")))
            option = o
        super().paint(painter, option, index)
        painter.restore()
        if item is not None and item.parent() is None and self.nav.has_sections(item):
            self._arrow(painter, option, self.nav.openness(self.nav.indexOfTopLevelItem(item)))

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        s = super().sizeHint(option, index)
        if index.parent().isValid():  # a section: a little shorter than a page
            return QSize(s.width(), option.fontMetrics.height() + 10)
        return s

    @staticmethod
    def _arrow(painter, option, turn: float) -> None:
        """A chevron pointing right when closed, down when open (turn 0..1)."""
        r = option.rect
        cx, cy = r.right() - ARROW_W / 2 + 2, r.center().y() + 0.5
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(cx, cy)
        painter.rotate(90 * turn)
        hot = bool(option.state & QStyle.StateFlag.State_MouseOver)
        color = QColor(_c("text" if hot else "muted", "#9D96AE"))
        if not hot:
            color.setAlphaF(0.7)
        painter.setPen(QPen(color, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin))  # fmt: skip
        painter.drawPolyline([QPointF(-1.5, -3.5), QPointF(2, 0), QPointF(-1.5, 3.5)])
        painter.restore()


def _card_of(title: QLabel) -> QWidget:
    """The group (or older boxed card) a heading belongs to."""
    w = title.parentWidget()
    while w is not None and w.objectName() not in ("card", "settingsGroupBox"):
        w = w.parentWidget()
    return w or title.parentWidget()


class SettingsNav(QTreeWidget):
    currentRowChanged = Signal(int)  # noqa: N815 - the page, as QListWidget names it

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("settingsNav")
        self.setHeaderHidden(True)
        self.setColumnCount(1)
        self.setRootIsDecorated(False)
        self.setIndentation(14)
        self.setExpandsOnDoubleClick(False)
        self.setUniformRowHeights(False)
        self.setMouseTracking(True)
        style_tree(self)
        self.setItemDelegateForColumn(0, _NavDelegate(self))
        # Only the arrow opens or closes a page's sections. Picking a page never does
        # (on: picking a page opens them, and leaving it folds them away again).
        self.auto_open = False
        self._kept: set[int] = set()  # pages opened with their arrow: they stay open
        self.slide_ms = SLIDE_MS  # 0: no sliding (reduce motion)
        self._row = -1
        self._quiet = False  # changing the highlight ourselves: don't jump
        self._jumping = False
        self._stack: QStackedWidget | None = None
        self._cards: dict[int, list] = {}
        self._shut: set[int] = set()  # pages whose sections the player closed
        self._turn: dict[int, float] = {}  # rows sliding open or closed: how far open
        self._full: dict[int, list[QSize]] = {}  # their sections' full sizes
        self._anim: QVariantAnimation | None = None
        self.prepare = None  # called with a page's row before it opens (to build it)
        self.currentItemChanged.connect(self._changed)

    # -- like a QListWidget --
    def addItem(self, text: str) -> _Item:  # noqa: N802
        it = _Item([text])
        self.addTopLevelItem(it)
        return it

    def count(self) -> int:
        return self.topLevelItemCount()

    def item(self, row: int) -> _Item | None:
        return self.topLevelItem(row)

    def currentRow(self) -> int:  # noqa: N802
        return self._row

    def setCurrentRow(self, row: int) -> None:  # noqa: N802
        it = self.topLevelItem(row)
        if it is not None:
            self.setCurrentItem(it)

    # -- sections --
    def add_sections(self, stack: QStackedWidget) -> None:
        """List the boxed sections of every page in the stack under its page name."""
        for row in range(self.count()):
            self.add_page_sections(stack, row)

    def add_page_sections(self, stack: QStackedWidget, row: int) -> None:
        """List one page's boxed sections under its name (pages can be built later)."""
        self._stack = stack
        small = QFont(self.font())
        small.setPointSizeF(max(7.0, small.pointSizeF() - 1))
        area = stack.widget(row)
        page = area.widget() if isinstance(area, QScrollArea) else area
        titles = [
            lb
            for lb in page.findChildren(QLabel)
            if lb.objectName() in ("cardTitle", "groupTitle") and lb.text().strip()
        ]
        parent = self.topLevelItem(row)
        if len(titles) < 2 or parent is None or parent.childCount():
            return  # one box: nothing to pick between
        self._cards[row] = [_card_of(lb) for lb in titles]
        for lb in titles:
            child = _Item([lb.text()])
            child.setFont(0, small)
            child.setData(0, Qt.ItemDataRole.UserRole, "section")
            parent.addChild(child)
        if isinstance(area, QScrollArea):
            bar = area.verticalScrollBar()
            bar.valueChanged.connect(lambda _v, r=row: self._follow(r))
            bar.sliderMoved.connect(lambda _v, r=row: self._follow(r))

    def sections(self, row: int) -> list[str]:
        it = self.topLevelItem(row)
        return [it.child(i).text(0) for i in range(it.childCount())] if it else []

    def has_sections(self, item: QTreeWidgetItem) -> bool:
        return item.childCount() > 0

    def jump(self, row: int, index: int) -> None:
        """Show section index of page row (-1: the top of the page)."""
        self.setCurrentRow(row)
        it = self.topLevelItem(row)
        if 0 <= index < it.childCount():
            self.setCurrentItem(it.child(index))

    def set_auto_open(self, on: bool) -> None:
        self.auto_open = on

    def openness(self, row: int) -> float:
        """0 closed .. 1 open, part way while sliding."""
        if row in self._turn:
            return self._turn[row]
        it = self.topLevelItem(row)
        return 1.0 if it is not None and it.isExpanded() else 0.0

    def full_height(self, row: int, index: int) -> int:
        """A section row's height when open, while its page slides (else 0)."""
        sizes = self._full.get(row)
        return sizes[index].height() if sizes and 0 <= index < len(sizes) else 0

    def is_open(self, row: int) -> bool:
        it = self.topLevelItem(row)
        return bool(it and it.isExpanded() and self._turn.get(row, 1.0) > 0)

    def toggle(self, row: int) -> None:
        """Open or close one page's sections (the arrow)."""
        it = self.topLevelItem(row)
        if it is None or not self.has_sections(it):
            return
        if row in self._turn:  # mid-slide: turn around
            closing = row not in getattr(self, "_closing", [])
        else:
            closing = self.is_open(row)
        if closing:
            self._shut.add(row)
            self._kept.discard(row)
            self._slide(opening=[], closing=[row])
        else:
            self._shut.discard(row)
            self._kept.add(row)
            self._hide_missing(row)
            self._slide(opening=[row], closing=[])

    # -- inside --
    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        # A quick second click is a click too: it toggles straight away, never "lost".
        # (Unless the first click just opened a new page: a double-click there keeps it.)
        on_arrow = event.position().toPoint().x() >= self.viewport().width() - ARROW_W
        if on_arrow or not getattr(self, "_press_moved", False):
            self.mousePressEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        pos = event.position().toPoint()
        it = self.itemAt(pos)
        on_arrow = pos.x() >= self.viewport().width() - ARROW_W
        if (
            event.button() == Qt.MouseButton.LeftButton
            and it is not None
            and it.parent() is None
            and on_arrow
            and not self.has_sections(it)
            and self.prepare is not None
        ):
            self.prepare(self.indexOfTopLevelItem(it))  # not built yet: its arrow works too
        if (
            event.button() == Qt.MouseButton.LeftButton
            and it is not None
            and it.parent() is None
            and self.has_sections(it)
        ):
            row = self.indexOfTopLevelItem(it)
            on_arrow = pos.x() >= self.viewport().width() - ARROW_W
            # Only the arrow opens or closes a page's sections; clicking the name just
            # shows the page.
            if on_arrow:
                self.toggle(row)
                return
        before = self._row
        super().mousePressEvent(event)
        self._press_moved = self._row != before

    def _changed(self, cur, _prev) -> None:
        if cur is None:
            return
        parent = cur.parent()
        row = self.indexOfTopLevelItem(parent or cur)
        if row != self._row:
            if self.prepare is not None:
                self.prepare(row)
            before, self._row = self._row, row
            self._hide_missing(row)
            # Sections stay as the arrows left them. (Going straight to a section, from
            # Quick Search, shows it; with auto_open, picking a page opens its sections
            # and the page you left folds them away unless you opened it by its arrow.)
            want = (self.auto_open and row not in self._shut) or parent is not None
            opening = [row] if want and not self.is_open(row) else []
            if want:
                self._shut.discard(row)
            closing = (
                [before]
                if self.auto_open
                and before >= 0
                and before not in self._kept
                and self.is_open(before)
                else []
            )
            if opening or closing:
                self._slide(opening=opening, closing=closing)
            self.currentRowChanged.emit(row)
        elif parent is not None and not self.is_open(row):
            self._shut.discard(row)
            self._slide(opening=[row], closing=[])
        if not self._quiet:
            index = parent.indexOfChild(cur) if parent is not None else -1
            QTimer.singleShot(0, lambda: self._scroll_to(row, index))

    def _slide(self, opening: list[int], closing: list[int]) -> None:
        """Slide some pages' sections open and others closed, at the same time."""
        start = dict(self._turn)  # pick up from wherever a slide cut short had got to
        if self._anim is not None:
            self._anim.stop()
            self._settle()
        opening = [r for r in opening if self.has_sections(self.topLevelItem(r))]
        closing = [r for r in closing if self.has_sections(self.topLevelItem(r))]
        if not opening and not closing:
            return
        if self.slide_ms <= 0 or not self.isVisible():
            for r in opening:
                self.topLevelItem(r).setExpanded(True)
            for r in closing:
                self.topLevelItem(r).setExpanded(False)
            return
        full: dict[int, list[QSize]] = {}
        for r in opening + closing:
            top = self.topLevelItem(r)
            full[r] = []
            for i in range(top.childCount()):
                child = top.child(i)
                child.setData(0, Qt.ItemDataRole.SizeHintRole, None)
                full[r].append(self.sizeHintForIndex(self.indexFromItem(child)))
        for r in opening:
            self._turn[r] = start.get(r, 0.0)
        for r in closing:
            self._turn[r] = start.get(r, 1.0)
        begin = dict(self._turn)
        self._full = full
        self._heights(full)
        for r in opening:
            self.topLevelItem(r).setExpanded(True)

        anim = QVariantAnimation(self)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        left = max([1.0 - begin[r] for r in opening] + [begin[r] for r in closing], default=1.0)
        anim.setDuration(max(60, round(self.slide_ms * left)))
        anim.setEasingCurve(QEasingCurve.Type.InOutCubic)

        def step(t) -> None:
            for r in opening:
                self._turn[r] = begin[r] + (1.0 - begin[r]) * float(t)
            for r in closing:
                self._turn[r] = begin[r] * (1.0 - float(t))
            self._heights(full)

        anim.valueChanged.connect(step)
        anim.finished.connect(self._settle)
        self._anim = anim
        self._closing = closing
        anim.start()

    def _heights(self, full: dict[int, list[QSize]]) -> None:
        for r, heights in full.items():
            top, t = self.topLevelItem(r), self._turn.get(r, 1.0)
            for i, size in enumerate(heights):
                # (A width of -1 would make the size "invalid", and Qt would ignore it.)
                h = max(0, round(size.height() * t))
                top.child(i).setSizeHint(0, QSize(max(1, size.width()), h))
        self.doItemsLayout()  # row heights are cached; lay them out again now
        self.viewport().update()

    def _settle(self) -> None:
        """The slide ended (or was cut short): closed pages fold up, sizes go back."""
        for r in getattr(self, "_closing", []):
            self.topLevelItem(r).setExpanded(False)
        for r in list(self._turn):
            top = self.topLevelItem(r)
            for i in range(top.childCount()):
                top.child(i).setData(0, Qt.ItemDataRole.SizeHintRole, None)
        self._turn.clear()
        self._full = {}
        self._closing = []
        self._anim = None
        self.scheduleDelayedItemsLayout()
        self.viewport().update()

    def refresh_sections(self, row: int) -> None:
        """A page showed or hid some of its sections: list only the ones on show."""
        if row in self._cards:
            self._hide_missing(row)

    def _hide_missing(self, row: int) -> None:
        """Sections switched off on this page (e.g. Windows-only ones) aren't listed."""
        top, cards = self.topLevelItem(row), self._cards.get(row, [])
        area = self._stack.widget(row) if self._stack else None
        page = area.widget() if isinstance(area, QScrollArea) else area
        for i, card in enumerate(cards):
            top.child(i).setHidden(page is not None and not card.isVisibleTo(page))

    def _area(self, row: int) -> QScrollArea | None:
        area = self._stack.widget(row) if self._stack else None
        return area if isinstance(area, QScrollArea) else None

    def _scroll_to(self, row: int, index: int) -> None:
        area = self._area(row)
        if area is None:
            return
        bar = area.verticalScrollBar()
        y = 0
        if index >= 0:
            card = self._cards[row][index]
            y = max(0, card.mapTo(area.widget(), QPoint(0, 0)).y() - SECTION_GAP)
        self._jumping = True
        bar.setValue(y)
        self._jumping = False

    def _follow(self, row: int) -> None:
        """Scrolling by hand: light up the section in view (if the sections are open)."""
        if row != self._row or self._jumping or row not in self._cards:
            return
        area = self._area(row)
        bar = area.verticalScrollBar()
        top = self.topLevelItem(row)
        line = bar.value() + area.viewport().height() // 3
        index = -1
        for i, card in enumerate(self._cards[row]):
            if top.child(i).isHidden():
                continue
            y = card.mapTo(area.widget(), QPoint(0, 0)).y()
            if y <= line or bar.value() >= bar.maximum() > 0 and i == len(self._cards[row]) - 1:
                index = i
        if bar.value() <= 0 or not self.is_open(row):
            index = -1
        want = top if index < 0 else top.child(index)
        if self.currentItem() is not want:
            self._quiet = True
            self.setCurrentItem(want)
            self._quiet = False
