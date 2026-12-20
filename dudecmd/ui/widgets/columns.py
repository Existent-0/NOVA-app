"""List headers with visible column dividers you can drag, and a small menu to show or
hide columns.

The first column of the action list stretches to fill the room. With Qt's own dragging,
widening a column there pushes the dividers on its left instead of following the mouse,
and the divider after the stretching column doesn't move at all. Here a divider trades
width between the two columns either side of it, so it always stays under the mouse.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QAction, QColor, QPainter
from PySide6.QtWidgets import QHeaderView, QMenu, QToolButton, QTreeWidget

from dudecmd.ui.widgets.rows import _c, _mix, set_icon

GRAB = 4  # how close to a divider the mouse has to be, in pixels
STRETCH_MIN = 160  # a stretching column (the action name) never gets narrower than this


class ColumnHeader(QHeaderView):
    """A header with a faint divider between columns, brighter under the mouse."""

    def __init__(self, parent=None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setMouseTracking(True)
        self.setSectionsClickable(False)
        self.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.setHighlightSections(False)
        self._hover = -1  # the section whose right-hand divider is under the mouse
        # While dragging: (left column, right column, start x, their widths then).
        self._drag: tuple[int, int, int, int, int] | None = None

    # -- where the dividers are --
    def _visible(self) -> list[int]:
        return [
            self.logicalIndex(v)
            for v in range(self.count())
            if not self.isSectionHidden(self.logicalIndex(v))
        ]

    def divider_at(self, x: int) -> int:
        """The section whose right edge is at x (give or take GRAB), not counting the
        last one, or -1."""
        shown = self._visible()
        for s in shown[:-1]:
            edge = self.sectionViewportPosition(s) + self.sectionSize(s)
            if abs(x - edge) <= GRAB:
                return s
        return -1

    def _next(self, section: int) -> int:
        shown = self._visible()
        i = shown.index(section)
        return shown[i + 1] if i + 1 < len(shown) else -1

    # -- painting --
    def paintSection(self, painter: QPainter, rect: QRect, logical: int) -> None:  # noqa: N802
        painter.save()
        super().paintSection(painter, rect, logical)
        painter.restore()
        shown = self._visible()
        if not shown or logical == shown[-1]:
            return
        hot = logical == (self._drag_from if self._drag is not None else self._hover)
        faint = _mix(_c("border", "#2A2535"), _c("muted", "#9D96AE"), 0.25)
        color = _c("accent_light", "#B497E0") if hot else faint
        x = rect.right()
        pad = 7 if hot else 9
        painter.save()
        painter.setPen(QColor(color))
        painter.drawLine(QPoint(x, rect.top() + pad), QPoint(x, rect.bottom() - pad))
        painter.restore()

    # -- dragging --
    def _resizable(self, section: int) -> bool:
        return self.sectionResizeMode(section) == QHeaderView.ResizeMode.Interactive

    def _stretching(self) -> int:
        return next(
            (
                s
                for s in self._visible()
                if self.sectionResizeMode(s) != QHeaderView.ResizeMode.Interactive
            ),
            -1,
        )

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        x = int(event.position().x())
        if self._drag is not None:
            self._drag_to(x)
            return
        hover = self.divider_at(x)
        if hover != self._hover:
            self._hover = hover
            self.viewport().update()
        if hover >= 0:
            self.setCursor(Qt.CursorShape.SplitHCursor)
        else:
            self.unsetCursor()
        super().mouseMoveEvent(event)

    def _drag_to(self, x: int) -> None:
        """Move the divider to x by trading width between the two columns beside it, so
        the line stays under the mouse and nothing else moves."""
        left, right, start, wl, wr = self._drag
        low = self.minimumSectionSize()
        dx = x - start
        if not self._resizable(left):  # a stretching column on the left: only the right
            stretch_room = self.sectionSize(left) + (self.sectionSize(right) - wr) - STRETCH_MIN
            dx = max(dx, -max(0, stretch_room))
            dx = min(dx, wr - low)
            self.resizeSection(right, wr - dx)
        elif not self._resizable(right):  # a stretching column on the right: only the left
            self.resizeSection(left, max(low, wl + dx))
        else:
            dx = max(-(wl - low), min(dx, wr - low))
            # Shrink first, so the stretching column never has to jump in between.
            if dx > 0:
                self.resizeSection(right, wr - dx)
                self.resizeSection(left, wl + dx)
            else:
                self.resizeSection(left, wl + dx)
                self.resizeSection(right, wr - dx)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        s = self.divider_at(int(event.position().x()))
        if event.button() == Qt.MouseButton.LeftButton and s >= 0:
            n = self._next(s)
            if n >= 0 and (self._resizable(s) or self._resizable(n)):
                self._drag_from = s
                x = int(event.position().x())
                self._drag = (s, n, x, self.sectionSize(s), self.sectionSize(n))
                self.viewport().update()
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._drag is not None:
            self._drag = None
            self.viewport().update()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if self.divider_at(int(event.position().x())) >= 0:
            return  # Qt would shrink a column to its contents; that's rarely wanted here
        super().mouseDoubleClickEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self._hover >= 0 and self._drag is None:
            self._hover = -1
            self.viewport().update()
        self.unsetCursor()
        super().leaveEvent(event)

    _drag_from = -1


class ColumnsButton(QToolButton):
    """A small icon button with a menu of the columns that can be shown or hidden."""

    changed = Signal(list)  # the hidden columns' header names

    def __init__(self, tree: QTreeWidget, optional: list[int], hidden: list[str] | None = None,
                 parent=None) -> None:  # fmt: skip
        super().__init__(parent)
        self.tree = tree
        self.setObjectName("columnsButton")
        set_icon(self, "columns")
        self.setToolTip("Show or Hide Columns")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu_ = QMenu(self)
        self.menu_.setObjectName("columnsMenu")
        title = self.menu_.addAction("Columns")
        title.setEnabled(False)
        self.actions_: dict[int, QAction] = {}
        names = {i: tree.headerItem().text(i) for i in range(tree.columnCount())}
        hidden = set(hidden or [])
        for col in optional:
            act = self.menu_.addAction(names[col])
            act.setCheckable(True)
            act.setChecked(names[col] not in hidden)
            act.toggled.connect(lambda on, c=col: self._toggle(c, on))
            self.actions_[col] = act
            tree.setColumnHidden(col, names[col] in hidden)
        self.setMenu(self.menu_)
        # Right-clicking the header opens the same menu.
        header = tree.header()
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(
            lambda pos: self.menu_.popup(header.mapToGlobal(pos))
        )

    def _toggle(self, col: int, on: bool) -> None:
        self.tree.setColumnHidden(col, not on)
        self.changed.emit(self.hidden())

    def hidden(self) -> list[str]:
        return [a.text() for a in self.actions_.values() if not a.isChecked()]
