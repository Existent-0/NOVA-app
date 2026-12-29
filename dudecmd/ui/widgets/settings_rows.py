"""The pieces Settings is built from: a switch, a setting row and a quiet group of rows.

A row is the setting's name, an optional one-line hint under it, and its control on the
right. Rows sit in a group: a soft box with a heading above it and hairlines between the
rows. A row with › opens a page of its own.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEasingCurve, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from dudecmd.ui.widgets.common import MOTION, PALETTE, join_segments, label
from dudecmd.ui.widgets.rows import icon_size, set_icon, size_icon

ROW_MARGINS = (14, 9, 14, 9)
DIM = 0.55  # a group the current choice doesn't use


def _color(key: str, fallback: str) -> QColor:
    if key in PALETTE:
        return QColor(PALETTE[key])
    from dudecmd.ui.theme import derived_colors

    return QColor(derived_colors(PALETTE).get(key, fallback))


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor.fromRgbF(
        a.redF() + (b.redF() - a.redF()) * t,
        a.greenF() + (b.greenF() - a.greenF()) * t,
        a.blueF() + (b.blueF() - a.blueF()) * t,
        a.alphaF() + (b.alphaF() - a.alphaF()) * t,
    )


class Switch(QCheckBox):
    """An on/off switch. Underneath it's a tick box, so isChecked, toggled and screen
    readers all work as before; it only draws itself as a sliding switch. The knob glides
    across and the colors blend when it changes, unless Reduce motion is on or it isn't
    on screen."""

    SLIDE_MS = 160

    def __init__(self, name: str = "", checked: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.setAccessibleName(name)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # Tab reaches it; a click doesn't leave a focus ring behind.
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._pos = 1.0 if checked else 0.0  # where the knob is drawn: 0 off, 1 on
        self._slide = QVariantAnimation(self)
        self._slide.setDuration(self.SLIDE_MS)
        self._slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._slide.valueChanged.connect(self._moved)
        self.toggled.connect(self._glide)

    def _moved(self, value) -> None:
        self._pos = float(value)
        self.update()

    def _glide(self, on: bool) -> None:
        end = 1.0 if on else 0.0
        self._slide.stop()
        if MOTION["reduced"] or not self.isVisible():
            self._pos = end
            self.update()
            return
        self._slide.setStartValue(self._pos)
        self._slide.setEndValue(end)
        self._slide.start()

    def _track(self) -> QSize:
        h = max(20, round(self.fontMetrics().height() * 1.25))
        return QSize(round(h * 1.75), h)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt name
        t = self._track()
        return QSize(t.width() + 6, t.height() + 6)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return self.sizeHint()

    def hitButton(self, pos) -> bool:  # noqa: N802 - Qt name
        return self.rect().contains(pos)

    def paintEvent(self, _e) -> None:  # noqa: N802 - Qt name
        t = self._track()
        r = QRectF(
            (self.width() - t.width()) / 2, (self.height() - t.height()) / 2, t.width(), t.height()
        )
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.45)
        if self._slide.state() != QVariantAnimation.State.Running:
            # Changed with its signals blocked, or settled: draw where it really is.
            self._pos = 1.0 if self.isChecked() else 0.0
        k = self._pos
        hot = self.underMouse() and self.isEnabled()
        radius = r.height() / 2
        if self.hasFocus():
            p.setPen(QPen(_color("accent_light", "#B497E0"), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(-2.5, -2.5, 2.5, 2.5), radius + 2.5, radius + 2.5)
        on_fill = _color("accent", "#7851A9")
        on_edge = _color("accent_light", "#B497E0") if hot else on_fill
        off_fill = _color("raised", "#221D2E")
        off_edge = _color("accent", "#7851A9") if hot else _color("field_border", "#665E7A")
        p.setPen(QPen(_mix(off_edge, on_edge, k), 1))
        p.setBrush(_mix(off_fill, on_fill, k))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
        d = r.height() - 6
        left, right = r.left() + 3, r.right() - 3 - d
        x = left + (right - left) * k
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_mix(_color("muted", "#9D96AE"), QColor("#FFFFFF"), k))
        p.drawEllipse(QRectF(x, r.top() + 3, d, d))
        p.end()


class SettingRow(QFrame):
    """One setting: its name and hint on the left, its controls on the right.

    `below` goes under the whole row, full width (a list of keys, a tip). `opens` makes
    the row a link to a page of its own, with › on the right."""

    def __init__(
        self,
        name: str,
        hint: str | QWidget = "",
        *controls: QWidget,
        below: QWidget | None = None,
        opens: Callable[[], None] | None = None,
        keywords: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("settingRow")
        self.name = name
        self.keywords = keywords
        self._opens = opens
        # Every piece is placed inside the row before it's shown or hidden. A label shown
        # while it has no parent counts as a window of its own: Windows makes a real one
        # and throws it away, about 30 ms a row (Settings took seconds to open).
        outer = QVBoxLayout(self)
        outer.setContentsMargins(*ROW_MARGINS)
        outer.setSpacing(8)
        has_line = bool(name or controls or opens is not None)
        line = QHBoxLayout()
        line.setSpacing(10)
        if has_line:
            outer.addLayout(line)
        text = QVBoxLayout()
        text.setSpacing(2)
        line.addLayout(text, 1)
        text.addStretch(1)  # name and hint stay together beside a tall control
        self.name_label = label(name, "rowName", wrap=True)
        self.name_label.setParent(self)
        self.hint_label = label("", "rowHint", wrap=True)
        self.hint_label.setParent(self)
        text.addWidget(self.name_label)
        if isinstance(hint, QWidget):
            text.addWidget(hint, 0, Qt.AlignmentFlag.AlignLeft)
        text.addWidget(self.hint_label)
        text.addStretch(1)
        if isinstance(hint, QWidget):
            self.hint_label.setVisible(False)
        else:
            self.set_hint(hint)
        for c in controls:
            line.addWidget(c, 0, Qt.AlignmentFlag.AlignVCenter)
        if opens is not None:
            self.chevron = QPushButton("", self)
            self.chevron.setObjectName("rowChevron")
            set_icon(self.chevron, "chevron-right")
            size_icon(self.chevron, QSize(16, 16))
            self.chevron.setFixedSize(28, 28)
            self.chevron.setAccessibleName(f"Open {name}")
            self.chevron.setCursor(Qt.CursorShape.PointingHandCursor)
            self.chevron.clicked.connect(opens)
            line.addWidget(self.chevron, 0, Qt.AlignmentFlag.AlignVCenter)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        if name and controls:
            first = controls[0]
            if not first.accessibleName():
                first.setAccessibleName(name)
            self.name_label.setBuddy(first)
        if not has_line:  # just the widget below: no empty line above it
            self.name_label.setVisible(False)
            self.hint_label.setVisible(False)
        if below is not None:
            outer.addWidget(below)
        self.below = below

    def set_hint(self, text: str) -> None:
        rich = "<b>" in text or "<a " in text
        self.hint_label.setTextFormat(Qt.TextFormat.RichText if rich else Qt.TextFormat.PlainText)
        self.hint_label.setText(text)
        self.hint_label.setVisible(bool(text))

    def hint(self) -> str:
        return self.hint_label.text()

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802 - Qt name
        if self._opens is not None and e.button() == Qt.MouseButton.LeftButton:
            self._opens()
            return
        super().mouseReleaseEvent(e)


class _FoldBanner(QFrame):
    """The top of a folded group's box: why it doesn't apply, and an arrow on the right to
    open it and look. Click anywhere on it."""

    clicked = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("foldBanner")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(ROW_MARGINS[0], 8, ROW_MARGINS[2] - 4, 8)
        lay.setSpacing(8)
        self.caption = label("", "muted")
        self.arrow = QToolButton(self)
        self.arrow.setObjectName("foldButton")
        self.arrow.setAutoRaise(True)
        self.arrow.setFixedSize(icon_size(QSize(22, 22)))
        self.arrow.clicked.connect(self.clicked.emit)
        lay.addWidget(self.caption, 1)
        lay.addWidget(self.arrow, 0, Qt.AlignmentFlag.AlignVCenter)

    def mousePressEvent(self, e) -> None:  # noqa: N802 - Qt name
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            return
        super().mousePressEvent(e)


class SettingsGroup(QWidget):
    """A heading over a soft box of rows, with hairlines between them."""

    def __init__(self, title: str = "", parent: QWidget | None = None) -> None:
        # Made inside its page, never on its own: a widget with no parent is styled as a
        # window of its own, which is slow.
        super().__init__(parent)
        self.setObjectName("settingsGroupBox")
        self.title = title
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.heading = label(title, "groupTitle")
        lay.addWidget(self.heading)
        self.heading.setVisible(bool(title))
        self.box = QFrame(self)
        self.box.setObjectName("settingsGroup")
        inner = QVBoxLayout(self.box)
        inner.setContentsMargins(1, 1, 1, 1)
        inner.setSpacing(0)
        # While the group doesn't apply, the box folds down to a banner saying why, with
        # an arrow to open it and look (still grayed out).
        self.banner = _FoldBanner(self.box)
        self.banner.clicked.connect(self._toggle_open)
        self.banner.setVisible(False)
        self.caption = self.banner.caption
        self.fold_btn = self.banner.arrow
        inner.addWidget(self.banner)
        self.body = QWidget(self.box)  # the rows
        self.body.setObjectName("settingsGroupBody")
        self._rows = QVBoxLayout(self.body)
        self._rows.setContentsMargins(0, 0, 0, 0)
        self._rows.setSpacing(0)
        inner.addWidget(self.body)
        self._folded = ""  # the caption while this group doesn't apply
        self._open = False
        lay.addWidget(self.box)
        self.rows: list[SettingRow] = []
        self._after_box = QWidget(self)  # notes under the box; folded away with it
        self._after = QVBoxLayout(self._after_box)
        self._after.setContentsMargins(2, 0, 2, 0)
        self._after.setSpacing(4)
        lay.addWidget(self._after_box)

    def add(self, row: SettingRow) -> SettingRow:
        row.setProperty("divider", bool(self.rows))
        self.rows.append(row)
        self._rows.addWidget(row)
        row.group = self  # type: ignore[attr-defined]
        return row

    def row(self, *args, **kw) -> SettingRow:
        return self.add(SettingRow(*args, parent=self.body, **kw))

    def note(self, widget: QWidget) -> QWidget:
        """A line under the box (a warning, say)."""
        self._after.addWidget(widget)
        return widget

    def set_dim(self, dim: bool, folded: str = "") -> None:
        """Grayed out and switched off: the current choice doesn't use these. With
        `folded`, the box also folds down to a banner with that short caption ("Not
        available with Open Mic mode") and an arrow on the right to open it and look."""
        self.set_fold(folded if dim else "", dim)

    def set_fold(self, caption: str, dim: bool = False) -> None:
        """Fold the box down to a banner with this caption and an arrow that opens it.
        Not grayed out unless `dim`: a long group can start folded and still be in use."""
        self.setProperty("dim", dim)
        self._folded = caption
        self.banner.setVisible(bool(self._folded))
        self.caption.setText(self._folded)
        self._show_fold()

    def open_up(self) -> None:
        """Unfold it, if it's folded."""
        if not self.is_open():
            self._toggle_open()

    def add_action(self, button: QWidget) -> None:
        """A button on the banner, before the arrow. It works while the rows are grayed."""
        lay = self.banner.layout()
        lay.insertWidget(lay.count() - 1, button, 0, Qt.AlignmentFlag.AlignVCenter)

    def _toggle_open(self) -> None:
        self._open = not self._open
        self._show_fold()

    def is_open(self) -> bool:
        return not self._folded or self._open

    def _show_fold(self) -> None:
        shown = self.is_open()
        self.body.setVisible(shown)
        self._after_box.setVisible(shown)
        set_icon(self.fold_btn, "chevron-down" if shown else "chevron-right", QSize(16, 16))
        word = "Hide" if shown else "Show"
        self.fold_btn.setToolTip(f"{word} these settings")
        self.fold_btn.setAccessibleName(f"{word} {self.title}")
        self.banner.setProperty("open", shown)
        self.banner.style().unpolish(self.banner)
        self.banner.style().polish(self.banner)
        # Switched off: the rows, or the whole group when it doesn't fold. Grayed out the
        # same way; a folded group's heading and banner stay clear.
        dim = self.is_dim()
        self.body.setEnabled(not dim)
        self._after_box.setEnabled(not dim)
        self.setGraphicsEffect(None)
        self.body.setGraphicsEffect(None)
        if dim:
            target = self.body if self._folded else self
            fade = QGraphicsOpacityEffect(target)
            fade.setOpacity(DIM)
            target.setGraphicsEffect(fade)

    def is_dim(self) -> bool:
        return bool(self.property("dim"))


class LinkButton(QPushButton):
    """A word in the link color that does something: Edit…, Change, Reset This Page."""

    def __init__(self, text: str, tip: str = "") -> None:
        super().__init__(text)
        self.setObjectName("rowLink")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if tip:
            self.setToolTip(tip)


class Segments(QWidget):
    """A few choices side by side, one picked (How You Talk)."""

    picked = Signal(str)

    def __init__(self, choices: list[tuple[str, str]]) -> None:
        from PySide6.QtWidgets import QButtonGroup

        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, QPushButton] = {}
        for i, (key, text) in enumerate(choices):
            b = QPushButton(text)
            b.setObjectName("segment")
            b.setProperty(
                "edge", "first" if i == 0 else "last" if i == len(choices) - 1 else "middle"
            )
            b.setCheckable(True)
            b.setMinimumHeight(32)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.toggled.connect(lambda on, k=key: on and self.picked.emit(k))
            self.group.addButton(b)
            lay.addWidget(b, 1)
            self.buttons[key] = b
        join_segments(self.group)


def back_link(text: str, go: Callable[[], None]) -> QPushButton:
    b = LinkButton(f"‹ {text}")
    b.setObjectName("backLink")
    b.clicked.connect(go)
    return b


__all__ = [
    "LinkButton",
    "Segments",
    "SettingRow",
    "SettingsGroup",
    "Switch",
    "back_link",
]
