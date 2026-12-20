"""Add Message / Edit Message: the pop-up for a sequence's message step.

Text, an icon, a color and which overlay shows it, with a preview of how it will look.
The same settings stay editable in the sequence editor under the step list.
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from dudecmd.store.commands import (
    MAIN_OVERLAY,
    MAX_MESSAGE_LEN,
    MESSAGE_ICONS,
    MESSAGE_STEP,
    OWN_OVERLAY,
    SequenceStep,
)
from dudecmd.ui.widgets.common import PALETTE, FlowLayout, join_segments, label

# Colors a message can take ("" = the overlay's own text color).
MESSAGE_COLORS = {
    "": "Overlay Color",
    "#B497E0": "Purple",
    "#3FB68B": "Green",
    "#E0A23A": "Amber",
    "#E05561": "Red",
    "#5AA9E6": "Blue",
    "#FFFFFF": "White",
}
CUSTOM = "custom"


def swatch(color: str) -> QIcon:
    """A small rounded square of the color, for color choices."""
    pm = QPixmap(16, 16)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QColor(PALETTE["border"]))
    p.setBrush(QColor(color))
    p.drawRoundedRect(1, 1, 14, 14, 3, 3)
    p.end()
    return QIcon(pm)


class MessagePreview(QWidget):
    """Roughly how the overlay will show it: colored edge, sequence name, the line."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.text, self.icon, self.color = "", "", ""
        self.setMinimumHeight(78)

    def set_message(self, text: str, icon: str, color: str) -> None:
        self.text, self.icon, self.color = text, icon, color
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802 - Qt override
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        shape = QPainterPath()
        shape.addRoundedRect(r, 10, 10)
        p.fillPath(shape, QColor(PALETTE["background"]))
        color = QColor(self.color or PALETTE["text"])
        p.save()
        p.setClipPath(shape)
        p.fillRect(QRectF(r.left(), r.top(), 5, r.height()), color)
        p.restore()
        p.setPen(QColor(PALETTE["border"]))
        p.drawPath(shape)
        cap = QFont(self.font())
        cap.setPointSizeF(max(7.5, cap.pointSizeF() * 0.85))
        cap.setWeight(QFont.Weight.DemiBold)
        p.setFont(cap)
        p.setPen(color)
        p.drawText(QRectF(r.left() + 18, r.top() + 8, r.width() - 30, 18), "●  Sequence")
        big = QFont(self.font())
        big.setPointSizeF(big.pointSizeF() * 1.6)
        big.setWeight(QFont.Weight.DemiBold)
        p.setFont(big)
        line = f"{self.icon} {self.text}".strip() if self.icon else self.text
        fm = QFontMetrics(big)
        box = QRectF(r.left() + 18, r.top() + 30, r.width() - 30, fm.height())
        shown = fm.elidedText(line or "Your message", Qt.TextElideMode.ElideRight, int(box.width()))
        p.drawText(box, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shown)
        p.end()


def _chip(text: str, group: QButtonGroup, layout, tip: str = "") -> QPushButton:
    b = QPushButton(text)
    b.setObjectName("chip")
    b.setCheckable(True)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if tip:
        b.setToolTip(tip)
    group.addButton(b)
    layout.addWidget(b)
    return b


