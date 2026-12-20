"""Small shared widgets: level meter, status dot, labels, worker thread helper."""

from __future__ import annotations

import math
import threading
from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from dudecmd.ui.theme import FALLBACK_PALETTE, derived_colors

PALETTE = dict(FALLBACK_PALETTE)  # replaced by the active theme at startup
PALETTE.update({k: v for k, v in derived_colors(FALLBACK_PALETTE).items() if k not in PALETTE})
FONTS = {"title": ""}  # the theme's title font, for widgets that paint their own text
MOTION = {"reduced": False}  # Settings › Accessibility › Reduce motion, for painted widgets


def set_palette(palette: dict[str, str]) -> None:
    """The theme's colors, plus the shades the stylesheet derives from them (hairline,
    faint, field_border...), so painted widgets use the same ones."""
    PALETTE.update(palette)
    PALETTE.update({k: v for k, v in derived_colors(palette).items() if k not in palette})


def label(text: str = "", name: str | None = None, wrap: bool = False) -> QLabel:
    w = QLabel(text)
    if name:
        w.setObjectName(name)
    w.setWordWrap(wrap)
    # Padding in the theme (section headers have some on top) makes Qt treat a label as
    # framed and push its text in by half a letter, so it no longer lines up with the
    # boxes and text below it.
    w.setIndent(0)
    return w


EMPTY_HINT_X, EMPTY_HINT_Y = 12, 9  # where the hint sits inside the list


def empty_hint(view, text: str) -> QLabel:
    """A quiet line inside a list while it's empty, so an empty box doesn't look broken.
    Follows the list's contents on its own."""
    viewport = view.viewport()
    hint = QLabel(text, viewport)
    hint.setObjectName("emptyHint")
    hint.setWordWrap(True)  # wraps to the box, however narrow it gets
    hint.move(EMPTY_HINT_X, EMPTY_HINT_Y)

    def sync(*_args) -> None:
        try:
            w = max(40, viewport.width() - 2 * EMPTY_HINT_X)
            hint.resize(w, hint.heightForWidth(w))
            hint.setVisible(view.model().rowCount() == 0)
        except RuntimeError:  # the list is being torn down
            pass

    model = view.model()
    for sig in (model.rowsInserted, model.rowsRemoved, model.modelReset, model.layoutChanged):
        sig.connect(sync)
    hint._resize_watch = _OnResize(viewport, sync)
    sync()
    return hint


class _OnResize(QObject):
    """Calls back whenever the watched widget changes size."""

    def __init__(self, target: QWidget, callback: Callable[[], None]) -> None:
        super().__init__(target)
        self._callback = callback
        target.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Resize:
            self._callback()
        return False


class FlowLayout(QLayout):
    """Lays its widgets out in a row that wraps onto the next line when it runs out of
    room, so a row of buttons never makes its box wider than its widest button."""

    def __init__(self, parent=None, spacing: int = 6) -> None:
        super().__init__(parent)
        self._items = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i: int):  # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i: int):  # noqa: N802
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._place(QRect(0, 0, width, 0), move=False)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._place(rect, move=True)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _place(self, rect: QRect, move: bool) -> int:
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line_h = area.x(), area.y(), 0
        gap = self.spacing()
        for item in self._items:
            if item.widget() is not None and item.widget().isHidden():
                continue
            hint = item.sizeHint()
            if x > area.x() and x + hint.width() > area.right() + 1:
                x, y, line_h = area.x(), y + line_h + gap, 0
            if move:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + gap
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y() + m.bottom()


FIELD_LABEL_W = 104  # the label column in the Command and Sequence editors
EDITOR_NUMBER_W = 220  # number boxes in the editors


def field_label(text: str) -> QLabel:
    """A label for a field in an editor: one width everywhere, so the fields line up."""
    w = QLabel(text)
    w.setFixedWidth(FIELD_LABEL_W)
    return w


