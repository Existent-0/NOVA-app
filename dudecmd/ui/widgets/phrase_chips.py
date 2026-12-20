"""A phrase list shown as chips: each phrase a small purple pill with × to remove it.
Still a QListWidget underneath, so double-click edits a phrase in place and right-click
sets how strictly it matches (widgets/phrase_modes.py). The list is as tall as its chips,
never taller, so it never scrolls."""

from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from dudecmd.ui.widgets.common import PALETTE
from dudecmd.ui.widgets.phrase_modes import LABELS, MODE_ROLE, PhraseModeDelegate

CHIP_H = 26
X_W = 18  # the × button inside a chip
PAD_L, PAD_R = 11, 4
SPACING = 3  # around each chip, so 6 between two


def _c(key: str, fallback: str) -> QColor:
    return QColor(PALETTE.get(key, fallback))


def _tag_font(font: QFont) -> QFont:
    f = QFont(font)
    f.setPointSizeF(max(6.5, f.pointSizeF() * 0.72))
    f.setWeight(QFont.Weight.DemiBold)
    return f


class ChipDelegate(PhraseModeDelegate):
    def _parts(self, option, index) -> tuple[int, int]:
        """(text width, tag width incl. gap)."""
        fm = QFontMetrics(option.font)
        tw = fm.horizontalAdvance(index.data() or "")
        mode = index.data(MODE_ROLE)
        tag = 0
        if mode in LABELS:
            tag = QFontMetrics(_tag_font(option.font)).horizontalAdvance(LABELS[mode]) + 10 + 6
        return tw, tag

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        tw, tag = self._parts(option, index)
        h = max(CHIP_H, QFontMetrics(option.font).height() + 8)
        return QSize(PAD_L + tw + tag + 2 + X_W + PAD_R, h)

    @staticmethod
    def x_rect(rect: QRect) -> QRectF:
        r = QRectF(rect)
        return QRectF(r.right() - PAD_R - X_W + 1, r.center().y() - X_W / 2 + 0.5, X_W, X_W)

    def paint(self, p: QPainter, option, index) -> None:
        r = QRectF(option.rect).adjusted(0.5, 0.5, -0.5, -0.5)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if option.widget is not None and not option.widget.isEnabled():
            p.setOpacity(0.4)  # switched off, like a greyed-out box
        p.setPen(QPen(_c("accent_light" if selected else "accent", "#7851A9"), 1))
        p.setBrush(_c("accent_deep", "#4B2A73"))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        tw, tag = self._parts(option, index)
        p.setFont(option.font)
        p.setPen(QColor("#FFFFFF"))
        text_r = QRectF(r.left() + PAD_L, r.top(), tw + 1, r.height())
        p.drawText(text_r, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, index.data())
        mode = index.data(MODE_ROLE)
        if mode in LABELS:
            f = _tag_font(option.font)
            fm = QFontMetrics(f)
            w, h = fm.horizontalAdvance(LABELS[mode]) + 10, fm.height() + 2
            box = QRectF(text_r.right() + 6, r.center().y() - h / 2, w, h)
            p.setPen(_c("warning" if mode == "strict" else "accent_light", "#B497E0"))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(box, 3, 3)
            p.setFont(f)
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, LABELS[mode])
        x = self.x_rect(option.rect)
        if hover:
            view = option.widget
            pos = view.viewport().mapFromGlobal(view.cursor().pos()) if view else None
            if pos is not None and x.contains(pos.toPointF()):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(_c("accent", "#7851A9"))
                p.drawEllipse(x)
        pen = QPen(QColor("#D9CDEE"), 1.4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        c, d = x.center(), 3.2
        p.drawLine(c.x() - d, c.y() - d, c.x() + d, c.y() + d)
        p.drawLine(c.x() - d, c.y() + d, c.x() + d, c.y() - d)
        p.restore()

    def updateEditorGeometry(self, editor, option, index) -> None:  # noqa: N802
        r = option.rect
        editor.setGeometry(r.adjusted(PAD_L - 4, 1, -(X_W + PAD_R), -1))


class ChipList(QListWidget):
    """Phrases as chips that wrap. × (or Delete) asks to remove one."""

    remove_requested = Signal(object)  # the QListWidgetItem

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("phraseChips")
        self.setProperty("flat", True)
        self.setViewMode(QListView.ViewMode.ListMode)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setSpacing(SPACING)
        self.setUniformItemSizes(False)
        self.setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.setFrameShape(QListWidget.Shape.NoFrame)
        self.setContentsMargins(0, 0, 0, 0)
        self.setViewportMargins(-SPACING, -SPACING, -SPACING, -SPACING)  # chips flush left
        m = self.model()
        for sig in (m.rowsInserted, m.rowsRemoved, m.modelReset, m.dataChanged, m.layoutChanged):
            sig.connect(self._later)

    def chips(self) -> None:
        """Draw the phrases as chips. Call after anything else sets a delegate."""
        self.setItemDelegate(ChipDelegate(self))
        self._later()

    def _later(self, *_args) -> None:
        QTimer.singleShot(0, self._fit)

    def _fit(self) -> None:
        """As tall as the chips need."""
        bottom = 0
        for i in range(self.count()):
            bottom = max(bottom, self.visualItemRect(self.item(i)).bottom())
        h = max(CHIP_H, bottom + 1 - SPACING) if self.count() else CHIP_H
        hint = self.viewport().findChild(QLabel, "emptyHint")
        if hint is not None and not self.count():  # room for the "No commands yet" line
            hint.move(SPACING, SPACING + 2)
            h = max(h, hint.y() + hint.height() + 2)
        if self.height() != h:
            self.setFixedHeight(h)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self._later()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        pos = event.position().toPoint()
        item = self.itemAt(pos)
        if item is not None and event.button() == Qt.MouseButton.LeftButton:
            if ChipDelegate.x_rect(self.visualItemRect(item)).contains(event.position()):
                self.remove_requested.emit(item)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        self.viewport().update()  # the × lights up under the mouse
        super().mouseMoveEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.state() != (
            QAbstractItemView.State.EditingState
        ):
            for item in self.selectedItems():
                self.remove_requested.emit(item)
            return
        super().keyPressEvent(event)


def add_field(placeholder: str = "Add a command…", tip: str = "") -> QLineEdit:
    """The dashed "Add a command…" box that sits after the chips. Enter adds."""
    e = QLineEdit()
    e.setObjectName("addChip")
    e.setPlaceholderText(placeholder)
    e.setToolTip(tip or "Type a command and press Enter to add it")
    e.setMinimumWidth(QFontMetrics(e.font()).horizontalAdvance(placeholder) + 40)
    return e


class ChipField(QWidget):
    """A short list of words or phrases in Settings (wake phrases, filler words): chips
    with × to remove, and the dashed box under them to add more. Commas add several at
    once. Double-click a chip to edit it."""

    changed = Signal()

    def __init__(
        self,
        values: list[str],
        placeholder: str,
        tip: str,
        lower: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.lower = lower
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.chips = ChipList()
        self.chips.chips()
        self.chips.remove_requested.connect(self._remove)
        self.chips.itemChanged.connect(self._edited)
        lay.addWidget(self.chips)
        self.add = add_field(placeholder, tip)
        self.add.setMinimumWidth(0)
        self.add.returnPressed.connect(self._add_typed)
        lay.addWidget(self.add)
        self.set_values(values)

    def _clean(self, text: str) -> str:
        text = " ".join(text.split())
        return text.lower() if self.lower else text

    def _has(self, text: str, skip=None) -> bool:
        return any(
            self.chips.item(i) is not skip and self.chips.item(i).text().lower() == text.lower()
            for i in range(self.chips.count())
        )

    def _item(self, text: str) -> None:
        it = QListWidgetItem(text)
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
        self.chips.addItem(it)

    def set_values(self, values: list[str]) -> None:
        self.chips.blockSignals(True)
        self.chips.clear()
        for v in values:
            v = self._clean(v)
            if v and not self._has(v):
                self._item(v)
        self.chips.blockSignals(False)
        self.chips._later()

    def values(self) -> list[str]:
        """The chips, plus anything typed in the box but not added yet."""
        out = [self.chips.item(i).text() for i in range(self.chips.count())]
        for part in self.add.text().split(","):
            part = self._clean(part)
            if part and part.lower() not in {o.lower() for o in out}:
                out.append(part)
        return out

    def setEnabled(self, on: bool) -> None:  # noqa: N802
        super().setEnabled(on)
        self.chips.viewport().update()

    def focus_add(self) -> None:
        self.add.setFocus()

    def _add_typed(self) -> None:
        added = False
        for part in self.add.text().split(","):
            part = self._clean(part)
            if part and not self._has(part):
                self._item(part)
                added = True
        self.add.clear()
        if added:
            self.changed.emit()

    def _remove(self, item) -> None:
        self.chips.takeItem(self.chips.row(item))
        self.changed.emit()

    def _edited(self, item) -> None:
        text = self._clean(item.text())
        self.chips.blockSignals(True)
        if not text or self._has(text, skip=item):
            self.chips.takeItem(self.chips.row(item))  # emptied, or now a repeat
        elif text != item.text():
            item.setText(text)
        self.chips.blockSignals(False)
        self.chips._later()
        self.changed.emit()