class MessageDialog(QDialog):
    def __init__(self, parent=None, step: SequenceStep | None = None) -> None:
        super().__init__(parent)
        editing = step is not None
        step = step or SequenceStep(MESSAGE_STEP, message="")
        self.setWindowTitle("Edit Message" if editing else "Add Message")
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 14)
        lay.setSpacing(10)
        lay.addWidget(label(self.windowTitle(), "title"))
        lay.addWidget(
            label(
                "Shows on the overlay when the sequence reaches this step, like “Reload "
                "missiles”. It presses nothing and takes no time.",
                "subtitle",
                wrap=True,
            )
        )

        lay.addWidget(label("Message", "section"))
        self.text = QLineEdit(step.message)
        self.text.setMaxLength(MAX_MESSAGE_LEN)
        self.text.setPlaceholderText("For example: Reload missiles")
        self.text.textChanged.connect(self._changed)
        lay.addWidget(self.text)

        lay.addWidget(label("Icon", "section"))
        self.icons = QButtonGroup(self)
        flow = FlowLayout()
        self.icon_buttons: dict[str, QPushButton] = {}
        for icon, name in MESSAGE_ICONS.items():
            b = _chip(f"{icon}  {name}" if icon else name, self.icons, flow)
            b.clicked.connect(self._changed)
            self.icon_buttons[icon] = b
        self.icon_buttons.get(step.icon, self.icon_buttons[""]).setChecked(True)
        lay.addLayout(flow)

        lay.addWidget(label("Color", "section"))
        self.colors = QButtonGroup(self)
        flow = FlowLayout()
        self.color_buttons: dict[str, QPushButton] = {}
        for color, name in MESSAGE_COLORS.items():
            b = _chip(name, self.colors, flow)
            if color:
                b.setIcon(swatch(color))
            b.clicked.connect(self._changed)
            self.color_buttons[color] = b
        self.custom = _chip("Custom", self.colors, flow, "Pick any color")
        self.custom.clicked.connect(self._pick_custom)
        self.custom_color = ""
        lay.addLayout(flow)
        if step.color in self.color_buttons:
            self.color_buttons[step.color].setChecked(True)
        else:
            self._set_custom(step.color)

        lay.addWidget(label("Show On", "section"))
        where = QHBoxLayout()
        where.setSpacing(0)
        self.where = QButtonGroup(self)
        self.where_buttons: dict[str, QPushButton] = {}
        for i, (key, text, tip) in enumerate(
            (
                (MAIN_OVERLAY, "Command Overlay", "The overlay that shows your commands"),
                (
                    OWN_OVERLAY,
                    "Custom Messages",
                    "A second box with its own place, size, and look. Arrange it in "
                    "Settings › Overlays.",
                ),
            )
        ):
            b = QPushButton(text)
            b.setObjectName("segment")
            b.setProperty("edge", "first" if i == 0 else "last")
            b.setCheckable(True)
            b.setMinimumHeight(30)  # segments have no height of their own
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            self.where.addButton(b)
            where.addWidget(b, 1)
            self.where_buttons[key] = b
        join_segments(self.where)
        self.where_buttons.get(step.overlay, self.where_buttons[MAIN_OVERLAY]).setChecked(True)
        lay.addLayout(where)

        lay.addWidget(label("Preview", "section"))
        self.preview = MessagePreview()
        lay.addWidget(self.preview)

        buttons = QDialogButtonBox()
        self.ok = buttons.addButton(
            "Save" if editing else "Add", QDialogButtonBox.ButtonRole.AcceptRole
        )
        self.ok.setObjectName("primary")
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addStretch(1)  # any spare height goes below, not between the sections
        lay.addWidget(buttons)
        self.text.setFocus()
        self._changed()
        self.resize(560, lay.heightForWidth(560) if lay.hasHeightForWidth() else 0)

    def _set_custom(self, color: str) -> None:
        self.custom_color = color
        self.custom.setText(f"Custom {color.upper()}" if color else "Custom")
        self.custom.setIcon(swatch(color) if color else QIcon())
        if color:
            self.custom.setChecked(True)

    def _pick_custom(self) -> None:
        c = QColorDialog.getColor(QColor(self.custom_color or "#FFFFFF"), self, "Message Color")
        if c.isValid():
            self._set_custom(c.name().upper())
        elif not self.custom_color:
            self.color_buttons[""].setChecked(True)
        self._changed()

    def color(self) -> str:
        if self.custom.isChecked():
            return self.custom_color
        return next((c for c, b in self.color_buttons.items() if b.isChecked()), "")

    def icon(self) -> str:
        return next((i for i, b in self.icon_buttons.items() if b.isChecked()), "")

    def overlay(self) -> str:
        return next((k for k, b in self.where_buttons.items() if b.isChecked()), MAIN_OVERLAY)

    def _changed(self, *_args) -> None:
        self.preview.set_message(self.text.text().strip(), self.icon(), self.color())
        self.ok.setEnabled(bool(self.text.text().strip()))

    def step(self) -> SequenceStep:
        return SequenceStep(
            MESSAGE_STEP,
            message=self.text.text().strip()[:MAX_MESSAGE_LEN],
            icon=self.icon(),
            color=self.color(),
            overlay=self.overlay(),
        )

    def apply_to(self, st: SequenceStep) -> None:
        new = self.step()
        st.message, st.icon, st.color, st.overlay = new.message, new.icon, new.color, new.overlay
