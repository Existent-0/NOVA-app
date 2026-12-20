"""An overlay you can click (spec 3.3, 3.5): notes, the Contract Board.

Two states. Closed: click-through, never takes focus, the game keeps every key. Open
(`editing`): takes the mouse and keys, shows a 1 px accent edge, moves by its bar and
resizes by its edges. Esc or the Overlay Focus key closes it, and focus goes back to the
window that was in front. It never closes by itself: closing hands the keyboard back to the
game, and the rest of a word would land there.

Works with the overlay manager like the other overlays: geometry in `cfg`, Arrange All
(snapping, the name and an overlap warning), Hide All.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QHBoxLayout,
    QLineEdit,
    QTextEdit,
    QWidget,
)

from dudecmd.ui.widgets.common import PALETTE


class _Watch(QObject):
    """While a panel is open: a click in one of its text boxes takes the keyboard."""

    def __init__(self, panel: PanelOverlay) -> None:
        super().__init__(panel)
        self.panel = panel

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt override
        p = self.panel
        if (
            event.type() == QEvent.Type.MouseButtonPress
            and isinstance(obj, QWidget)
            and obj.window() is p
            and not p.has_keys
            and _typing_box(obj)
        ):
            p.take_keys()
        return False


def _typing_box(w) -> bool:
    """A box you type in (or its inside, like a text edit's viewport)."""
    while w is not None:
        if isinstance(w, QLineEdit | QAbstractSpinBox):
            return w.isEnabled() and not getattr(w, "isReadOnly", lambda: False)()
        if isinstance(w, QTextEdit):
            return not w.isReadOnly()
        if w.isWindow():
            return False
        w = w.parentWidget()
    return False


def _real_windows() -> bool:
    """Windows itself, not a test's offscreen screen."""
    return QGuiApplication.platformName() == "windows"


GRIP = 7  # px around the edge that resize it while open
RADIUS = 10


class PanelOverlay(QWidget):
    editing_changed = Signal(bool)

    MIN_W, MIN_H = 300, 120
    DEFAULT = QRect(80, 160, 400, 240)
    LABEL_FONT = "Lato"

    def __init__(self, service, key: str, name: str, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        self.key = key
        # What the overlay manager uses (see overlay.Overlay).
        self.manager = None
        self.overlay_name = name
        self.suppressed = False
        self.overlap = False
        self.arranging = False
        self.editing = False
        self.bar: QWidget | None = None  # set by the subclass: drags the panel
        self._return_to = 0  # the window that was in front when it opened
        self.has_keys = False  # open and holding the keyboard (the game lost focus)
        self._drag: tuple[str, QPoint, QRect] | None = None
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setMinimumSize(self.MIN_W, self.MIN_H)
        self._watch = _Watch(self)
        # While open: a click anywhere that isn't this panel puts it back to view.
        self._clicks = QTimer(self)
        self._clicks.setInterval(60)
        self._clicks.timeout.connect(self._watch_clicks)
        self._armed = False  # the button was up since it opened: the next press counts

    def drag_by(self, *widgets: QWidget) -> None:
        """These widgets' empty space moves the panel, and shows the move cursor."""
        for w in widgets:
            w.installEventFilter(self)
            w.setCursor(Qt.CursorShape.SizeAllCursor)

    # -- the overlay manager's side --
    @property
    def cfg(self) -> dict:
        raise NotImplementedError

    def saved_geometry(self) -> QRect:
        g = self.cfg.get("geometry")
        if isinstance(g, (list, tuple)) and len(g) == 4:
            r = QRect(int(g[0]), int(g[1]), max(self.MIN_W, g[2]), max(self.MIN_H, g[3]))
            return self.fit(r)
        return self.fit(QRect(self.DEFAULT))

    def fit(self, r: QRect) -> QRect:
        from dudecmd.ui.overlay import fit_on_screen

        if fit_on_screen(r, height=r.height()) == r:
            return r
        return QRect(self.DEFAULT.x(), self.DEFAULT.y(), r.width(), r.height())

    def settings_changed(self) -> None:
        self.update()

    def arrange(self, bar: bool = True) -> None:
        """Arrange All: shown and movable, like the others."""
        self.arranging = True
        self.setGeometry(self.saved_geometry())
        self._set_interactive(True)
        self._children_take_clicks(False)
        self._arrange_pin_show(True)
        self.arranging_changed()
        self.show()
        self.raise_()
        self.update()

    def end_arrange(self, quiet: bool = False) -> None:
        if not self.arranging:
            return
        self.arranging = False
        self.overlap = False
        self._keep_geometry()
        self._set_interactive(self.editing)
        self._children_take_clicks(True)
        self._arrange_pin_show(False)
        self.arranging_changed()
        self.show_when_closed()

    def _children_take_clicks(self, on: bool) -> None:
        """Arrange All: the whole box moves and its edges resize, so nothing inside (a
        note's text, a search box) takes the click. Afterwards, each goes back to how
        it was."""
        if not on:
            self._passed = [
                w
                for w in self.findChildren(
                    QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly
                )
                if not w.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                and w is not getattr(self, "_arrange_pin", None)  # the one that takes clicks
            ]
            for w in self._passed:
                w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        else:
            for w in getattr(self, "_passed", []):
                w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
            self._passed = []

    # -- the pin while arranging --
    def _arrange_pin_show(self, on: bool) -> None:
        """Arrange All: a panel with a pin (notes, the Contract Board) gets one you can
        click in its top-right corner, the one thing in it that takes a click. It does
        what the pin on its bar does."""
        pin = getattr(self, "pin", None)
        if pin is None:
            return
        btn = getattr(self, "_arrange_pin", None)
        if btn is None and on:
            from PySide6.QtWidgets import QPushButton

            btn = self._arrange_pin = QPushButton(self)
            btn.setCheckable(True)
            btn.setAutoDefault(False)
            btn.toggled.connect(lambda v: pin.setChecked(v))
            pin.toggled.connect(lambda _v: self._arrange_pin_sync())
        if btn is None:
            return
        if on:
            self._arrange_pin_sync()
            self._place_arrange_pin()
            btn.show()
            btn.raise_()
        else:
            btn.hide()

    def _arrange_pin_sync(self) -> None:
        btn, pin = getattr(self, "_arrange_pin", None), getattr(self, "pin", None)
        if btn is None or pin is None:
            return
        btn.blockSignals(True)
        btn.setChecked(pin.isChecked())
        btn.blockSignals(False)
        btn.setIcon(pin.icon())
        btn.setText("Pinned" if pin.isChecked() else "Pin")
        btn.adjustSize()
        self._place_arrange_pin()
        btn.setToolTip(pin.toolTip())
        btn.setAccessibleName(pin.accessibleName())

    def _place_arrange_pin(self) -> None:
        btn = getattr(self, "_arrange_pin", None)
        if btn is not None:
            btn.move(self.width() - btn.width() - GRIP - 4, GRIP + 4)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._place_arrange_pin()
        self._place_ask()

    # -- a question asked inside the overlay --
    def ask(self, text: str, action: str, on_yes, *, danger: bool = True) -> None:
        """A yes/no question across the bottom of the overlay itself. A separate dialog
        window can open behind the overlay or the game, where it can't be clicked."""
        from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout

        self.end_ask()
        box = QFrame(self)
        box.setObjectName("panelAsk")
        box.setAutoFillBackground(True)
        v = QVBoxLayout(box)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(6)
        words = QLabel(text)
        words.setWordWrap(True)
        v.addWidget(words)
        row = QHBoxLayout()
        row.addStretch(1)
        box.yes = QPushButton(action)
        box.yes.setObjectName("danger" if danger else "primary")
        box.no = QPushButton("Cancel")
        box.no.setDefault(True)  # Enter never deletes by accident

        def yes() -> None:
            self.end_ask()
            on_yes()

        box.yes.clicked.connect(yes)
        box.no.clicked.connect(self.end_ask)
        row.addWidget(box.yes)
        row.addWidget(box.no)
        v.addLayout(row)
        self._asking = box
        self._place_ask()
        box.show()
        box.raise_()
        box.no.setFocus()

    def end_ask(self) -> None:
        box = getattr(self, "_asking", None)
        self._asking = None
        if box is not None:
            box.hide()
            box.deleteLater()

    def _place_ask(self) -> None:
        box = getattr(self, "_asking", None)
        if box is None:
            return
        w = self.width() - 2 * GRIP
        h = box.layout().heightForWidth(w) if box.layout().hasHeightForWidth() else 0
        h = max(h, box.sizeHint().height())
        box.setGeometry(GRIP, self.height() - GRIP - h, w, h)

    def arranging_changed(self) -> None:
        """For subclasses: arrange mode started or ended."""

    def show_when_closed(self) -> None:
        """Shown or hidden once it's closed. By default it hides."""
        self.hide()

    # -- open and closed --
    # True: opening it leaves the game in front (and its sound playing). Clicks and
    # scrolling work; it takes the keyboard only once the player clicks in to type.
    KEYS_ON_TYPE = False

    def start_editing(self, keys: bool | None = None) -> None:
        if self.editing:
            if keys:
                self.take_keys()
            return
        from dudecmd import system

        self._return_to = self._window_to_return_to(system.active_window())
        self.editing = True
        self.has_keys = False
        QApplication.instance().installEventFilter(self._watch)
        self._armed = False
        if _real_windows():
            self._clicks.start()
        self._set_interactive(True)
        self.setGeometry(self.saved_geometry())
        self.show()
        self.raise_()
        if (not self.KEYS_ON_TYPE) if keys is None else keys:
            self.take_keys()
        self.opened()
        self.update()
        self.editing_changed.emit(True)

    def _window_to_return_to(self, front: int) -> int:
        """Opened from another of our open panels (a note's switcher or +): give focus
        back to where that one would have, the game, not to our own panel."""
        for w in self.manager.windows() if self.manager is not None else []:
            if w is self or not getattr(w, "editing", False):
                continue
            if int(w.winId()) == front and getattr(w, "_return_to", 0):
                return w._return_to
        return front

    def take_keys(self) -> None:
        """Hold the keyboard: the window becomes the active one, so the game loses focus.
        If Windows won't let it (it can refuse when nobody clicked us), it stays open for
        clicks and says so, so nobody types a word into the game by mistake."""
        if not self.editing:
            return
        if not self.has_keys:
            self.has_keys = True
            self._set_flags(self._flags(True))
        self.raise_()
        self.activateWindow()
        if _real_windows():
            from dudecmd import system

            if not system.take_foreground(int(self.winId())):
                self._lose_keys()
                self.keys_refused()

    def _lose_keys(self) -> None:
        """Open, but the game has the keyboard: back to clicks only, and no blinking
        cursor that says otherwise."""
        if not self.has_keys:
            return
        self.has_keys = False
        if self.editing:
            self._set_flags(self._flags(True, keys=False))
        f = QApplication.focusWidget()
        if f is not None and f.window() is self:
            f.clearFocus()

    def keys_refused(self) -> None:
        """For subclasses: it couldn't take the keyboard. Ask the player to click in."""

    # -- a click anywhere else: back to view --
    def _watch_clicks(self) -> None:
        """Ten times a second while open. A press that isn't on this panel (or its menu,
        a dialog it opened, or another open overlay) closes it once focus has gone."""
        from dudecmd import system

        if not system.mouse_button_down():
            self._armed = True
            return
        if not self._armed:
            return  # still the press that opened it, or one already handled
        self._armed = False
        if not self._click_is_mine():
            QTimer.singleShot(150, self, self._left_if_gone)

    def _click_is_mine(self) -> bool:
        if QApplication.activePopupWidget() is not None:
            return True
        if QApplication.activeModalWidget() is not None:
            return True
        w = QApplication.widgetAt(QCursor.pos())
        top = w.window() if w is not None else None
        while top is not None:
            if top is self:
                return True
            if (
                self.manager is not None
                and top in self.manager.windows()
                and getattr(top, "editing", False)
            ):
                return True  # another open overlay (Overlay Focus opens several)
            parent = top.parentWidget()
            top = parent.window() if parent is not None else None
        return False

    def _focus_went(self) -> None:
        if not self.editing or self.isActiveWindow():
            return
        if QApplication.activePopupWidget() or QApplication.activeModalWidget():
            return
        if self.has_keys:
            self._lose_keys()
            self.keys_refused()  # UEX Lookup: "Click here to type"

    def _left_if_gone(self) -> None:
        """Focus went to the game, the desktop or another app: back to view, and leave
        focus where the player put it. The emoji picker and our own windows keep it."""
        from dudecmd import system

        if not self.editing or system.own_window_in_front():
            return
        if QApplication.activePopupWidget() or QApplication.activeModalWidget():
            return
        self._return_to = 0
        self.stop_editing()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.editing:
            if not self.isActiveWindow() and self.has_keys and _real_windows():
                # Focus went without a click here (the game takes it back as the panel
                # opens, or Alt+Tab): stay open and clickable, but drop the typing cursor
                # so keys can't seem to go here. Only a click elsewhere closes it
                # (_watch_clicks), or the panel would close the moment it opened.
                QTimer.singleShot(150, self, self._focus_went)

    def stop_editing(self) -> None:
        if not self.editing:
            return
        had_keys, self.has_keys = self.has_keys, False
        self.editing = False
        QApplication.instance().removeEventFilter(self._watch)
        self._clicks.stop()
        self._keep_geometry()
        self.closing()
        self._set_interactive(False)
        self.show_when_closed()
        if not had_keys:
            self._return_to = 0  # the game never lost focus
        if self.manager is None or not self.manager.anything_editing():
            self._give_focus_back()
        self.update()
        self.editing_changed.emit(False)

    def toggle_editing(self) -> None:
        if self.editing:
            self.stop_editing()
        else:
            self.start_editing()

    def opened(self) -> None:
        """For subclasses: just opened (put the focus somewhere useful)."""

    def closing(self) -> None:
        """For subclasses: about to close (save)."""

    def _give_focus_back(self) -> None:
        from dudecmd import system

        if self._return_to:
            system.focus_window(self._return_to)
        self._return_to = 0

    def _active(self) -> None:
        """For subclasses: the player used it."""

    def _flags(self, on: bool, keys: bool = True) -> Qt.WindowType:
        """Closed: clicks go through and it never takes focus. Open: it takes clicks, and
        takes focus too unless it's waiting for the player to click in to type (keys off,
        which keeps the game the active window)."""
        return (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.NoDropShadowWindowHint
            | (Qt.WindowType.Widget if on and keys else Qt.WindowType.WindowDoesNotAcceptFocus)
            | (Qt.WindowType.Widget if on else Qt.WindowType.WindowTransparentForInput)
        )

    def _set_flags(self, flags) -> None:
        """New flags on a window that's up, without hiding and showing it again (which
        setWindowFlags does, and which would flash it)."""
        handle = self.windowHandle()
        if handle is None or not self.isVisible():
            self.setWindowFlags(flags)
            return
        self.overrideWindowFlags(flags)
        handle.setFlags(flags)

    def _set_interactive(self, on: bool) -> None:
        visible = self.isVisible()
        self.setWindowFlags(self._flags(on, keys=self.has_keys or not self.KEYS_ON_TYPE))
        if self.bar is not None:
            self.bar.setVisible(on and not self.arranging)
        if visible:
            self.show()

    def _keep_geometry(self) -> None:
        g = self.geometry()
        self.cfg["geometry"] = [g.x(), g.y(), g.width(), g.height()]

    def geometry_kept(self) -> None:
        """For subclasses: the panel moved or resized and `cfg` has it (save it)."""

    # -- look --
    OPACITY = 0.92  # the background's, until the player changes it

    def opacity(self) -> float:
        return max(0.3, min(1.0, float(self.cfg.get("opacity", self.OPACITY))))

    def set_opacity(self, value: float) -> None:
        self.cfg["opacity"] = round(max(0.3, min(1.0, value)), 2)
        self.update()
        self.geometry_kept()  # saves the config

    def opacity_button(self) -> QWidget:
        """A title-bar button that opens a slider for the background's opacity."""
        from PySide6.QtWidgets import QMenu, QPushButton, QSlider, QWidgetAction

        b = QPushButton("◐")
        b.setObjectName("noteTool")
        b.setFixedSize(28, 26)
        b.setToolTip("Opacity")
        b.setAccessibleName(f"{self.overlay_name} opacity")
        b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        menu = QMenu(b)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setObjectName("noteOpacity")
        slider.setRange(30, 100)
        slider.setFixedSize(140, 26)
        slider.setAccessibleName("Opacity")
        slider.valueChanged.connect(lambda v: self.set_opacity(v / 100))
        holder = QWidget()
        h = QHBoxLayout(holder)
        h.setContentsMargins(10, 6, 10, 6)
        h.addWidget(slider)
        act = QWidgetAction(menu)
        act.setDefaultWidget(holder)
        menu.addAction(act)

        def show() -> None:
            slider.blockSignals(True)
            slider.setValue(round(self.opacity() * 100))
            slider.blockSignals(False)
            menu.popup(b.mapToGlobal(b.rect().bottomLeft()))

        b.clicked.connect(show)
        self.opacity_slider = slider
        return b

    def _background(self) -> QColor:
        c = QColor(PALETTE["background"])
        c.setAlphaF(self.opacity())
        return c

    # -- events --
    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.key() == Qt.Key.Key_Escape:
            if getattr(self, "_asking", None) is not None:
                self.end_ask()  # Esc answers the question first
                return
            if self.arranging and self.manager is not None and self.manager.arranging_all:
                self.manager.end_arrange_all()
            else:
                self.stop_editing()
            return
        super().keyPressEvent(event)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt override
        t = event.type()
        if t == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self._drag = ("", QCursor.pos(), self.geometry())
            return True
        if t == QEvent.Type.MouseMove and self._drag is not None:
            self._move_drag()
            return True
        if t == QEvent.Type.MouseButtonRelease and self._drag is not None:
            self._drag = None
            self._keep_geometry()
            self.geometry_kept()
            return True
        return super().eventFilter(obj, event)

    def _edge(self, pos: QPoint) -> str:
        w, h = self.width(), self.height()
        e = ""
        if pos.y() < GRIP:
            e += "t"
        elif pos.y() > h - GRIP:
            e += "b"
        if pos.x() < GRIP:
            e += "l"
        elif pos.x() > w - GRIP:
            e += "r"
        return e

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.button() != Qt.MouseButton.LeftButton or not (self.editing or self.arranging):
            return
        self._drag = (self._edge(event.position().toPoint()), QCursor.pos(), self.geometry())

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._active()
        if not (self.editing or self.arranging):
            return
        if self._drag is None:
            from dudecmd.ui.overlay import Overlay

            # The edges resize; inside, a plain arrow, which every widget in it inherits.
            edge = self._edge(event.position().toPoint())
            self.setCursor(Overlay.CURSORS[edge] if edge else Qt.CursorShape.ArrowCursor)
            return
        self._move_drag()

    def _move_drag(self) -> None:
        from dudecmd.ui.overlay import resize_rect

        edge, start, g0 = self._drag
        d = QCursor.pos() - start
        r = resize_rect(g0, edge, d.x(), d.y())
        if r.width() < self.MIN_W or r.height() < self.MIN_H:
            return
        if self.manager is not None and self.manager.arranging_all:
            r = self.manager.snap(self, r, edge)
        self.setGeometry(r)
        if self.manager is not None:
            self.manager.moved()

    def mouseReleaseEvent(self, _event) -> None:  # noqa: N802 - Qt override
        if self._drag is not None:
            self._drag = None
            self._keep_geometry()
            self.geometry_kept()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, RADIUS, RADIUS)
        p.fillPath(path, self._background())
        if self.overlap:
            p.setPen(QPen(QColor(PALETTE["warning"]), 2))
        elif self.editing or self.arranging:
            p.setPen(QPen(QColor(PALETTE["accent"]), 1))  # open: a 1 px accent edge
        else:
            p.setPen(Qt.PenStyle.NoPen)
        p.drawPath(path)
        if self.arranging and self.manager is not None and self.manager.arranging_all:
            p.setPen(QColor(PALETTE["warning"] if self.overlap else PALETTE["text"]))
            p.setFont(QFont(self.LABEL_FONT, 8))
            label = self.overlay_name + ("  ·  Covers another overlay" if self.overlap else "")
            p.drawText(
                r.adjusted(14, 0, -14, -6),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
                label,
            )
        p.end()
