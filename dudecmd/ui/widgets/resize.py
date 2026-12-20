"""A drag handle under a list box, so you can make the box as tall as you like.

The height is remembered per box (in config["ui"]["box_heights"]) so it stays the same
next time. Double-click the handle to go back to the default height.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtWidgets import QAbstractItemView, QWidget

from dudecmd.ui.widgets.common import PALETTE

MIN_ROWS = 2
MAX_HEIGHT = 900


def rows_height(view: QAbstractItemView, rows: int, row_h: int | None = None) -> int:
    """The height that shows `rows` rows of a list without scrolling."""
    if row_h is None:
        row_h = view.sizeHintForRow(0) if view.model() and view.model().rowCount() else -1
        if row_h <= 0:
            row_h = QFontMetrics(view.font()).height() + 6
    return rows * row_h + 2 * view.frameWidth() + 6


class BoxGrip(QWidget):
    """Thin bar under `target`; drag it up or down to resize the box."""

    HEIGHT = 9

    def __init__(self, target: QWidget, key: str, config: dict | None, default_h: int) -> None:
        super().__init__()
        self.target, self.key, self.config = target, key, config
        self.default_h = default_h
        self.setFixedHeight(self.HEIGHT)
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)  # Up/Down arrows resize from the keyboard
        self.setToolTip(
            "Drag to make this box taller or shorter, or double-click to reset it. You can "
            "also Tab here and use the Up and Down arrows."
        )
        self.setAccessibleName("Resize the box above")
        self._start: QPoint | None = None
        self._start_h = 0
        saved = self._heights().get(key) if config is not None else None
        self.set_height(int(saved) if saved else default_h, save=False)

    def _heights(self) -> dict:
        if self.config is None:
            return {}
        return self.config.setdefault("ui", {}).setdefault("box_heights", {})

    def min_height(self) -> int:
        view = self.target if isinstance(self.target, QAbstractItemView) else None
        return rows_height(view, MIN_ROWS) if view is not None else 48

    def set_height(self, h: int, save: bool = True) -> None:
        h = max(self.min_height(), min(MAX_HEIGHT, h))
        self.target.setMinimumHeight(h)
        self.target.setMaximumHeight(h)
        if save and self.config is not None:
            self._heights()[self.key] = h

    def mousePressEvent(self, e) -> None:  # noqa: N802 - Qt override
        if e.button() == Qt.MouseButton.LeftButton:
            self._start = e.globalPosition().toPoint()
            self._start_h = self.target.height()

    def mouseMoveEvent(self, e) -> None:  # noqa: N802 - Qt override
        if self._start is not None:
            dy = e.globalPosition().toPoint().y() - self._start.y()
            self.set_height(self._start_h + dy, save=False)

    def mouseReleaseEvent(self, _e) -> None:  # noqa: N802 - Qt override
        if self._start is not None:
            self._start = None
            self.set_height(self.target.height())
            self._persist()

    STEP = 24

    def keyPressEvent(self, e) -> None:  # noqa: N802 - Qt override
        k = e.key()
        if k in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            d = self.STEP if k == Qt.Key.Key_Down else -self.STEP
            self.set_height(self.target.height() + d)
            self._persist()
            return
        if k in (Qt.Key.Key_Home, Qt.Key.Key_Delete):
            self.mouseDoubleClickEvent(None)
            return
        super().keyPressEvent(e)

    def focusInEvent(self, e) -> None:  # noqa: N802 - Qt override
        self.update()
        super().focusInEvent(e)

    def focusOutEvent(self, e) -> None:  # noqa: N802 - Qt override
        self.update()
        super().focusOutEvent(e)

    def mouseDoubleClickEvent(self, _e) -> None:  # noqa: N802 - Qt override
        self._heights().pop(self.key, None)
        self.set_height(self.default_h, save=False)
        self._persist()

    def _persist(self) -> None:
        if self.config is None:
            return
        try:
            from dudecmd.store.config import save_config

            save_config(self.config)
        except OSError:
            pass  # only a box size: not worth bothering anyone about

    def paintEvent(self, _e) -> None:  # noqa: N802 - Qt override
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QColor(PALETTE["accent_light"] if self.hasFocus() else PALETTE["muted"])
        c.setAlpha(255 if self.hasFocus() else 150)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        cx, cy = self.width() // 2, self.height() // 2
        for dx in (-8, 0, 8):  # three small dots, centered
            p.drawEllipse(QPoint(cx + dx, cy), 1.5, 1.5)
        p.end()
