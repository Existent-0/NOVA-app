"""Side panels that dock to a slim strip on their edge of the page, and the splitter that
holds them.

Hide a panel with its arrow, or drag the gap beside it: the panel narrows with the mouse
down to the width its contents need, and stops there. Keep pushing past that and it glides
shut to a slim strip that says what it is. Click the strip, or drag the gap away from it,
and the panel glides back out. Used by the Commands and Sequences pages.
"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QRect, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QSizePolicy,
    QSplitter,
    QSplitterHandle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from dudecmd.ui.widgets.common import MOTION, PALETTE

SLIDE_MS = 180  # docking and undocking glide this long
MIN_MIDDLE = 300  # what the panel in the middle keeps when a side panel comes back
PULL_PX = 12  # drag this far away from a strip and its panel glides back out


class VerticalTab(QAbstractButton):
    """The slim strip a hidden panel leaves behind: an arrow and a sideways label,
    both centered in the strip. The whole strip is the button."""

    WIDTH = 30
    ARROW_H = 34

    def __init__(self, text: str, arrow: str = "‹", parent=None) -> None:
        super().__init__(parent)
        self.setText(text)
        self.arrow = arrow
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedWidth(self.WIDTH)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.WIDTH, 200)

    def label_rect(self) -> QRect:
        """Where the sideways label is drawn, in the strip's coordinates."""
        f = QFont(self.font())
        f.setBold(True)
        fm = QFontMetrics(f)
        tw = fm.horizontalAdvance(self.text())
        th = fm.ascent() + fm.descent()
        top = self.ARROW_H + max(6, (self.height() - self.ARROW_H - tw) // 2)
        return QRect((self.width() - th) // 2, top, th, tw)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover = self.underMouse()
        if hover:  # flat like the panels; it lights up under the mouse
            p.fillRect(self.rect(), QColor(PALETTE["raised"]))
        p.setPen(QColor(PALETTE["text"] if hover else PALETTE["accent_light"]))
        f = QFont(self.font())
        f.setBold(True)
        big = QFont(f)
        big.setPointSize(16)
        p.setFont(big)
        p.drawText(
            QRect(0, 4, self.width(), self.ARROW_H - 4), Qt.AlignmentFlag.AlignCenter, self.arrow
        )
        # Turned a quarter clockwise, the text's ascent runs to the right of its baseline,
        # so the baseline sits left of center by half the glyph height.
        p.setFont(f)
        fm = QFontMetrics(f)
        box = self.label_rect()
        p.translate(box.left() + fm.descent(), box.top())
        p.rotate(90)
        p.drawText(0, 0, self.text())
        p.end()


class SideDock(QWidget):
    """A panel with a header and a hide button. Hidden, it docks to a slim strip on its
    edge of the page that says what it is; click the strip to bring it back."""

    toggled = Signal(bool)  # True when shown

    def __init__(self, body: QWidget, title: str, side: str = "right", parent=None) -> None:
        super().__init__(parent)
        self.body = body
        self.side = side
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.panel = QFrame()
        self.panel.setObjectName("editorDock")
        pl = QVBoxLayout(self.panel)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(0)
        # The heading row is 48 px with a hairline under it, the same in every column, so
        # the lines meet across the page (docs/DESIGN.md, "The main window").
        from dudecmd.ui.widgets.chrome import PaneHead

        self.head = PaneHead(title)
        self.head.lay.setContentsMargins(16, 0, 8, 0)
        self.title = self.head.title
        head = self.head.lay
        head.addStretch(1)
        self.hide_btn = QToolButton()
        self.hide_btn.setObjectName("dockButton")
        self.hide_btn.setText("›" if side == "right" else "‹")
        edge = "right" if side == "right" else "left"
        self.hide_btn.setToolTip(f"Hide the {title.lower()} (it stays docked on the {edge})")
        self.hide_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hide_btn.clicked.connect(lambda: self.set_shown(False))
        keep = self.hide_btn.sizePolicy()
        keep.setRetainSizeWhenHidden(True)  # the title doesn't shift when it's hidden
        self.hide_btn.setSizePolicy(keep)
        self.hide_btn.setFixedSize(28, 28)
        head.addWidget(self.hide_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        pl.addWidget(self.head)
        pl.addWidget(body, 1)
        self.tab = VerticalTab(title, "‹" if side == "right" else "›")
        self.tab.setToolTip(f"Show the {title.lower()}")
        self.tab.clicked.connect(lambda: self.set_shown(True))
        if side == "right":
            lay.addWidget(self.panel, 1)
            lay.addWidget(self.tab)
        else:
            lay.addWidget(self.tab)
            lay.addWidget(self.panel, 1)
        self.shown = True
        self.tab.hide()

    def set_shown(self, on: bool) -> None:
        if on == self.shown:
            return
        self._show(on)
        self.toggled.emit(on)

    def _show(self, on: bool) -> None:
        """Swap between the panel and its strip, without telling anyone yet."""
        self.shown = on
        self.panel.setVisible(on)
        self.tab.setVisible(not on)
        if on:
            self.setMinimumWidth(0)
            self.setMaximumWidth(16777215)
        else:
            self.setFixedWidth(self.tab.width())

    def narrowest(self) -> int:
        """The width the panel's contents need."""
        return max(VerticalTab.WIDTH + 1, self.panel.minimumSizeHint().width())


class _Handle(QSplitterHandle):
    """The line between two panels: 1 px to look at, a few px wider to grab. It drags
    like any splitter, stopping at each panel's narrowest; panels only dock by their
    arrow. Dragging away from a strip brings its panel gliding back, and the rest of that
    drag is ignored."""

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        hot = self.underMouse()
        color = QColor(PALETTE["accent"] if hot else PALETTE["border"])
        w = 3 if hot else 1
        if self.orientation() == Qt.Orientation.Horizontal:
            p.fillRect(self.width() // 2 - w // 2, 0, w, self.height(), color)
        else:
            p.fillRect(0, self.height() // 2 - w // 2, self.width(), w, color)
        p.end()

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self._x = (
            event.globalPosition().x() if event.button() == Qt.MouseButton.LeftButton else None
        )
        self._done = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if getattr(self, "_done", False):
            return  # a panel is gliding; this drag has done its job
        if getattr(self, "_x", None) is not None and hasattr(self.splitter(), "dragged"):
            x = event.globalPosition().x()
            if self.splitter().dragged(self, x - self._x, x):
                self._done = True
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._x, self._done = None, False
        super().mouseReleaseEvent(event)


class DockSplitter(QSplitter):
    """A row of panels where the SideDocks can be hidden to a strip by their arrow. At
    least one panel always stays open."""

    def __init__(self, parent=None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setHandleWidth(5)
        self.setChildrenCollapsible(False)  # panels stop at their narrowest; see _Handle
        self.slide_ms = SLIDE_MS
        self._docks: dict[SideDock, int] = {}  # each dock and the width it comes back at
        self._anim: QVariantAnimation | None = None
        self._landing: list[SideDock] = []  # docks gliding shut, shown as panels till then
        self.splitterMoved.connect(self._moved)

    def createHandle(self) -> QSplitterHandle:  # noqa: N802
        return _Handle(self.orientation(), self)

    def add_dock(self, dock: SideDock, width: int) -> None:
        """Add a dock (as the next panel); width is how wide it opens by default."""
        self.addWidget(dock)
        self._docks[dock] = width
        dock.toggled.connect(lambda on, d=dock: self._toggled(d, on))
        self._collapsible()

    def addWidget(self, widget: QWidget) -> None:  # noqa: N802
        super().addWidget(widget)
        self._collapsible()

    def _open(self) -> list[int]:
        return [
            i
            for i in range(self.count())
            if not (isinstance(self.widget(i), SideDock) and not self.widget(i).shown)
        ]

    def _collapsible(self) -> None:
        """The last open panel can't be hidden."""
        open_ = self._open()
        for i in range(self.count()):
            self.setCollapsible(i, False)
            w = self.widget(i)
            if isinstance(w, SideDock):
                w.hide_btn.setVisible(not (w.shown and len(open_) == 1))

    def dragged(self, handle, dx: float, x: float) -> bool:
        """The gap is being dragged (dx from where it was pressed, x on screen). Returns
        True once a docked panel has started gliding back out."""
        if self._anim is not None:
            return True
        i = self.indexOf(handle)
        left, right = self.widget(i - 1), self.widget(i)
        for dock, away in ((left, dx), (right, -dx)):
            if isinstance(dock, SideDock) and not dock.shown and away > PULL_PX:
                dock.set_shown(True)
                return True
        return False

    def _settle_mins(self) -> None:
        for dock in self._docks:
            if dock.shown:
                dock.setMinimumWidth(0)  # back to what its contents need

    def _moved(self, *_args) -> None:
        sizes = self.sizes()
        for dock in self._docks:
            i = self.indexOf(dock)
            if dock.shown and self._anim is None:
                self._docks[dock] = sizes[i]

    def _toggled(self, dock: SideDock, shown: bool) -> None:
        """A dock opened or closed: the biggest open panel gives or takes the room."""
        self._collapsible()
        sizes = self.sizes()
        if sum(sizes) == 0:  # not laid out yet; the splitter sorts it out on show
            return
        i = self.indexOf(dock)
        others = [j for j in self._open() if j != i]
        if not others:
            return
        big = max(others, key=lambda j: sizes[j])
        target = list(sizes)
        strip = VerticalTab.WIDTH
        if shown:
            want = max(dock.narrowest(), self._docks[dock])
            take = min(max(0, want - sizes[i]), max(0, sizes[big] - MIN_MIDDLE))
            target[i] = sizes[i] + take
            target[big] = sizes[big] - take
            self._glide(sizes, target)
        else:
            if dock.width() > strip:  # it was just open: show the panel shrinking away
                sizes[i] = dock.width()
            target[big] = sizes[big] + max(0, sizes[i] - strip)
            target[i] = strip
            self._glide(sizes, target, closing=[dock])

    def _glide(self, start: list[int], end: list[int], closing=()) -> None:
        self._stop()
        if self.slide_ms <= 0 or MOTION["reduced"] or not self.isVisible():
            self.setSizes(end)
            self._settle_mins()
            return
        # A panel can't normally be narrower than its contents need, so an opening dock
        # would jump straight to that width, wait for the slide to catch up, then grow the
        # rest. While sliding, let every dock go as narrow as its strip.
        for dock in self._docks:
            dock.setMinimumWidth(VerticalTab.WIDTH)
        # A closing dock keeps showing its panel as it narrows, and turns into its strip
        # when it lands.
        self._landing = list(closing)
        for dock in self._landing:
            dock.panel.setVisible(True)
            dock.tab.setVisible(False)
            dock.setMaximumWidth(16777215)
        self.setSizes(start)
        anim = QVariantAnimation(self)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setDuration(self.slide_ms)
        anim.setEasingCurve(QEasingCurve.Type.InOutCubic)

        def step(t) -> None:
            t = float(t)
            sizes = [round(a + (b - a) * t) for a, b in zip(start, end, strict=True)]
            sizes[-1] = sum(end) - sum(sizes[:-1])  # no gaps from rounding
            self.setSizes(sizes)

        def done() -> None:
            self._anim = None
            self._land()
            self._settle_mins()
            self.setSizes(end)

        anim.valueChanged.connect(step)
        anim.finished.connect(done)
        self._anim = anim
        anim.start()

    def _land(self) -> None:
        """Closing docks that were gliding become their strips."""
        for dock in self._landing:
            if not dock.shown:
                dock._show(False)
        self._landing = []

    def _stop(self) -> None:
        """Cut a glide short where it is."""
        if self._anim is not None:
            self._anim.stop()
            self._anim = None
            self._land()
            self._settle_mins()


class LineSplitter(QSplitter):
    """Two panels split by a 1 px line (wider to grab), like the DockSplitter's, without
    docking. Either way round."""

    def __init__(self, orientation=Qt.Orientation.Vertical, parent=None) -> None:
        super().__init__(orientation, parent)
        self.setHandleWidth(5)
        self.setChildrenCollapsible(False)

    def createHandle(self) -> QSplitterHandle:  # noqa: N802
        return _Handle(self.orientation(), self)