class FitScroll(QScrollArea):
    """A vertical-only scroll area that is never narrower than what it holds, so nothing
    gets cut off on the right (bigger text makes the contents wider)."""

    def __init__(self, floor: int = 0, parent=None) -> None:
        super().__init__(parent)
        self._floor = floor
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def setWidget(self, w: QWidget) -> None:  # noqa: N802 - Qt override
        super().setWidget(w)
        w.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt override
        if obj is self.widget() and event.type() == QEvent.Type.LayoutRequest:
            self.updateGeometry()
        return False

    def _need(self, width: int) -> int:
        bar = self.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent, None, self)
        return width + 2 * self.frameWidth() + bar

    def reserve_full_width(self) -> None:
        """Measure the contents with every part on show (an editor before anything is
        picked hides most of itself) and never get narrower than that, so picking
        something can't push the panel wider."""
        body = self.widget()
        if body is None:
            return
        hidden = [
            c
            for c in body.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
            if c.isHidden()
        ]
        for c in hidden:
            c.setVisible(True)
        if body.layout() is not None:
            body.layout().invalidate()
        full = body.minimumSizeHint().width()
        for c in hidden:
            c.setVisible(False)
        if body.layout() is not None:
            body.layout().invalidate()
        self._floor = max(self._floor, self._need(full))
        self.updateGeometry()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        base = super().minimumSizeHint()
        body = self.widget()
        if body is None:
            return base
        return QSize(max(self._floor, self._need(body.minimumSizeHint().width())), base.height())


class ShrinkTitle(QLabel):
    """A title that gives way: shortened to "Contract…" when the bar is tight, and gone
    when even that won't fit, instead of drawing under the buttons beside it."""

    def __init__(self, text: str = "", parent=None) -> None:
        super().__init__(text, parent)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)

    def shown_text(self) -> str:
        fm = self.fontMetrics()
        room = self.contentsRect().width()
        text = self.text()
        if fm.horizontalAdvance(text) <= room:
            return text
        short = fm.elidedText(text, Qt.TextElideMode.ElideRight, room)
        return short if len(short.rstrip("…").strip()) >= 4 else ""

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        text = self.shown_text()
        if not text:
            return
        p = QPainter(self)
        p.setPen(self.palette().color(self.foregroundRole()))
        p.drawText(self.contentsRect(), int(self.alignment() | Qt.AlignmentFlag.AlignVCenter), text)


class NoteLabel(QLabel):
    """A message line that takes no space at all while it has nothing to say."""

    def setText(self, text: str) -> None:  # noqa: N802 - Qt name
        super().setText(text)
        self.setVisible(bool(text))


def note(name: str | None = "muted", wrap: bool = True) -> NoteLabel:
    w = NoteLabel()
    if name:
        w.setObjectName(name)
    w.setWordWrap(wrap)
    w.setVisible(False)
    return w


def info_mark(text: str) -> QLabel:
    """A small ⓘ beside a heading: hover it for what the part is for."""
    mark = label("ⓘ", "muted")
    mark.setToolTip(text)
    mark.setAccessibleName("About this")
    mark.setAccessibleDescription(text)
    mark.setCursor(Qt.CursorShape.WhatsThisCursor)
    return mark


def editor_card(title: str, aside: QWidget | None = None) -> tuple[QFrame, QVBoxLayout]:
    """One part of an editor (Commands, Press, Reply) in its own box: a heading, an
    optional small note or control on the right, then whatever goes in the returned
    layout."""
    box = QFrame()
    box.setObjectName("editorCard")
    lay = QVBoxLayout(box)
    lay.setContentsMargins(14, 10, 14, 12)
    lay.setSpacing(8)
    head = QHBoxLayout()
    head.setContentsMargins(0, 0, 0, 0)
    head.setSpacing(8)
    head.addWidget(label(title, "cardSection"))
    if aside is None:
        head.addStretch(1)
    else:
        if isinstance(aside, QLabel):
            aside.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        head.addWidget(aside, 1)
    lay.addLayout(head)
    box.head = head  # for anything else that belongs beside the heading
    return box, lay


def hline() -> QFrame:
    f = QFrame()
    f.setFrameShape(QFrame.Shape.HLine)
    f.setStyleSheet(f"color: {PALETTE['border']};")
    return f


def row(*widgets, stretch_end: bool = True, spacing: int = 6) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setSpacing(spacing)
    for w in widgets:
        if isinstance(w, int):
            lay.addSpacing(w)
        elif w is None:
            lay.addStretch(1)
        elif isinstance(w, QWidget):
            lay.addWidget(w)
        else:
            lay.addLayout(w)
    if stretch_end:
        lay.addStretch(1)
    return lay


