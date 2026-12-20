"""A row of filter chips: one is active at a time, and they can be dragged to reorder."""

from __future__ import annotations

from PySide6.QtCore import QMimeData, QPoint, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QPainter, QPen
from PySide6.QtWidgets import QApplication, QButtonGroup, QHBoxLayout, QPushButton, QWidget

MIME = "application/x-dudecmd-chip"


class _Chip(QPushButton):
    def __init__(self, key: str, text: str, bar: ChipBar) -> None:
        super().__init__(text)
        self.key = key
        self.bar = bar
        self.setObjectName("chip")
        self.setCheckable(True)
        self.setToolTip("Click to filter. Drag to move it, or press Alt+Left / Alt+Right.")
        self._press: QPoint | None = None

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._press = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if self._press is None or not (e.buttons() & Qt.MouseButton.LeftButton):
            return super().mouseMoveEvent(e)
        if (e.position().toPoint() - self._press).manhattanLength() < (
            QApplication.startDragDistance()
        ):
            return super().mouseMoveEvent(e)
        self._press = None
        self.setDown(False)
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(MIME, self.key.encode())
        drag.setMimeData(mime)
        drag.setPixmap(self.grab())
        drag.setHotSpot(e.position().toPoint())
        drag.exec(Qt.DropAction.MoveAction)

    def mouseReleaseEvent(self, e) -> None:
        self._press = None
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e) -> None:  # noqa: N802 - Qt override
        alt = e.modifiers() & Qt.KeyboardModifier.AltModifier
        if alt and e.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            self.bar.shift_chip(self.key, -1 if e.key() == Qt.Key.Key_Left else 1)
            self.setFocus()
            return
        super().keyPressEvent(e)


class ChipBar(QWidget):
    changed = Signal(str)  # key of the active chip
    reordered = Signal(list)  # keys in their new order

    def __init__(self, chips: list[tuple[str, str]], order: list[str] | None = None,
                 current: str | None = None, parent=None) -> None:  # fmt: skip
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.drop_x: int | None = None  # where a dragged chip would land
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(6)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.chips: dict[str, _Chip] = {}
        for key, text in chips:
            c = _Chip(key, text, self)
            self.group.addButton(c)
            c.toggled.connect(lambda on, k=key: on and self.changed.emit(k))
            self.chips[key] = c
        keys = [k for k in (order or []) if k in self.chips]
        keys += [k for k, _ in chips if k not in keys]
        for k in keys:
            self.lay.addWidget(self.chips[k])
        self.lay.addStretch(1)
        self.set_current(current or keys[0])

    def order(self) -> list[str]:
        out = []
        for i in range(self.lay.count()):
            w = self.lay.itemAt(i).widget()
            if isinstance(w, _Chip):
                out.append(w.key)
        return out

    def current(self) -> str:
        b = self.group.checkedButton()
        return b.key if b else self.order()[0]

    def set_current(self, key: str) -> None:
        if key in self.chips:
            self.chips[key].setChecked(True)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasFormat(MIME):
            e.acceptProposedAction()

    def dragMoveEvent(self, e) -> None:
        if e.mimeData().hasFormat(MIME):
            e.acceptProposedAction()
            key = bytes(e.mimeData().data(MIME)).decode()
            self.drop_x = self._slot_x(key, e.position().toPoint().x())
            self.update()

    def dragLeaveEvent(self, e) -> None:
        self.drop_x = None
        self.update()

    def _slot_x(self, key: str, x: int) -> int:
        """x of the gap the chip would be dropped into."""
        others = [k for k in self.order() if k != key]
        for k in others:
            g = self.chips[k].geometry()
            if x < g.center().x():
                return g.left() - 3
        if others:
            return self.chips[others[-1]].geometry().right() + 4
        return 0

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        if self.drop_x is None:
            return
        from dudecmd.ui.widgets.common import PALETTE

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(PALETTE["accent_light"]), 3))
        p.drawLine(self.drop_x, 1, self.drop_x, self.height() - 2)
        p.end()

    def dropEvent(self, e) -> None:
        self.drop_x = None
        self.update()
        key = bytes(e.mimeData().data(MIME)).decode()
        if key not in self.chips:
            return
        self.move_chip(key, e.position().toPoint().x())
        e.acceptProposedAction()

    def shift_chip(self, key: str, delta: int) -> None:
        """Move a chip one place left (-1) or right (+1): the keyboard way to reorder."""
        keys = self.order()
        i = keys.index(key)
        j = max(0, min(len(keys) - 1, i + delta))
        if i == j:
            return
        chip = self.chips[key]
        self.lay.removeWidget(chip)
        self.lay.insertWidget(j, chip)
        self.reordered.emit(self.order())

    def move_chip(self, key: str, x: int) -> None:
        """Put a chip at the slot nearest to x (in this widget's coordinates)."""
        chip = self.chips[key]
        others = [k for k in self.order() if k != key]
        index = len(others)
        for i, k in enumerate(others):
            g = self.chips[k].geometry()
            if x < g.center().x():
                index = i
                break
        self.lay.removeWidget(chip)
        self.lay.insertWidget(index, chip)
        self.reordered.emit(self.order())
