"""A list grouped under headings that fold away: each heading has a [−]/[+] box, its name
in small bold capitals, and "N of M voiced" on the right. The heading of the group you're
scrolling through stays pinned to the top of the list. Used by the Commands page."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem

from dudecmd.ui.widgets import metrics
from dudecmd.ui.widgets.common import PALETTE
from dudecmd.ui.widgets.rows import SelectionEdge

GROUP_ROLE = Qt.ItemDataRole.UserRole + 40  # the group's key (heading rows only)
COUNT_ROLE = Qt.ItemDataRole.UserRole + 41  # (voiced, total)


def _c(key: str, fallback: str) -> QColor:
    return QColor(PALETTE.get(key, fallback))


def title_font(base: QFont) -> QFont:
    from dudecmd.ui.widgets.common import FONTS

    f = QFont(base)
    name = FONTS["title"]
    if name:
        f.setFamily(name)
    return f


def paint_count(
    painter: QPainter,
    rect: QRectF,
    voiced: int,
    total: int,
    font: QFont,
    *,
    words: str = "",
    align=Qt.AlignmentFlag.AlignRight,
    plain: bool = False,
) -> float:
    """ "34 / 55" (or "34 of 55 voiced" with words): the voiced number bold in the accent
    color when there are any, the rest faint. plain: all of it muted, nothing picked out.
    Returns the width drawn."""
    if plain:
        text = f"{voiced} of {total} {words}" if words else f"{voiced} / {total}"
        w = QFontMetrics(font).horizontalAdvance(text)
        x = rect.right() - w if align & Qt.AlignmentFlag.AlignRight else rect.left()
        painter.save()
        painter.setFont(font)
        painter.setPen(_c("muted", "#9D96AE"))
        painter.drawText(
            QRectF(x, rect.top(), w + 1, rect.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            text,
        )
        painter.restore()
        return w
    bold = QFont(font)
    bold.setBold(True)
    first = str(voiced)
    rest = f" of {total} {words}" if words else f" / {total}"
    fb, fr = QFontMetrics(bold), QFontMetrics(font)
    w = fb.horizontalAdvance(first) + fr.horizontalAdvance(rest)
    x = rect.right() - w if align & Qt.AlignmentFlag.AlignRight else rect.left()
    painter.save()
    painter.setFont(bold if voiced else font)
    painter.setPen(_c("accent_light", "#B497E0") if voiced else _c("faint", "#6E687C"))
    f0 = bold if voiced else font
    painter.drawText(
        QRectF(x, rect.top(), rect.width(), rect.height()),
        Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
        first,
    )
    x += QFontMetrics(f0).horizontalAdvance(first)
    painter.setFont(font)
    painter.setPen(_c("faint", "#6E687C"))
    painter.drawText(
        QRectF(x, rect.top(), rect.width(), rect.height()),
        Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
        rest,
    )
    painter.restore()
    return w


def paint_group(
    painter: QPainter,
    rect: QRect,
    name: str,
    counts,
    folded: bool,
    hover: bool,
    font: QFont,
    depth: int = 0,
    left: int | None = None,
    fill: bool = True,
) -> None:
    """One group heading, filling rect. counts: (voiced, total), or a plain number. left:
    where the column's text starts (the box lines up with it); 16 px in by default. fill:
    paint its own background and the line under it (off where something else has)."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if fill:
        painter.fillRect(rect, _c("surface" if hover else "background", "#0E0C14"))
        painter.fillRect(
            QRect(rect.left(), rect.bottom(), rect.width(), 1), _c("hairline", "#221D2E")
        )
    x = (rect.left() + metrics.PAD if left is None else left) + depth * metrics.PAD
    cy = rect.top() + rect.height() / 2
    box = QRectF(x + 0.5, cy - metrics.FOLD / 2 + 0.5, metrics.FOLD - 1, metrics.FOLD - 1)
    edge = _c("accent_light" if hover else "field_border", "#665F77")
    painter.setPen(QPen(edge, 1))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(box, 4, 4)
    sign = QPen(_c("accent_light", "#B497E0"), 1.6)
    sign.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(sign)
    c = box.center()
    painter.drawLine(QPointF(c.x() - 3.5, c.y()), QPointF(c.x() + 3.5, c.y()))
    if folded:
        painter.drawLine(QPointF(c.x(), c.y() - 3.5), QPointF(c.x(), c.y() + 3.5))
    x += metrics.FOLD + 10
    # The body font, bold, in capitals with a little even spacing. (The condensed title
    # font in capitals spaced its letters unevenly: "EVA", "FLIGHT".)
    tf = QFont(font)
    tf.setWeight(QFont.Weight.Bold)
    if depth == 0:
        tf.setPointSizeF(max(7.0, font.pointSizeF() - 1))
        tf.setCapitalization(QFont.Capitalization.AllUppercase)
        tf.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.6)
        color = _c("muted" if folded else "accent_light", "#B497E0")
    else:
        color = _c("muted" if folded else "text", "#ECE8F4")
    right = rect.right() - metrics.PAD
    count_w = 0.0
    if isinstance(counts, int):  # just how many the group holds
        small = QFont(font)
        small.setPointSizeF(max(7.0, font.pointSizeF() - 1))
        text = str(counts)
        count_w = QFontMetrics(small).horizontalAdvance(text)
        painter.setFont(small)
        painter.setPen(_c("muted", "#9D96AE"))
        painter.drawText(
            QRectF(right - count_w, rect.top(), count_w + 1, rect.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            text,
        )
    elif counts:
        small = QFont(font)
        small.setPointSizeF(max(7.0, font.pointSizeF() - 1))
        count_w = paint_count(
            painter,
            QRectF(x, rect.top(), right - x, rect.height()),
            counts[0],
            counts[1],
            small,
            words="voiced",
            plain=True,
        )
    painter.setFont(tf)
    painter.setPen(color)
    room = int(right - x - count_w - 12)
    text = QFontMetrics(tf).elidedText(name, Qt.TextElideMode.ElideRight, max(0, room))
    painter.drawText(
        QRectF(x, rect.top(), room, rect.height()),
        Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
        text,
    )
    painter.restore()


class GroupRowDelegate(SelectionEdge):
    """The first column of a GroupTree: headings drawn by paint_group, other rows as
    usual. Every row is at least 28 px, headings 32."""

    def paint(self, painter, option, index) -> None:
        key = index.data(GROUP_ROLE)
        if key is None:
            return super().paint(painter, option, index)
        tree = self.parent()
        item = tree.itemFromIndex(index)
        rect = QRect(0, option.rect.top(), tree.viewport().width(), option.rect.height())
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        paint_group(
            painter,
            rect,
            index.data() or "",
            index.data(COUNT_ROLE),
            not item.isExpanded(),
            hover,
            option.font,
            tree.depth(item),
            tree.text_left(),
        )

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        s = super().sizeHint(option, index)
        fm = QFontMetrics(option.font)
        if index.data(GROUP_ROLE) is not None:
            return QSize(s.width(), max(metrics.GROUP, fm.height() + 12))
        return QSize(s.width(), max(metrics.ROW, fm.height() + 10))


class GroupTree(QTreeWidget):
    """A tree of rows under headings that fold with one click. The heading of the group
    at the top stays pinned there while you scroll through it."""

    folded = Signal(str, bool)  # group key, folded

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("flat", True)
        self.setRootIsDecorated(False)
        self.setIndentation(0)
        self.setUniformRowHeights(False)
        self.setMouseTracking(True)
        self.setItemDelegateForColumn(0, GroupRowDelegate(self))
        self._pinned: QTreeWidgetItem | None = None
        self._pin_rect = QRect()
        self._pin_hover = False
        self.itemClicked.connect(self._clicked)

    def text_left(self) -> int:
        """Where the first column's text starts in the viewport (it moves when the list
        scrolls sideways), so a heading's box stays in line with the rows' text."""
        return self.header().sectionViewportPosition(0) + metrics.PAD

    @staticmethod
    def depth(item: QTreeWidgetItem) -> int:
        d = 0
        while item.parent() is not None and item.parent().data(0, GROUP_ROLE) is not None:
            item = item.parent()
            d += 1
        return d

    def toggle(self, item: QTreeWidgetItem) -> None:
        key = item.data(0, GROUP_ROLE)
        if key is None:
            return
        fold = item.isExpanded()
        item.setExpanded(not fold)
        if fold and self.visualItemRect(item).top() < 0:
            self.scrollToItem(item, QTreeWidget.ScrollHint.PositionAtTop)
        self.folded.emit(key, fold)
        self.viewport().update()

    def _clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        if item.data(0, GROUP_ROLE) is not None:
            self.toggle(item)

    # -- the pinned heading --
    def _top_group(self) -> QTreeWidgetItem | None:
        """The heading of the group the top of the list is in, when that heading has
        scrolled out of sight."""
        top = self.itemAt(QPoint(4, 1))
        if top is None:
            return None
        group = top if top.data(0, GROUP_ROLE) is not None else top.parent()
        while group is not None and group.parent() is not None:
            group = group.parent()  # pin the outermost heading
        if group is None or group.data(0, GROUP_ROLE) is None:
            return None
        if self.visualItemRect(group).top() >= 0:
            return None
        return group

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        group = self._top_group()
        self._pinned = group
        if group is None:
            self._pin_rect = QRect()
            return
        h = self.visualItemRect(group).height()
        top = 0
        # The next heading pushes the pinned one up as it arrives.
        below = self.itemAt(QPoint(4, h + 1))
        if below is not None and below.data(0, GROUP_ROLE) is not None and self.depth(below) == 0:
            top = min(0, self.visualItemRect(below).top() - h)
        self._pin_rect = QRect(0, top, self.viewport().width(), h)
        p = QPainter(self.viewport())
        idx = self.indexFromItem(group)
        paint_group(
            p,
            self._pin_rect,
            idx.data() or "",
            idx.data(COUNT_ROLE),
            not group.isExpanded(),
            self._pin_hover,
            self.font(),
            0,
            self.text_left(),
        )
        p.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self._pinned is not None and self._pin_rect.contains(event.position().toPoint()):
            self.toggle(self._pinned)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        hover = self._pinned is not None and self._pin_rect.contains(event.position().toPoint())
        if hover != self._pin_hover:
            self._pin_hover = hover
            self.viewport().update(self._pin_rect)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self._pin_hover:
            self._pin_hover = False
            self.viewport().update()
        super().leaveEvent(event)

    def scrollContentsBy(self, dx: int, dy: int) -> None:  # noqa: N802
        super().scrollContentsBy(dx, dy)
        repaint_pinned(self, max(self._pin_rect.height(), self.sizeHintForRow(0), 1))


def repaint_pinned(view, h: int) -> None:
    """After a list with a pinned heading scrolls: the rows were moved as they are (see
    solid_ground), the pinned heading with them. Draw again the top strip, as tall as the
    heading plus how far it moved, in pixels. (dy in scrollContentsBy counts rows when the
    list scrolls a row at a time, and the scroll bar has already moved by then, so neither
    says how far: a strip only dy tall left copies of the heading down the list on every
    scroll up.)"""
    offset = view.verticalOffset()
    moved = abs(offset - getattr(view, "_pin_offset", 0))  # a list starts at the top
    view._pin_offset = offset
    view.viewport().update(QRect(0, 0, view.viewport().width(), h + moved + 1))


class CountDelegate(QStyledItemDelegate):
    """A "voiced / total" column: the voiced number bold in the accent color when there
    are any, the total faint. The item's COUNT_ROLE holds (voiced, total)."""

    def paint(self, painter, option, index) -> None:
        counts = index.data(COUNT_ROLE)
        if counts is None:
            return super().paint(painter, option, index)
        o = option.__class__(option)
        self.initStyleOption(o, index)
        o.text = ""
        style = option.widget.style() if option.widget else None
        if style is not None:
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, o, painter, option.widget)
        r = QRectF(option.rect).adjusted(8, 0, -metrics.PAD, 0)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected and not counts[0]:
            painter.save()
            painter.setPen(QColor("#FFFFFF"))
        paint_count(painter, r, counts[0], counts[1], option.font)
        if selected and not counts[0]:
            painter.restore()

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        s = super().sizeHint(option, index)
        counts = index.data(COUNT_ROLE)
        if counts is None:
            return s
        bold = QFont(option.font)
        bold.setBold(True)
        w = QFontMetrics(bold).horizontalAdvance(str(counts[0])) + QFontMetrics(
            option.font
        ).horizontalAdvance(f" / {counts[1]}")
        return QSize(w + 8 + metrics.PAD, max(s.height(), metrics.ROW))
