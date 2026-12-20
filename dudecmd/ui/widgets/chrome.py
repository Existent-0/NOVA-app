"""The main window's shared pieces: panel headings, the live status pill in the top bar,
and the small widgets it's made of. Sizes come from widgets/metrics.py."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QLabel, QSizePolicy, QWidget

from dudecmd.ui.widgets import metrics
from dudecmd.ui.widgets.common import PALETTE, Dot, label


class PaneHead(QFrame):
    """A panel's heading row: 48 px, a hairline under it, content 16 px from the edge.
    With a title it shows it (Saira, like every panel heading); add widgets with add()."""

    def __init__(self, title: str = "", parent=None, *, height: int = metrics.HEAD) -> None:
        super().__init__(parent)
        self.setObjectName("paneHead")
        self.setMinimumHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(metrics.PAD, 0, metrics.PAD, 0)
        self.lay.setSpacing(metrics.GAP)
        self.title = label(title, "dockTitle") if title else None
        if self.title is not None:
            self.lay.addWidget(self.title)

    def add(self, w: QWidget, stretch: int = 0) -> QWidget:
        self.lay.addWidget(w, stretch, Qt.AlignmentFlag.AlignVCenter)
        return w

    def stretch(self) -> None:
        self.lay.addStretch(1)


class ElidedLabel(QLabel):
    """One line of text that ends in … when there isn't room, instead of widening its
    parent. The full text is the tooltip."""

    def __init__(self, text: str = "", parent=None) -> None:
        super().__init__(parent)
        self._full = ""
        # As wide as the text, and no wider; it gives way (with …) when room runs out.
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802
        self._full = text
        self.setToolTip(text)
        self.updateGeometry()
        self._fit()

    def full_text(self) -> str:
        return self._full

    def text(self) -> str:  # noqa: D102 - tests and callers want the whole line
        return self._full

    def sizeHint(self) -> QSize:  # noqa: N802
        fm = self.fontMetrics()
        return QSize(fm.horizontalAdvance(self._full) + 2, fm.height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.fontMetrics().horizontalAdvance("…") * 4, self.fontMetrics().height())

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        shown = self.fontMetrics().elidedText(
            self._full, Qt.TextElideMode.ElideRight, max(0, self.width())
        )
        QLabel.setText(self, shown)


class MicBars(QWidget):
    """Four small bars that follow the microphone while it's listening, and lie flat
    otherwise. Only polls while live, so it costs nothing at rest."""

    BARS = 4

    def __init__(self, getter: Callable[[], float], parent=None) -> None:
        super().__init__(parent)
        self.getter = getter
        self.setFixedSize(4 * self.BARS + 2 * (self.BARS - 1), 14)
        self._levels = [0.0] * self.BARS
        self._timer = QTimer(self)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._tick)
        self._n = 0

    def set_live(self, on: bool) -> None:
        if on:
            self._timer.start()
        else:
            self._timer.stop()
            self._levels = [0.0] * self.BARS
            self.update()

    def _tick(self) -> None:
        import math

        try:
            level = float(self.getter() or 0.0)
        except Exception:
            level = 0.0
        db = 20 * math.log10(max(level, 1e-5))
        v = max(0.0, min(1.0, (db + 60) / 50))
        self._n += 1
        shape = (0.55, 1.0, 0.75, 0.4)
        wob = (0.85, 1.0, 0.9, 1.0) if self._n % 2 else (1.0, 0.85, 1.0, 0.9)
        self._levels = [v * s * w for s, w in zip(shape, wob, strict=True)]
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        live = self._timer.isActive()
        p.setBrush(QColor(PALETTE["success"] if live else PALETTE.get("faint", PALETTE["border"])))
        h = self.height()
        for i, v in enumerate(self._levels):
            bh = max(2.0, round(2 + v * (h - 2)))
            p.drawRoundedRect(QRectF(i * 6, h - bh, 4, bh), 1, 1)
        p.end()


class LivePill(QFrame):
    """The middle of the top bar: what the app is doing now, the microphone while it's
    listening, and the last command it heard. "● Ready | “landing gear” → Landing Gear"."""

    def __init__(self, level: Callable[[], float], parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("livePill")
        self.setFixedHeight(32)
        # As wide as its words, never wider (no gap in the middle); narrower with "…".
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        h = QHBoxLayout(self)
        h.setContentsMargins(12, 0, 14, 0)
        h.setSpacing(metrics.GAP)
        self.dot = Dot(PALETTE["muted"], 7)
        self.state_label = QLabel("Idle")
        self.state_label.setObjectName("liveState")
        self.bars = MicBars(level)
        self.bars.setVisible(False)  # only while listening
        self.divider = QFrame()
        self.divider.setObjectName("liveDivider")
        self.divider.setFixedSize(1, 14)
        self.last_label = ElidedLabel("")
        self.last_label.setObjectName("liveLast")
        self.latency_label = QLabel("")
        self.latency_label.setObjectName("liveLatency")
        for w in (self.dot, self.state_label, self.bars, self.divider):
            h.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)
        last = QHBoxLayout()
        last.setSpacing(5)  # "→ Landing Gear · 410 ms" reads as one line
        last.addWidget(self.last_label, 0, Qt.AlignmentFlag.AlignVCenter)
        last.addWidget(self.latency_label, 0, Qt.AlignmentFlag.AlignVCenter)
        h.addLayout(last)
        self._has_last = False
        self.show_last(False)

    def set_live(self, on: bool) -> None:
        """Listening: the bars follow the microphone."""
        self.bars.set_live(on)
        self.bars.setVisible(on)

    def show_last(self, on: bool) -> None:
        self._has_last = on
        self.divider.setVisible(on)
        self.last_label.setVisible(on)
        self.latency_label.setVisible(on and bool(self.latency_label.text()))

    def set_last(self, heard: str, command: str, latency: str = "") -> None:
        self.last_label.setText(f"“{heard}” → {command}")
        self.latency_label.setText(f"· {latency}" if latency else "")
        self.show_last(True)

    def has_last(self) -> bool:
        return self._has_last

    def sizeHint(self) -> QSize:  # noqa: N802
        s = super().sizeHint()
        fm = QFontMetrics(self.font())
        return QSize(min(s.width(), fm.horizontalAdvance("x") * 90), self.minimumHeight() or 32)


class NavTray(QFrame):
    """The page tabs, in one rounded tray. The current page is a raised box behind its
    word, and picking another page slides the box over to it. The tray paints the box
    itself, so a slide only repaints the tray."""

    PAD = 4  # tray edge to the tabs
    box_radius = 8  # the picked tab's corners (a pill theme rounds them fully)
    SLIDE_MS = 220

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("navTray")
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(self.PAD, self.PAD, self.PAD, self.PAD)
        self.lay.setSpacing(0)
        self.buttons: list[QAbstractButton] = []
        self._box = QRectF()  # where the box was last drawn
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(self.SLIDE_MS)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(lambda _v: self.update())

    def add(self, b: QAbstractButton) -> None:
        self.buttons.append(b)
        self.lay.addWidget(b)
        b.toggled.connect(lambda on: on and self.update())

    def _target(self) -> QRectF:
        for b in self.buttons:
            if b.isChecked():
                return QRectF(b.geometry())
        return QRectF()

    def slide_to(self, b: QAbstractButton) -> None:
        """Slide the box from where it is now to b (call before or after b is checked)."""
        start = self._anim.currentValue() if self.sliding() else self._box
        end = QRectF(b.geometry())
        self._anim.stop()
        if start is None or start.isNull() or not self.isVisible():
            self.update()
            return
        self._anim.setStartValue(QRectF(start))
        self._anim.setEndValue(end)
        self._anim.start()

    def sliding(self) -> bool:
        return self._anim.state() == QVariantAnimation.State.Running

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)  # the tray (stylesheet)
        box = self._anim.currentValue() if self.sliding() else self._target()
        if box is None or box.isNull():
            return
        self._box = QRectF(box)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(PALETTE["field_border"]), 1))
        p.setBrush(QColor(PALETTE["raised"]))
        r = self.box_radius
        p.drawRoundedRect(QRectF(box).adjusted(0.5, 0.5, -0.5, -0.5), r, r)
        p.end()


class PageSwap(QWidget):
    """Changing pages: the old page fades out quickly, then the new one fades in and
    drifts the last few px into place (never both at once, which looked muddy). Drawn
    from two pictures taken once, so the pages themselves aren't repainted on every
    frame. Clicks go straight through to the new page underneath."""

    MS = 200
    DRIFT = 14
    OUT = 0.3  # the old page is gone by this far in
    IN = 0.3  # and only then does the new one start

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.hide()
        self.old = self.new = QPixmap()
        self.way = 1
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setDuration(self.MS)
        self._anim.valueChanged.connect(lambda _v: self.update())
        self._anim.finished.connect(self.stop)

    def run(self, old: QPixmap, new: QPixmap, way: int) -> None:
        """old and new: pictures of this widget's rectangle, before and after."""
        self.old, self.new, self.way = old, new, way
        self.raise_()
        self.show()
        self._anim.stop()
        self._anim.start()

    def stop(self) -> None:
        self._anim.stop()
        self.hide()
        self.old = self.new = QPixmap()  # let the pictures go

    def _ground(self, p: QPainter) -> None:
        """What's under the pages: the window's background (and its backdrop picture)."""
        p.fillRect(self.rect(), QColor(PALETTE["background"]))
        back = self.parentWidget()
        pic = getattr(back, "_scaled", None)
        if pic is not None and getattr(back, "enabled", False):
            p.setOpacity(back.opacity)
            p.drawPixmap(0, 0, pic, self.x(), self.y(), self.width(), self.height())
            p.setOpacity(1.0)

    def paintEvent(self, _event) -> None:  # noqa: N802
        t = self._anim.currentValue()
        t = 1.0 if t is None else float(t)
        p = QPainter(self)
        self._ground(p)
        if t < self.OUT:
            p.setOpacity(1.0 - t / self.OUT)
            p.drawPixmap(0, 0, self.old)
        if t > self.IN:
            u = (t - self.IN) / (1.0 - self.IN)
            e = 1.0 - (1.0 - u) ** 3  # ease out
            p.setOpacity(e)
            p.drawPixmap(QPointF(self.way * self.DRIFT * (1.0 - e), 0), self.new)
        p.end()