class LevelMeter(QWidget):
    """Input level bar in dBFS, fed by a getter (RMS 0..1) polled every 50 ms."""

    def __init__(self, getter: Callable[[], float], parent=None) -> None:
        super().__init__(parent)
        self.getter = getter
        self.setMinimumHeight(14)
        self.setMinimumWidth(160)
        self._db = -90.0
        self._peak = -90.0
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._tick)

    # Only poll while it's on screen: a hidden meter (another page, a closed dialog)
    # costs nothing.
    def showEvent(self, event) -> None:  # noqa: N802
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self) -> None:
        try:
            level = float(self.getter() or 0.0)
        except Exception:
            level = 0.0
        db = 20 * math.log10(max(level, 1e-5))
        was = (self._db, self._peak)
        self._db = max(db, self._db - 3)  # fall back smoothly
        self._peak = max(db, self._peak - 0.6)
        if max(was[0], self._db) <= -60 and max(was[1], self._peak) <= -60:
            return  # silent before and after: the bar shows nothing either way
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QColor(PALETTE["border"]))
        p.setBrush(QColor(PALETTE["raised"]))
        p.drawRoundedRect(r, 4, 4)
        frac = min(1.0, max(0.0, (self._db + 60) / 60))
        color = PALETTE["success"] if self._db < -6 else PALETTE["warning"]
        if frac > 0:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(color))
            p.drawRoundedRect(
                QRectF(r.x() + 1, r.y() + 1, (r.width() - 2) * frac, r.height() - 2), 3, 3
            )
        pk = min(1.0, max(0.0, (self._peak + 60) / 60))
        p.setPen(QColor(PALETTE["text"]))
        x = r.x() + (r.width() - 2) * pk
        p.drawLine(int(x), int(r.y() + 2), int(x), int(r.bottom() - 2))


class _Ground(QObject):
    """Paints a list's background itself, before its rows (see solid_ground)."""

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Paint:
            p = QPainter(obj)
            p.fillRect(event.rect(), QColor(PALETTE["background"]))
            p.end()
        return False


def solid_ground(view) -> None:
    """For a see-through list on the plain window background: paint that background
    itself, so Qt knows nothing shows through. Then scrolling moves the drawn rows and
    draws only the strip that comes into view, instead of every row and the whole
    window behind them. Not with a backdrop picture (it would hide it)."""
    vp = view.viewport()
    if vp.property("solid_ground"):
        return
    vp.setProperty("solid_ground", True)
    vp.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
    vp.installEventFilter(_Ground(vp))


def join_segments(group) -> None:
    """Side-by-side segment buttons share the line between them: it's the left edge of
    the button on the right. That line takes the accent when the button on its left is
    the picked one, so the picked button is outlined all the way round."""

    def mark(*_args) -> None:
        buttons = group.buttons()
        for before, b in zip(buttons, buttons[1:], strict=False):
            on = before.isChecked()
            if b.property("after_checked") != on:
                b.setProperty("after_checked", on)
                b.style().unpolish(b)
                b.style().polish(b)

    group.buttonToggled.connect(mark)
    mark()


class Dot(QWidget):
    """A small colored status dot."""

    def __init__(self, color: str = "#9D96AE", size: int = 10, parent=None) -> None:
        super().__init__(parent)
        self._color = color
        self.setFixedSize(size + 2, size + 2)

    def set_color(self, color: str) -> None:
        self._color = color
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self._color))
        p.drawEllipse(1, 1, self.width() - 2, self.height() - 2)


class QtCall(QObject):
    """Create on the Qt thread; call(fn) from any thread runs fn on the Qt thread."""

    _sig = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self._sig.connect(lambda fn: fn(), Qt.ConnectionType.QueuedConnection)

    def call(self, fn) -> None:
        self._sig.emit(fn)


class _Relay(QObject):
    done = Signal(object, object)  # result, error


_LIVE: set[_Relay] = set()  # relays waiting for their worker; dropped when delivered


def run_in_thread(fn: Callable[[], object], on_done: Callable[[object, Exception | None], None]):
    """Run fn on a worker thread; on_done(result, error) runs on the Qt thread."""
    relay = _Relay()
    _LIVE.add(relay)

    def deliver(r, e):
        _LIVE.discard(relay)
        on_done(r, e)

    relay.done.connect(deliver, Qt.ConnectionType.QueuedConnection)

    def work():
        try:
            result, err = fn(), None
        except Exception as exc:  # reported to the UI
            result, err = None, exc
        relay.done.emit(result, err)

    t = threading.Thread(target=work, daemon=True)
    t.start()
    return t


# -- scrolling stays in the box under the mouse ------------------------------------------


class ScrollContainment(QObject):
    """App-wide wheel rules.

    * A scrollable box (phrase list, step list, tables) scrolls itself and never hands the
      leftover wheel to the page around it, even at its top or bottom.
    * A spin box or drop-down that isn't being edited ignores the wheel, so scrolling a page
      past it can't change a value by accident; the page scrolls instead.
    """

    def eventFilter(self, obj, ev) -> bool:
        from PySide6.QtCore import QEvent
        from PySide6.QtWidgets import QAbstractScrollArea, QAbstractSpinBox, QComboBox

        if ev.type() != QEvent.Type.Wheel or not isinstance(obj, QWidget):
            return False
        dy = ev.angleDelta().y()
        if not dy or abs(ev.angleDelta().x()) > abs(dy):
            return False
        if isinstance(obj, (QAbstractSpinBox, QComboBox)) and not obj.hasFocus():
            area = _scroll_area_above(obj)
            if area is not None:
                _scroll(area, dy)
            return True
        area = obj.parentWidget()
        if isinstance(area, QAbstractScrollArea) and obj is area.viewport():
            bar = area.verticalScrollBar()
            if bar.maximum() > bar.minimum():
                _scroll(area, dy)
                return True
        return False


def _scroll_area_above(w):
    from PySide6.QtWidgets import QAbstractScrollArea

    p = w.parentWidget()
    while p is not None:
        if isinstance(p, QAbstractScrollArea):
            bar = p.verticalScrollBar()
            if bar.maximum() > bar.minimum():
                return p
        p = p.parentWidget()
    return None


def _scroll(area, dy: int) -> None:
    from PySide6.QtWidgets import QAbstractItemView, QApplication

    bar = area.verticalScrollBar()
    lines = QApplication.wheelScrollLines()
    step = bar.singleStep()
    if isinstance(area, QAbstractItemView) and area.verticalScrollMode() == (
        QAbstractItemView.ScrollMode.ScrollPerItem
    ):
        lines = max(1, lines)
    bar.setValue(bar.value() - round(dy / 120 * lines * step))


def install_scroll_containment(app) -> ScrollContainment:
    f = ScrollContainment(app)
    app.installEventFilter(f)
    return f


def coins_icon(size: int = 18) -> QIcon:
    """A small stack of gold coins, for Donate. Painted, so it's sharp at any scale."""
    scale = 3  # drawn large, shown small
    s = size * scale
    pm = QPixmap(s, s)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    w, h = s * 0.74, s * 0.24  # one coin seen from the side: an ellipse on a short rim
    rim = s * 0.09
    edge, face, shine = QColor("#9A6414"), QColor("#F2C14E"), QColor("#FBE3A0")
    side = QColor("#D69A2D")
    for i, dx in enumerate((0.0, -0.05, 0.04)):  # bottom coin first, a little uneven
        x = (s - w) / 2 + dx * s
        # The stack runs from 0.26 to 0.97 of the height; lift it so it sits in the
        # middle of its square and lines up with text beside it.
        y = s - h - rim - i * (rim + s * 0.1) - s * 0.145
        p.setPen(QPen(edge, scale * 0.8))
        p.setBrush(side)
        body = QPainterPath()
        body.moveTo(x, y + h / 2)
        body.lineTo(x, y + h / 2 + rim)
        body.arcTo(QRectF(x, y + rim, w, h), 180, 180)
        body.lineTo(x + w, y + h / 2)
        body.closeSubpath()
        p.drawPath(body)
        p.setBrush(face)
        p.drawEllipse(QRectF(x, y, w, h))
        p.setPen(QPen(shine, scale * 0.8))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(x + w * 0.2, y + h * 0.22, w * 0.6, h * 0.56))
    p.end()
    pm.setDevicePixelRatio(scale)
    return QIcon(pm)


class keep_scroll:  # noqa: N801 - used like a function: `with keep_scroll(view):`
    """Refill a list without losing your place: the scroll position (both ways) is put
    back after the list is rebuilt, and again once Qt has laid it out. Every list that
    is cleared and filled again while someone is working in it goes through this
    (docs/DESIGN.md, Layout)."""

    def __init__(self, view) -> None:
        self.view = view

    def __enter__(self):
        self.v = self.view.verticalScrollBar().value()
        self.h = self.view.horizontalScrollBar().value()
        return self

    def __exit__(self, *_exc) -> None:
        from PySide6.QtCore import QTimer

        view, v, h = self.view, self.v, self.h

        def put_back() -> None:
            view.verticalScrollBar().setValue(v)
            view.horizontalScrollBar().setValue(h)
            cur = view.currentIndex() if hasattr(view, "currentIndex") else None
            if cur is not None and cur.isValid():  # ...unless the picked row is off screen
                view.scrollTo(cur, view.ScrollHint.EnsureVisible)

        put_back()
        QTimer.singleShot(0, view, put_back)  # after the new rows are laid out
