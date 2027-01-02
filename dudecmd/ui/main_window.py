"""Main window: one top bar (the logo menu, the Commands / Sequences / Diagnostics pages,
Refresh Binds, Mute, Settings), the current page in a framed box, the status bar and the tray."""

from __future__ import annotations

import copy
import logging
import time
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QColor,
    QFont,
    QKeySequence,
    QPainter,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from dudecmd.service import RELOADED, VoiceService, is_game_focused
from dudecmd.store.commands import CommandSet, load_commands
from dudecmd.ui.commands_tab import CommandsTab
from dudecmd.ui.sequences_tab import SequencesTab
from dudecmd.ui.sets import FILE_FILTER, NewSetDialog, as_set_path, safe_filename, sets_dir
from dudecmd.ui.settings import OWN_LOOK, SettingsDialog
from dudecmd.ui.test_tab import TestTab, fmt_ms
from dudecmd.ui.tray import STATE_COLORS, Tray
from dudecmd.ui.widgets import metrics
from dudecmd.ui.widgets.common import PALETTE, Dot
from dudecmd.ui.widgets.logo_menu import LogoMenuButton
from dudecmd.ui.widgets.rows import set_icon, size_icon

PLACE_CHECK_MS = 250  # how often Location and the callouts look at the newest report
PAGES = ("Commands", "Sequences", "Diagnostics")
LOGO_SIZE = 64  # the black hole, top left: big enough to notice, not so big it shouts


class GlowBar(QFrame):
    """The top bar with NOVA's purple sweep: a long horizontal fade from the deep purple
    at the left edge, behind the logo, into the plain dark of the bar, gone by the
    divider after the name. A brighter oval sits on the logo itself, with a soft halo
    round its tile."""

    SWEEP = 0.55  # with no divider to stop at: how far across the bar it reaches
    STRENGTH = 0.68  # the deep purple's opacity at the left edge

    def __init__(self, accent: str, deep: str | None = None) -> None:
        super().__init__()
        self.accent = QColor(accent)
        self.deep = QColor(deep or accent)  # the sweep: the theme's darker purple
        self.logo: QWidget | None = None
        self.stop_at: QWidget | None = None  # the sweep has faded out by here

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        from PySide6.QtCore import QPointF, QRectF
        from PySide6.QtGui import QLinearGradient, QPainter, QRadialGradient, QTransform

        super().paintEvent(event)  # the style sheet's background and bottom edge

        def color(a: float) -> QColor:
            q = QColor(self.accent)
            q.setAlphaF(max(0.0, min(1.0, a)))
            return q

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        w, h = self.width(), self.height() - 1  # above the bottom edge
        # The sweep: strong at the left, easing out (more stops than two, so the fade has
        # no visible band where it ends).
        reach = float(self.stop_at.x()) if self.stop_at is not None else max(360.0, w * self.SWEEP)
        lin = QLinearGradient(0, 0, reach, 0)
        # It holds its color most of the way, then fades out just before the divider.
        for x, a in (
            (0.0, 1.0),
            (0.22, 0.93),
            (0.45, 0.74),
            (0.65, 0.5),
            (0.82, 0.24),
            (0.94, 0.06),
            (1.0, 0.0),
        ):
            q = QColor(self.deep)
            q.setAlphaF(self.STRENGTH * a)
            lin.setColorAt(x, q)
        p.fillRect(QRectF(0, 0, reach, h), lin)
        if self.logo is not None:
            r = self.logo.logo_rect().translated(self.logo.pos())
            c = QPointF(r.center())
            # The oval on the logo (the mockup's 420 x 120 light).
            g = QRadialGradient(QPointF(0, 0), 210)
            g.setColorAt(0.0, color(0.22))
            g.setColorAt(0.7, color(0.0))
            p.save()
            p.setTransform(QTransform().translate(c.x(), c.y()).scale(1.0, 60 / 210))
            p.setBrush(g)
            p.drawEllipse(QPointF(0, 0), 210, 210)
            p.restore()
            # The halo round the tile.
            out = r.width() / 2 + 24
            halo = QRadialGradient(c, out)
            halo.setColorAt(0.0, color(0.3))
            halo.setColorAt(r.width() / 2 / out, color(0.24))
            halo.setColorAt(1.0, color(0.0))
            p.setBrush(halo)
            p.drawEllipse(c, out, out)
        p.end()


class Backdrop(QWidget):
    """Central widget that can paint a darkened screenshot behind everything."""

    def __init__(self, image: Path | None, opacity: float) -> None:
        super().__init__()
        self.setObjectName("central")
        self.opacity = opacity
        self.pixmap = QPixmap(str(image)) if image else None
        self._scaled: QPixmap | None = None
        self._scaled_for = QSize()
        self.enabled = True

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self.enabled or self.pixmap is None or self.pixmap.isNull():
            return
        if self._scaled is None or self._scaled_for != self.size():
            # Once per size: every page is see-through, so this paints under each repaint.
            self._scaled_for = self.size()
            self._scaled = self.pixmap.scaled(
                self.size(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
        p = QPainter(self)
        p.setOpacity(self.opacity)
        p.drawPixmap(0, 0, self._scaled)


NAV_HEIGHT = 40  # the tab tray and the buttons on the right


class MutedOverlay(QWidget):
    """Big, see-through "MUTED" over the page while voice commands are off, or
    "TEST MODE" (in amber) while keys are kept from the game.

    Mouse clicks pass straight through, so the app stays usable underneath.
    """

    def __init__(
        self, parent: QWidget, font_family: str, text: str = "MUTED", role: str = "error"
    ) -> None:
        super().__init__(parent)
        self.font_family = font_family
        self.text = text
        self.role = role
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        parent.installEventFilter(self)
        self.hide()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self.parent() and event.type() == QEvent.Type.Resize:
            self.setGeometry(self.parent().rect())
        return False

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        red = QColor(PALETTE[self.role])
        red.setAlpha(26)
        p.fillRect(self.rect(), red)
        red.setAlpha(150)
        pen = p.pen()
        pen.setColor(red)
        pen.setWidth(3)
        p.setPen(pen)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(2, 2, -2, -2), 8, 8)
        f = QFont(self.font_family)
        size = self.width() // 5 if len(self.text) <= 5 else self.width() // 9
        f.setPixelSize(max(40, min(size, 220)))
        f.setBold(True)
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 112)
        p.setFont(f)
        red.setAlpha(64)
        p.setPen(red)
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text)


class KeepCentered(QObject):
    """Holds `child` in the middle of its parent (a bar), across resizes, and never left
    of `floor()`, so on a narrow window it slides right rather than cover what's there.
    The child is not in the bar's layout; this places it."""

    def __init__(self, child: QWidget, floor: Callable[[], int] = lambda: 0) -> None:
        super().__init__(child)
        self.child = child
        self.floor = floor
        child.parentWidget().installEventFilter(self)
        child.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt override
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.LayoutRequest):
            self.place()
        return False

    def place(self) -> None:
        bar, c = self.child.parentWidget(), self.child
        # A fixed height wins over the hint (the tab tray hints 26 but is 40 tall).
        size = c.sizeHint().expandedTo(c.minimumSize()).boundedTo(bar.size())
        x = max(self.floor(), (bar.width() - size.width()) // 2)
        c.setGeometry(x, (bar.height() - size.height()) // 2, size.width(), size.height())
        c.raise_()


class CenteredMessage(QLabel):
    """Bottom-bar message: centered on the whole bar when there's room, otherwise as close
    to the middle as fits between its neighbors, with "…" if it's longer than that."""

    def __init__(self) -> None:
        super().__init__("")
        self.after: QWidget | None = None  # something in the middle: start right of it
        # The bar decides the width; the text never pushes the neighbors around.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        text = self.text()
        if not text:
            return
        fm = self.fontMetrics()
        text = fm.elidedText(text, Qt.TextElideMode.ElideRight, self.width())
        width = fm.horizontalAdvance(text)
        bar = self.parentWidget()
        middle = (bar.width() - width) // 2 - self.x() if bar is not None else 0
        if self.after is not None and self.after.isVisible():
            middle = self.after.geometry().right() + 16 - self.x()
            text = fm.elidedText(
                self.text(), Qt.TextElideMode.ElideRight, max(0, self.width() - middle)
            )
            width = fm.horizontalAdvance(text)
        x = max(0, min(middle, self.width() - width))
        p = QPainter(self)
        p.setPen(self.palette().color(self.foregroundRole()))
        p.drawText(x, 0, width, self.height(), Qt.AlignmentFlag.AlignVCenter, text)

    def moveEvent(self, event) -> None:  # noqa: N802 - the middle moved
        super().moveEvent(event)
        self.update()


DONATE_TIP = (
    "Donate: leave a tip on Ko-fi. Tips go to Existent_0, the developer of NOVA. "
    "Roberts Space Industries and Cloud Imperium Games don't collect or endorse them, and "
    "tips don't come with any perks."
)


class MainWindow(QMainWindow):
    def __init__(
        self, service: VoiceService | None = None, bridge=None, theme=None, *, lazy: bool = False
    ) -> None:
        super().__init__()
        self.setWindowTitle("NOVA")
        self.resize(1360, 820)
        self.service = service
        self.bridge = bridge
        self.theme = theme
        self._quitting = False
        if service is None:  # smoke test / build check: empty shell
            self.setCentralWidget(QLabel("NOVA"))
            self.statusBar().showMessage("Idle")
            return

        backdrop = theme.image("backdrop") if theme else None
        central = Backdrop(backdrop, theme.backdrop_opacity if theme else 0.15)
        self.setCentralWidget(central)
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.tabs = QStackedWidget()
        self.commands_tab = CommandsTab(service, bridge, fill=False)  # filled by _index
        self.sequences_tab = SequencesTab(service, bridge)
        self.test_tab = TestTab(service, bridge)
        for w in (self.commands_tab, self.sequences_tab, self.test_tab):
            self.tabs.addWidget(w)
        self.test_tab.phrases_changed.connect(self.commands_tab.reload)
        self.sequences_tab.show_action.connect(self.show_action)
        self.sequences_tab.open_settings.connect(lambda page: self.open_settings(page))
        self.test_tab.phrases_changed.connect(self.sequences_tab.reload)
        from dudecmd.ui.history import History

        self.history = History(service, self)
        self.history.restored.connect(self._undone)

        lay.addWidget(self._topbar())
        from dudecmd.ui.update_banner import UpdateBanner

        self.update_banner = UpdateBanner(self)
        lay.addWidget(self.update_banner)
        from dudecmd.ui.whats_new import WhatsNewBanner

        self.whats_new_banner = WhatsNewBanner(self)
        lay.addWidget(self.whats_new_banner)
        from dudecmd.ui.moved_banner import MovedBanner

        self.moved_banner = MovedBanner(self)
        lay.addWidget(self.moved_banner)
        from dudecmd.ui.actions_banner import ActionsBanner

        self.actions_banner = ActionsBanner(self)
        lay.addWidget(self.actions_banner)
        page = QFrame()
        page.setObjectName("page")
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.addWidget(self.tabs)
        lay.addWidget(page, 1)  # flat: panels run edge to edge, split by 1 px lines
        self.page = page
        if central.pixmap is None:  # the lists sit on the plain background
            from PySide6.QtWidgets import QAbstractItemView

            from dudecmd.ui.widgets.common import solid_ground

            def in_card(w) -> bool:  # an editor's box has its own color: leave those
                while w is not None:
                    if w.objectName() == "editorCard":
                        return True
                    w = w.parentWidget()
                return False

            for view in page.findChildren(QAbstractItemView):
                if view.property("flat") and not in_card(view):
                    solid_ground(view)
        from dudecmd.ui.widgets.chrome import PageSwap

        self.page_swap = PageSwap(central)
        title_font = theme.title_font if theme else "Segoe UI"
        self.muted_overlay = MutedOverlay(page, title_font)
        self.test_overlay = MutedOverlay(page, title_font, "TEST MODE", "warning")
        self.test_tab.test_mode_changed.connect(self._overlays)

        self._statusbar()
        self.tray = Tray(self)
        self.tray.show()
        self._state(service.state)
        from dudecmd.store.config import save_config
        from dudecmd.ui.overlay import Overlay

        self.overlay = Overlay(
            service,
            save=lambda: save_config(service.config),
            title_font=theme.title_font if theme else "",
            body_font=theme.font if theme else "",
        )
        self.message_overlay = Overlay(
            service,
            save=lambda: save_config(service.config),
            title_font=theme.title_font if theme else "",
            body_font=theme.font if theme else "",
            key="message_overlay",
        )
        self.message_overlay.arranged.connect(
            lambda: self._message("Custom Messages position saved.")
        )
        self.scan_overlay = Overlay(
            service,
            save=lambda: save_config(service.config),
            title_font=theme.title_font if theme else "",
            body_font=theme.font if theme else "",
            key="scan_overlay",
        )
        self.scan_overlay.arranged.connect(
            lambda: self._message("Mining Signatures position saved.")
        )
        from dudecmd.telemetry.arrivals import Arrivals
        from dudecmd.ui.overlays.location import LocationTitle

        self.location_title = LocationTitle(
            service,
            save=lambda: save_config(service.config),
            title_font=theme.title_font if theme else "",
            body_font=theme.font if theme else "",
        )
        self.location_title.arranged.connect(lambda: self._message("Location position saved."))
        self.arrivals = Arrivals()
        bridge.scan.connect(self._scan)
        bridge.contract_page.connect(self._contract_page)
        # Every overlay goes through one manager: Hide All, Arrange All, screens, and the
        # screen reader's mask (it paints over them, so it never reads its own results).
        from dudecmd.ui.overlays.manager import OverlayManager

        self.overlays = OverlayManager(service, self)
        self.overlays.register(self.overlay, "Command Overlay")
        self.overlays.register(self.message_overlay, "Custom Messages")
        self.overlays.register(self.scan_overlay, "Mining Signatures")
        self.overlays.register(self.location_title, "Location")
        self.overlays.arranged.connect(lambda: self._message("Overlay positions saved."))
        from dudecmd.ui.overlays.notes import Notes

        self.notes = Notes(service, self.overlays, parent=self)
        self.notes.say.connect(lambda text: self.overlay.show_message(text, name="Notes"))
        from dudecmd.contracts.model import ContractStore
        from dudecmd.gamelog.tailer import POLL_MS
        from dudecmd.ui.overlays.contracts import ContractBoard

        self.contracts = ContractStore()  # the Contract Board's contracts
        self.game_data = None  # place and cargo names, once a game folder is known
        self.board = ContractBoard(service, self.contracts, game=self._game_data)
        self.overlays.register(self.board, "Contract Board", interactive=True)
        QTimer.singleShot(0, self.board.show_pinned)
        from dudecmd.ui.overlays.price_card import PriceCard
        from dudecmd.ui.overlays.price_data import PriceData
        from dudecmd.ui.overlays.prices import PriceCheck

        self.price_data = PriceData(service)
        from dudecmd.ui.overlays.route_data import RouteData

        # The Contract Board's Plan view: places and distances through UEX Lookup's cache.
        self.route_data = RouteData(service, self.price_data)
        self.board.set_route_data(self.route_data)
        self.prices = PriceCheck(service, self.price_data)
        self.overlays.register(self.prices, "UEX Lookup")  # its own key, not Overlay Focus
        self.price_card = PriceCard(service, self.price_data, panel=self.prices)
        # UEX Lookup's small size: no box of its own in Arrange All.
        self.overlays.register(self.price_card, "UEX Lookup", arranged=False)
        self.prices.editing_changed.connect(self._prices_open)
        QTimer.singleShot(0, self.price_card.show_pinned)  # what's stored: no call
        # Pinned overlays show over Star Citizen only: they go when you alt-tab away.
        self.overlays.watch_game()
        self.place_timer = QTimer(self)  # Location: a look at the newest report
        self.place_timer.setInterval(PLACE_CHECK_MS)
        self.place_timer.timeout.connect(self._check_place)
        self.place_timer.start()
        from dudecmd.feedback.speaker import Speaker
        from dudecmd.telemetry.callouts import Callouts

        self.callouts = Callouts()
        self.flight_log = None  # telemetry.flightlog, while it's on
        self.speaker = Speaker(service.feedback) if service.feedback is not None else None
        self.callout_timer = QTimer(self)  # what the voice speaks up about on its own
        self.callout_timer.setInterval(PLACE_CHECK_MS)
        self.callout_timer.timeout.connect(self._check_callouts)
        self.callout_timer.start()
        self.log_timer = QTimer(self)
        self.log_timer.setInterval(PLACE_CHECK_MS)
        self.log_timer.timeout.connect(self._check_flight_log)
        self.log_timer.start()
        from dudecmd.ui.starstrings_watch import StarStringsWatch

        self.starstrings = StarStringsWatch(service, self)  # does nothing until turned on
        self.starstrings.message.connect(self._message)
        self.log_watch = None
        self.log_timer = QTimer(self)
        self.log_timer.setInterval(POLL_MS)
        self.log_timer.timeout.connect(self._poll_log)
        bridge.seq_message.connect(self._seq_message)
        bridge.state.connect(self.overlay.set_state)
        bridge.partial.connect(self.overlay.show_partial)
        bridge.entry.connect(self.overlay.show_entry)
        bridge.caption.connect(self.overlay.show_caption)
        bridge.headtrack.connect(self._headtrack)
        bridge.prompt.connect(self._prompt)
        bridge.app.connect(self.app_command)
        bridge.dictate.connect(self._dictate)
        bridge.price.connect(self.price_lookup)
        self.overlay.arranged.connect(lambda: self._message("Overlay position saved."))

        bridge.state.connect(self._state)
        bridge.entry.connect(self._entry)
        bridge.index.connect(self._index)
        bridge.message.connect(self._message)
        bridge.muted.connect(self._muted_changed)

        app = QApplication.instance()
        if app is not None:
            service.ui_focused = app.applicationState() == Qt.ApplicationState.ApplicationActive
            app.applicationStateChanged.connect(
                lambda st: setattr(
                    service, "ui_focused", st == Qt.ApplicationState.ApplicationActive
                )
            )
        # Only the "Game focused" label (and the Diagnostics page's Open Mic line); nothing else
        # is polled.
        self.focus_timer = QTimer(self)
        self.focus_timer.timeout.connect(self._poll)
        self.focus_timer.start(1000)
        self.save_timer = QTimer(self)
        self.save_timer.timeout.connect(service.flush)
        self.save_timer.start(15000)
        self._poll()
        if not lazy:  # lazy: the app calls populate() once the window is on screen
            self.populate()
        if service.index_error:
            self._message(f"Couldn't read binds: {service.index_error}")
        for w in service.index.warnings:
            self._message(w)
        if service.muted:
            self._muted_changed(True)
        # Ctrl+1-3: the pages; Ctrl+4: Settings.
        for i, title in enumerate(PAGES):
            self._shortcut(title, lambda _=False, t=title: self.show_page(t), f"Ctrl+{i + 1}")
        self._shortcut("Settings", lambda: self.open_settings(), f"Ctrl+{len(PAGES) + 1}")
        from dudecmd.ui.access import name_controls

        name_controls(self)

    # -- chrome --
    def _shortcut(self, text: str, slot, keys: str | None = None) -> QAction:
        a = QAction(text, self)
        a.triggered.connect(slot)
        if keys:
            a.setShortcut(QKeySequence(keys))
        self.addAction(a)  # shortcuts work even with the menu closed
        return a

    def _go(self, i: int) -> None:
        """A tab was picked: the tray's box slides to it and the new page fades in. Only
        here, by hand; pages changed by the app itself just switch."""
        old_i = self.tabs.currentIndex()
        if i == old_i:
            return
        if self._still() or not self.isVisible():
            self.tabs.setCurrentIndex(i)
            return
        self.nav_tray.slide_to(self.nav.button(i))
        central, swap = self.centralWidget(), self.page_swap
        swap.stop()
        rect = self.page.geometry()
        old = central.grab(rect)
        self.tabs.setCurrentIndex(i)
        new = central.grab(rect)
        swap.setGeometry(rect)
        swap.run(old, new, 1 if i > old_i else -1)

    def _still(self) -> bool:
        from dudecmd.ui.access import reduce_motion

        return reduce_motion(self.service.config)

    def _wordmark(self) -> QWidget | None:
        """NOVA, spaced out, beside the logo, with the theme's tagline under it in small
        caps. Only in themes that ask for it (theme.json "wordmark"): "name" for the name
        alone, or the tagline to show. Clicking it opens the same menu as the logo."""
        spec = getattr(self.theme, "wordmark", "") if self.theme else ""
        if not spec:
            return None
        box = QWidget()
        box.setObjectName("wordmark")
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(3)
        name = QLabel("NOVA")
        name.setObjectName("wordmarkName")
        # The font is set here, not in the style sheet, which would drop the spacing.
        f = QFont(
            getattr(self.theme, "wordmark_font", "") or self.theme.title_font,
            16,
            QFont.Weight.DemiBold,
        )
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 6)  # spaced out, like the splash
        name.setFont(f)
        v.addWidget(name)
        if spec != "name":
            tag = QLabel(spec.upper())
            tag.setObjectName("wordmarkTag")
            f = QFont(self.theme.font, 7)
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.4)
            tag.setFont(f)
            v.addWidget(tag)
        box.setCursor(Qt.CursorShape.PointingHandCursor)
        box.mousePressEvent = lambda e: self.file_btn.showMenu()  # noqa: ARG005
        return box

    def _topbar(self) -> QWidget:
        glow = self.theme is not None and getattr(self.theme, "pill", False)
        bar = (
            GlowBar(self.theme.color("accent"), self.theme.color("accent_deep"))
            if glow
            else QFrame()
        )
        bar.setObjectName("topbar")
        bar.setFixedHeight(metrics.TOPBAR)
        h = QHBoxLayout(bar)
        # No margin above or below: the tabs fill the bar, so the current one's underline
        # sits on the bar's bottom edge.
        h.setContentsMargins(12, 0, 12, 0)
        h.setSpacing(0)

        menu = QMenu(self)
        # A text box that has the keyboard keeps Ctrl+Z for its own typing.
        self.undo_action = self._shortcut("Undo", self.history.undo, "Ctrl+Z")
        self.redo_action = self._shortcut("Redo", self.history.redo, "Ctrl+Y")
        self.redo_action.setShortcuts([QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])
        self.history.changed.connect(self._show_undo)
        self._show_undo()
        menu.addAction(self._shortcut("New Command Set…", self.new_set, "Ctrl+N"))
        menu.addAction(self._shortcut("Open Command Set…", self.open_set, "Ctrl+O"))
        menu.addSeparator()
        menu.addAction(self._shortcut("Save", self.save, "Ctrl+S"))
        menu.addAction(self._shortcut("Save As…", self.save_as, "Ctrl+Shift+S"))
        menu.addAction(self._shortcut("Export a Copy…", self.export_set))
        menu.addSeparator()
        menu.addAction(self.undo_action)
        menu.addAction(self.redo_action)
        menu.addSeparator()
        # The tools sit one level down, so the menu stays short.
        self.tools_menu = menu.addMenu("Tools")
        tools = self.tools_menu
        tools.addAction(self._shortcut("Quick Search…", self.quick_search, "Ctrl+K"))
        tools.addAction(self._shortcut("Keybind Builder (Beta)…", self.keybind_builder))
        from dudecmd import system

        if system.IS_WINDOWS:
            tools.addAction(self._shortcut("Stick Setup Guide (Beta)…", self.stick_guide))
        tools.addAction(self._shortcut("Macro Pad…", lambda: self.open_settings("Macro Pad")))
        menu.addSeparator()
        menu.addAction(self._shortcut("User Guide", self.user_guide, "F1"))
        self.tours_menu = menu.addMenu("Feature Tours")
        self.tours_menu.aboutToShow.connect(self._fill_tours)
        menu.addAction(self._shortcut("What's New", self.whats_new))
        menu.addAction(self._shortcut("Check for Updates…", self.check_updates))
        menu.addAction(self._shortcut("Privacy Policy", self.privacy_policy))
        # "&&" shows a real "&": a single one would underline the next letter instead.
        menu.addAction(self._shortcut("Bugs && Feedback", self.feedback))
        menu.addAction(self._shortcut("Donate", self.donate))
        menu.addAction(self._shortcut("About", self.about))
        menu.addSeparator()
        menu.addAction(self._shortcut("Exit", self.quit_app, "Ctrl+Q"))
        # The logo is the menu button: it lights up on hover, and the small arrow beside it
        # says there's a menu behind it.
        self.file_btn = LogoMenuButton(LOGO_SIZE, self._still)
        self.file_btn.setObjectName("brandMenu")
        self.file_btn.setFixedHeight(LOGO_SIZE + 4)  # the bar stays as tall as before
        self.file_btn.setMenu(menu)
        self.file_btn.setAccessibleName("Menu")
        if isinstance(bar, GlowBar):
            bar.logo = self.file_btn
        h.addWidget(self.file_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        mark = self._wordmark()
        if mark is not None:
            h.addSpacing(4)
            h.addWidget(mark, 0, Qt.AlignmentFlag.AlignVCenter)
            h.addSpacing(10)
        h.addSpacing(6)
        divider = self._divider()
        if isinstance(bar, GlowBar):
            bar.stop_at = divider  # the purple is gone by the time it meets this line
        h.addWidget(divider, 0, Qt.AlignmentFlag.AlignVCenter)
        h.addSpacing(8)

        from dudecmd.ui.widgets.chrome import NavTray

        self.nav = QButtonGroup(self)
        self.nav.setExclusive(True)
        self.nav_buttons: dict[str, QPushButton] = {}
        self.nav_tray = NavTray()
        self.nav_tray.setFixedHeight(NAV_HEIGHT)
        if self.theme is not None and getattr(self.theme, "pill", False):
            self.nav_tray.box_radius = (NAV_HEIGHT - 2 * NavTray.PAD) / 2
        for i, title in enumerate(PAGES):
            b = QPushButton(title)
            b.setObjectName("navTab")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFixedHeight(NAV_HEIGHT - 2 * NavTray.PAD)
            self.nav.addButton(b, i)
            self.nav_buttons[title] = b
            self.nav_tray.add(b)
        self._pill_layout = isinstance(bar, GlowBar)
        if self._pill_layout:
            # NOVA Pill: the tabs sit in the true middle of the bar (the status moved to
            # the bottom bar), sliding right only if the window gets too narrow for that.
            self.nav_tray.setParent(bar)
            self._nav_center = KeepCentered(self.nav_tray, lambda: divider.geometry().right() + 16)
        else:
            h.addWidget(self.nav_tray, 0, Qt.AlignmentFlag.AlignVCenter)
        self.nav.idClicked.connect(self._go)
        self.tabs.currentChanged.connect(lambda i: self.nav.button(i).setChecked(True))
        self.nav.button(0).setChecked(True)
        # The live status, in the middle of the room between the tabs and the buttons.
        from dudecmd.ui.widgets.chrome import LivePill

        self.live = LivePill(lambda: self.service.mic.buffer.level if self.service.mic else 0)
        self.dot, self.state_label = self.live.dot, self.live.state_label
        self.last_label, self.latency_label = self.live.last_label, self.live.latency_label
        if self._pill_layout:
            h.addStretch(1)  # the status goes in the bottom bar (_statusbar)
        else:
            h.addSpacing(16)
            h.addStretch(1)
            h.addWidget(self.live, 0, Qt.AlignmentFlag.AlignVCenter)  # as wide as what it says
            h.addStretch(1)
            h.addSpacing(16)

        self.reload_btn = QPushButton("Refresh Binds")
        self.reload_btn.setObjectName("navAction")
        set_icon(self.reload_btn, "refresh")
        self.reload_btn.setToolTip("Read your keybinds from Star Citizen again (F5)")
        self.reload_btn.clicked.connect(self.service.reload_binds)
        self._shortcut("Refresh Binds", self.service.reload_binds, "F5")
        self.mute_btn = QPushButton("Mute")
        self.mute_btn.setObjectName("navMute")
        set_icon(self.mute_btn, "mic")
        self.mute_btn.setCheckable(True)
        self.mute_btn.setToolTip("Ignore push-to-talk until you unmute")
        self.mute_btn.toggled.connect(self.set_muted)
        self.settings_btn = QPushButton("Settings")
        self.settings_btn.setObjectName("navAction")
        set_icon(self.settings_btn, "settings")
        self.settings_btn.clicked.connect(lambda: self.open_settings())
        self._shortcut("Settings", lambda: self.open_settings(), "Ctrl+,")
        if self._pill_layout:
            # NOVA Pill: no Refresh Binds button. The app notices new keybinds itself, and
            # F5 and the menu still do it.
            self.reload_btn.setVisible(False)
            self.tools_menu.addAction(self._shortcut("Refresh Binds", self.service.reload_binds))
        for i, b in enumerate((self.reload_btn, self.mute_btn, self.settings_btn)):
            if b is self.reload_btn and self._pill_layout:
                continue
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            if i:
                h.addSpacing(2)
            h.addWidget(b)
            # One height and one middle line for all three. (Symbol glyphs such as ⟳ and
            # ⚙ came from fallback fonts and made their buttons taller than Mute.)
            b.setFixedHeight(NAV_HEIGHT)
            h.setAlignment(b, Qt.AlignmentFlag.AlignVCenter)
        self.mute_btn.setMinimumWidth(self.mute_btn.fontMetrics().horizontalAdvance("Muted") + 40)
        return bar

    @staticmethod
    def _divider() -> QFrame:
        d = QFrame()
        d.setObjectName("navDivider")
        d.setFixedWidth(1)
        d.setFixedHeight(22)
        return d

    def _statusbar(self) -> None:
        """Facts that change rarely on the left, messages in the middle, the referral code
        and Donate in the corner. Every item is the same height, so they share one middle
        line (the coins included)."""
        sb = self.statusBar()
        sb.setFixedHeight(metrics.STATUS)
        sb.setSizeGripEnabled(False)
        sb.setContentsMargins(metrics.PAD - 8, 0, 12, 0)
        focus = QWidget()
        fl = QHBoxLayout(focus)
        fl.setContentsMargins(8, 0, 0, 0)
        fl.setSpacing(7)
        self.focus_dot = Dot(PALETTE["muted"], 7)
        self.focus_label = QLabel("")
        self.focus_label.setObjectName("plain")
        fl.addWidget(self.focus_dot, 0, Qt.AlignmentFlag.AlignVCenter)
        fl.addWidget(self.focus_label, 0, Qt.AlignmentFlag.AlignVCenter)
        self.focus_box = focus
        self.channel_label = QLabel("")
        self.set_label = QLabel("")
        sb.addWidget(focus)
        if getattr(self, "_pill_layout", False):
            # NOVA Pill: the bottom bar is the game's focus, the live status in the middle,
            # messages beside it, and the referral and Donate in the corner.
            self.live.setParent(sb)
            self.live.setObjectName("livePillFoot")
            self.live.setFixedHeight(24)
            self.live.show()
            self._live_center = KeepCentered(self.live, lambda: focus.geometry().right() + 16)
        else:
            sb.addWidget(self.channel_label)
            sb.addWidget(self.set_label)
        # Messages get their own place in the bar, so they never draw over the status
        # labels (QStatusBar's own messages do), and sit in the middle of the window.
        self.message_label = CenteredMessage()
        self.message_label.setObjectName("statusMessage")
        sb.addWidget(self.message_label, 1)
        if getattr(self, "_pill_layout", False):
            self.message_label.after = self.live
        # Undo for the message beside it (a keybind just added), only while it shows.
        self.message_undo = QPushButton("Undo")  # or another one-click answer to it
        self.message_undo.setObjectName("statusLink")
        self.message_undo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.message_undo.clicked.connect(self._undo_message)
        self.message_undo.setVisible(False)
        self._undo_fn = None
        sb.addWidget(self.message_undo)
        self._message_timer = QTimer(self)
        self._message_timer.setSingleShot(True)
        self._message_timer.timeout.connect(self._clear_message)
        # Bottom-right: the creator's referral code (click to copy) and Donate.
        from dudecmd import REFERRAL_CODE
        from dudecmd.ui.widgets.common import coins_icon

        self.referral = QPushButton(f"Referral: {REFERRAL_CODE}")
        self.referral.setObjectName("statusLink")
        self.referral.setToolTip(
            "New to Star Citizen? Use this referral code when you sign up. Click to copy it."
        )
        self.referral.setCursor(Qt.CursorShape.PointingHandCursor)
        self.referral.clicked.connect(self.copy_referral)
        self.donate_btn = QPushButton()
        self.donate_btn.setObjectName("statusIcon")
        self.donate_btn.setIcon(coins_icon(18))
        size_icon(self.donate_btn, QSize(18, 18))
        self.donate_btn.setToolTip(DONATE_TIP)
        self.donate_btn.setAccessibleName("Donate")
        self.donate_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.donate_btn.clicked.connect(self.donate)
        self.referral.setFixedHeight(24)
        self.donate_btn.setFixedSize(28, 24)
        sb.addPermanentWidget(self.referral)
        sb.addPermanentWidget(self.donate_btn)

    # -- events from the service --
    def _state(self, s: str) -> None:
        if self.service.muted:
            s = "Muted"
        from dudecmd.store.config import TALK_MODES, talk_mode, talk_triggers
        from dudecmd.triggers.joystick import trigger_label

        keys = [trigger_label(t) for t in talk_triggers(self.service.config)]
        mode = talk_mode(self.service.config)
        how = ""  # how to talk, until the first command shows how it's done
        if mode == "ptt" and keys:
            how = f"Hold {keys[0]} to talk"
        elif mode != "ptt":
            how = TALK_MODES[mode]
        if s == "Idle":
            if mode == "ptt" and not keys:
                text = "Ready: set a push-to-talk key in Settings"
            elif self.live.has_last() or not how:
                text = "Ready"
            elif mode == "ptt":
                text = f"Ready · hold {keys[0]} to talk"
            else:
                text = f"Ready · {how}"
        else:
            text = {"Listening": "Listening…", "Processing": "Working it out…"}.get(s, s)
        self.state_label.setText(text)
        self.live.setToolTip(how + (" · Push-to-talk: " + ", ".join(keys) if len(keys) > 1 else ""))
        self.live.set_live(s == "Listening")
        color = {
            "Idle": PALETTE["success"],
            "Listening": PALETTE["success"],
            "Processing": PALETTE["warning"],
        }.get(s, STATE_COLORS.get(s, PALETTE["muted"]))
        self.dot.set_color(color)
        self.tray.set_state(s)

    def _entry(self, e) -> None:
        heard = e.transcript or "(nothing)"
        took = fmt_ms(e.latency_ms) if e.latency_ms is not None else ""
        self.live.set_last(heard, e.command, took)
        self._state(self.service.state)  # "Ready" alone, now the last command is shown

    def populate(self) -> None:
        """Fill the lists (the slow part of building the window)."""
        self._index(self.service.index)

    def _index(self, index) -> None:
        name = index.channel or "no game folder"
        self.channel_label.setText(f"Channel: {name}")
        self._set_name()
        self.commands_tab.reload()
        self.sequences_tab.reload()
        if index.actions:
            QTimer.singleShot(1500, self._offer_binds)  # after the window settles
            self.moved_banner.look()
            self.actions_banner.look()
        self._watch_log()

    def _clear_message(self) -> None:
        self.message_label.setText("")
        self.message_undo.setVisible(False)
        self._undo_fn = None

    def show_undoable(self, text: str, undo=None, button: str = "Undo") -> None:
        """A message with a button beside it (Undo, usually), shown for longer than a
        plain one, so there's time to read and decide. undo() returns what to say next,
        or None."""
        self._message(text)
        self._undo_fn = undo
        self.message_undo.setText(button)
        self.message_undo.setVisible(undo is not None)
        if undo is not None:
            self._message_timer.start(20000)

    def _undo_message(self) -> None:
        fn, self._undo_fn = self._undo_fn, None
        self.message_undo.setVisible(False)
        if fn is None:
            return
        said = fn()
        if said:
            self._message(said)
        else:
            self._clear_message()

    def _offer_binds(self) -> None:
        """Once a session: actions with commands that can't run for want of a keybind."""
        if (
            getattr(self, "_offered_binds", False)
            or self.message_label.text()
            or not self.moved_banner.isHidden()  # fixing those comes first
        ):
            return  # never over another message: the next import can offer it
        voiced = {c.action_id for c in self.service.commands.commands if c.phrases}
        n = sum(1 for a in self.commands_tab.unbound_actions() if a.id in voiced)
        if not n:
            return
        self._offered_binds = True
        noun = "action has" if n == 1 else "actions have"
        self.show_undoable(
            f"{n} {noun} commands but no keybind, so they can't run yet.",
            self._bind_them,
            "Bind Them",
        )

    def keybind_builder(self) -> None:
        from dudecmd.ui.keybind_builder import build_keybinds

        told = build_keybinds(self, self.service)
        if told is None:
            return
        self.show_undoable(told.text, told.undo, told.button)
        self.commands_tab.editor.show_action(self.commands_tab.editor.action_id)

    def stick_guide(self) -> None:
        from dudecmd.ui.stick_guide import show_stick_guide

        if show_stick_guide(self, service=self.service):  # finished: on to binding
            self.keybind_builder()

    def _bind_them(self) -> None:
        self.show_page("Commands")
        self.commands_tab.bind_unbound()

    # -- the game log, for the Contract Board (spec Epic D) --
    def _watch_log(self) -> None:
        """Follow Game.log in the active game folder. Read-only; nothing is sent."""
        from dudecmd.contracts.live import LogWatch, game_data_for

        self.log_timer.stop()
        self.log_watch = None
        channel = self.service.config.get("active_channel")
        board, prices, scans, callouts = self._log_readers()
        self.service.in_armistice = False
        if not channel or not (board or prices or scans or callouts):
            return
        self.game_data = game_data_for(channel)
        self.log_watch = LogWatch(
            channel,
            self.contracts,
            self.game_data,
            on_change=self._contracts_changed,
            contracts=board,
            on_place=self._place_changed,
            on_armistice=self._armistice_changed,
            on_read=self.board.mark_read,
        )
        self.log_timer.start()

    def _log_readers(self) -> tuple[bool, bool, bool, bool]:
        """Who wants the game log: the Contract Board, UEX Lookup (your star system),
        Mining Signatures (armistice zones, where its search slows down), and the callouts
        about your helmet and the ground (when you're given a hangar)."""
        c = self.service.config
        s = c.get("screen") or {}
        callouts = c["feedback"].get("callouts") or {}
        return (
            bool((c.get("contracts") or {}).get("enabled", True)),
            bool((c.get("prices") or {}).get("enabled")),
            bool(s.get("enabled") and s.get("scan")),
            any(callouts.get(k, True) for k in ("helmet", "falling", "height")),
        )

    def _armistice_changed(self, inside: bool) -> None:
        if self.service.game_now() is None:  # Game Link knows better while it's on
            self.service.in_armistice = inside

    def _place_changed(self, system: str) -> None:
        if self.service.game_now() is None:
            self.price_data.here = system

    def _game_said(self) -> None:
        """Once a second: what Game Link says goes where the game log's guess went. Only
        shown, never pressed."""
        now = self.service.game_now()
        if now is not None:
            if now.armistice is not None:
                self.service.in_armistice = now.armistice
            if now.system:
                self.price_data.here = now.system

    def _check_place(self) -> None:
        """Location: show a place's name as the player gets there."""
        if not self.location_title.enabled:
            return
        try:
            frame = self.service.game_frame()
            seen = not (self.overlays.away or self.overlays.hidden) and not (
                frame is not None and frame.game.menu_open
            )
            place = self.arrivals.update(frame, time.monotonic(), ready=seen)
        except Exception:  # a report that reads oddly never takes the app down
            logging.getLogger(__name__).exception("Location")
            self.place_timer.stop()
            return
        if self.overlays.away and self.location_title.status != "idle":
            self.location_title.clear()  # alt-tabbed: don't leave it over another window
        if place is not None:
            self.location_title.show_place(place)

    def _check_flight_log(self) -> None:
        if not self.service.config.get("flight_log", {}).get("enabled", True):
            if self.flight_log is not None:
                self.flight_log.close()
                self.flight_log = None
            return
        if self.flight_log is None:
            from dudecmd.telemetry.flightlog import FlightLog

            self.flight_log = FlightLog()
        try:
            self.flight_log.update(self.service.game_frame(), time.monotonic(), time.time())
        except Exception:  # a report that reads oddly never takes the app down
            logging.getLogger(__name__).exception("Flight log")
            self.log_timer.stop()

    def _status_report(self) -> None:
        """What's wrong right now: on the overlay with numbers, and out loud."""
        from dudecmd.telemetry import status

        ship, now = self.callouts.ship, time.monotonic()
        found = status.report(
            self.service.game_frame(),
            ship.most_pods if ship else None,
            steady=self.callouts.steady(now),
        )
        self.overlay.show_message(status.text(found), name="Status report")
        spoken = status.clips(found)
        player = self.service.feedback
        if spoken and self.speaker is not None:
            self.speaker.add_report(spoken, now)
        elif player is not None and player.has("statusgood"):
            player.acknowledge()  # the command left the answer to the report (pipeline._app)

    def _check_callouts(self) -> None:
        """Callouts: the voice says what the game reports, over any window."""
        player = self.service.feedback
        if player is None:
            return
        if self.speaker is None or self.speaker.player is not player:
            from dudecmd.feedback.speaker import Speaker

            self.speaker = Speaker(player)
        from dudecmd.pipeline import LISTENING

        try:
            now = time.monotonic()
            link = self.service.game_link
            fb = self.service.config["feedback"]
            log = self.log_watch
            helmet = log.helmet.worn() if log is not None else None
            found = self.callouts.update(
                self.service.game_frame(),
                now,
                respawns=link.respawns if link is not None else 0,
                helmet=helmet,
                times=fb.get("callout_times"),
                contract=link.contract if link is not None else None,
                hangar=log is not None and log.hangar_given(),
            )
            player.docked = self.callouts.docked
            self.speaker.add(
                found, fb.get("callouts") or {}, now, notices=fb.get("callout_notices")
            )
            self.speaker.tick(now, listening=self.service.state == LISTENING, helmet=helmet)
        except Exception:  # a report that reads oddly never takes the app down
            logging.getLogger(__name__).exception("Callouts")
            player.docked = False
            self.callout_timer.stop()

    def _game_data(self):
        from dudecmd.contracts.gamedata import GameData

        return self.game_data or GameData.empty()

    def _contract_page(self, page) -> None:
        """A mobiGlas contract page the screen reader read: exact cargo and SCU."""
        if self.log_watch is not None:
            title, objectives = page
            try:
                self.log_watch.screen_read(title, objectives)
            except Exception:  # never let one odd read take the app down
                logging.getLogger(__name__).exception("Contract page read")

    def _contracts_changed(self) -> None:
        self.board.refresh()

    def _poll_log(self) -> None:
        if self.log_watch is not None:
            try:
                self.log_watch.poll()
            except Exception:  # never let the log reader take the app down
                logging.getLogger(__name__).exception("Game.log reader")

    def _message(self, text: str) -> None:
        if text.startswith(RELOADED) and self._undo_fn is not None:
            return  # NOVA's own change, just read back: its message and Undo stay
        self.message_label.setText(text)
        self.message_label.setToolTip(text)
        self.message_undo.setVisible(False)
        self._undo_fn = None
        self._message_timer.start(8000)
        from dudecmd.ui.access import announce

        announce(self.message_label, text)

    def _poll(self) -> None:
        self.test_tab.show_open_mic()
        self._game_said()
        focused = is_game_focused()
        if focused != getattr(self, "_focused", object()):
            # Only on a change: restyling and relaying out the status bar every second
            # repainted it every second.
            self._focused = focused
            color = PALETTE["success"] if focused else PALETTE["muted"]
            text = {True: "Game focused", False: "Game not focused", None: ""}[focused]
            self.focus_label.setText(text)
            self.focus_label.setStyleSheet(f"color: {color};")
            self.focus_dot.set_color(color)
            self.focus_box.setVisible(focused is not None)
        self._set_name()
        if self.service.config.get("pending_binds"):  # keybinds waiting for the game to close
            self._pending_ticks = getattr(self, "_pending_ticks", 0) + 1
            if self._pending_ticks % 3 == 0:
                from dudecmd.ui.suggest_dialog import apply_waiting

                msg = apply_waiting(self.service)
                if msg:
                    self._message(msg)

    def _set_name(self) -> None:
        name = f"Command set: {self.service.commands.name}"
        if self.set_label.text() != name:
            self.set_label.setText(name)

    # -- actions --
    def show_page(self, title: str) -> None:
        self.tabs.setCurrentIndex(PAGES.index(title))

    def set_muted(self, on: bool) -> None:
        """Mute button / tray. The service tells every view (and the mute hotkey too)."""
        self.service.set_muted(on)

    def _muted_changed(self, on: bool) -> None:
        for w in (self.mute_btn, self.tray.mute):
            if w.isChecked() != on:
                w.blockSignals(True)
                w.setChecked(on)
                w.blockSignals(False)
        self.mute_btn.setText("Muted" if on else "Mute")
        self._overlays()
        self._state("Muted" if on else "Idle")

    def _overlays(self, *_args) -> None:
        """MUTED wins over TEST MODE: only one big word over the page at a time."""
        muted = self.mute_btn.isChecked()
        testing = self.test_tab.test_mode.isChecked()
        self.muted_overlay.setVisible(muted)
        self.test_overlay.setVisible(testing and not muted)
        for o in (self.test_overlay, self.muted_overlay):
            if o.isVisible():
                o.raise_()

    def _show_undo(self) -> None:
        self.undo_action.setEnabled(self.history.can_undo())
        self.redo_action.setEnabled(self.history.can_redo())

    def _undone(self, before, after) -> None:
        """Undo or Redo: refresh both pages and go to the one whose content changed."""
        seqs = before.sequences != after.sequences
        cmds = before.commands != after.commands or before.mode != after.mode
        self.commands_tab.reload()
        if seqs:
            self.sequences_tab.after_undo(before, after)
        else:
            self.sequences_tab.reload()
        if cmds and not seqs:
            old = {c.id: c for c in before.commands}
            new = {c.id: c for c in after.commands}
            edited = [c for i, c in {**old, **new}.items() if old.get(i) != new.get(i)]
            aid = edited[0].action_id if edited else None
            if aid and aid != self.commands_tab.editor.action_id:
                self.commands_tab.reveal(aid)
            self.tabs.setCurrentWidget(self.commands_tab)
        elif seqs and not cmds:
            self.tabs.setCurrentWidget(self.sequences_tab)

    def _reload_pages(self) -> None:
        self.commands_tab.reload()
        self.sequences_tab.reload()

    def new_set(self) -> None:
        dlg = NewSetDialog(self)
        if dlg.exec() != NewSetDialog.DialogCode.Accepted:
            return
        cs = CommandSet(name=dlg.set_name(), mode=dlg.picker.mode())
        self.service.use_set(cs, dlg.path())
        self._reload_pages()
        self._message(f"Created {dlg.path().name}")

    def open_set(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Command Set", str(sets_dir()), FILE_FILTER
        )
        if not path:
            return
        from dudecmd.store.commands import is_command_set

        if not is_command_set(Path(path)):
            # Opening it anyway would save an empty set over it.
            from dudecmd.store.files import read_json
            from dudecmd.store.share import OLD_FORMATS

            name = Path(path).name
            if (read_json(Path(path)) or {}).get("format") in OLD_FORMATS:
                text = f"{name} holds shared sequences. Add them with Import on the Sequences page."
            else:
                text = f"{name} isn't a NOVA command set, or it's damaged. Nothing was changed."
            QMessageBox.warning(self, "Open Command Set", text)
            return
        try:
            data = load_commands(Path(path))
        except Exception as exc:
            QMessageBox.warning(self, "Open Command Set", f"Couldn't open that file. {exc}")
            return
        self.service.use_set(data, Path(path))
        self._reload_pages()
        self._message(f"Opened {Path(path).name}")
        self._warn_unusable(Path(path).name)

    def show_action(self, action_id: str) -> None:
        """Jump to an action on the Commands page."""
        self.tabs.setCurrentWidget(self.commands_tab)
        self.commands_tab.reveal(action_id)

    def _warn_unusable(self, name: str) -> None:
        """A set from someone else may use actions this player hasn't bound."""
        missing = self.service.unusable_commands()
        if not missing:
            return
        shown = missing[:12]
        more = f"\n…and {len(missing) - 12} more." if len(missing) > 12 else ""
        QMessageBox.information(
            self,
            "Open Command Set",
            f"{len(missing)} command(s) in {name} won't run yet, because their actions "
            "don't have a keyboard or mouse bind in your Star Citizen settings:\n\n"
            + "\n".join(f"•  {m}" for m in shown)
            + more
            + "\n\nBind them in the game, and NOVA picks them up (or press F5). Until then they're "
            "marked Unbound on the Commands page.",
        )

    def save(self) -> None:
        """Save the current file (changes are also saved as you go)."""
        self.service.save()
        self._message(f"Saved {self.service.commands_path.name}.")

    def save_as(self) -> None:
        """Save to a new file and keep working in it."""
        start = sets_dir() / safe_filename(self.service.commands.name)
        path, _ = QFileDialog.getSaveFileName(self, "Save Command Set As", str(start), FILE_FILTER)
        if not path:
            return
        path = as_set_path(path)
        self.service.save_as(path)
        self._message(f"Saved as {path.name}. You're now working in this file.")

    def export_set(self) -> None:
        """Save a copy somewhere else (to share or back up) and keep working here."""
        import json

        start = Path.home() / "Desktop" / safe_filename(self.service.commands.name)
        path, _ = QFileDialog.getSaveFileName(self, "Export a Copy", str(start), FILE_FILTER)
        if not path:
            return
        path = as_set_path(path)
        try:
            path.write_text(
                json.dumps(self.service.commands.to_json(), indent=1, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError as exc:
            QMessageBox.warning(self, "Export a Copy", f"Couldn't save the file. {exc}")
            return
        self._message(f"Exported a copy to {path}. You're still working in your own file.")

    def open_settings(self, page: str | None = None, draft: dict | None = None) -> None:
        self._settings_before = self._settings_snapshot()
        dlg = SettingsDialog(self.service, self, page, draft)
        dlg.saved.connect(self._settings_saved)  # each change, as it's made
        code = dlg.exec()
        # Free the dialog now: a closed one left alive keeps its timers running, and every
        # later restyle has to walk through it too.
        dlg.deleteLater()
        if code == SettingsDialog.ARRANGE:
            self._arrange_then_settings(dlg.arrange_target, dlg.draft or {})
            return
        if dlg.access_page.restart_now:
            self.restart()

    def _settings_snapshot(self) -> dict:
        from dudecmd.store.config import talk_mode, talk_triggers

        return {
            "ptt": talk_triggers(self.service.config),
            "mode": talk_mode(self.service.config),
            "look": copy.deepcopy(self.service.config.get("access")),
            "reading": self._log_readers(),
            "notes": self.notes.on,
            "starstrings": self.starstrings.enabled,
        }

    def _settings_saved(self) -> None:
        """A change in Settings was saved: bring the rest of the app up to date."""
        from dudecmd.store.config import TALK_MODES, talk_mode, talk_triggers

        old = getattr(self, "_settings_before", None) or self._settings_snapshot()
        self._settings_before = self._settings_snapshot()
        self.test_tab.refresh_hint()
        self._state(self.service.state)
        ptt = self.service.config["push_to_talk"]
        if not ptt["triggers"] and not ptt.get("open_mic"):
            self._message(
                "No push-to-talk key is set, so voice commands can't start. "
                "Add one in Settings › Voice."
            )
        elif old["mode"] != talk_mode(self.service.config):
            self._message(f"You're now using {TALK_MODES[talk_mode(self.service.config)]}.")
        elif old["ptt"] != talk_triggers(self.service.config):
            which = "Override key" if old["mode"] == "voice" else "Push-to-talk key"
            self._message(f"{which} updated.")
        if self.service.config.get("access") != old["look"]:
            self.apply_appearance()  # restyles everything: only when the look changed
            self.sequences_tab.reload()
        else:
            self._reload_pages()
        self.overlay.settings_changed()
        if self._log_readers() != old["reading"]:
            self._watch_log()  # the game log switch: start or stop reading
        self.starstrings.restart()  # on, off, or another game folder: watch the right one
        if self.starstrings.enabled and not old.get("starstrings"):
            self.starstrings.check_now()  # just turned on: look now, whenever it last did
        self._contracts_changed()
        self.board.show_pinned()  # pinned or not, from Settings
        self.price_card.show_pinned()  # UEX Lookup turned off: the pin goes too
        if self.notes.on != old.get("notes", self.notes.on):
            self.notes.set_enabled(self.notes.on)
        if not (self.service.config.get("message_overlay") or {}).get("enabled", True):
            self.message_overlay.hide()
        self.location_title.settings_changed()
        s = self.service.config.get("screen", {})
        if not (s.get("enabled") and s.get("scan")) and not self.scan_overlay.arranging:
            self.scan_overlay.clear()  # turned off: take any results down too

    def _prices_ready(self) -> bool:
        if (self.service.config.get("prices") or {}).get("enabled"):
            return True
        self._message("Turn on UEX Lookup in Settings › Overlays › UEX Lookup first.")
        return False

    def _prices_open(self, on: bool) -> None:
        """One box: the full size opening hides the small size; closing it brings the
        small size back while its lookup is up."""
        if on:
            self.price_card.hide()
        else:
            self.price_card.show_when_closed()

    def price_lookup(self, words: str) -> None:
        """ "price check quantainium": open UEX Lookup on the answer."""
        if not self._prices_ready():
            return
        card = (self.service.config.get("prices") or {}).get("card", True)
        if self.prices.editing or card is False:
            self.prices.lookup(words)  # open already, or the player wants the full view
        else:
            self.price_card.lookup(words)

    def use_layout(self, name: str) -> None:
        if self.overlays.apply_layout(name):
            self._message(f"Using the {name} overlay layout.")

    def save_layout(self) -> None:
        """Keep where the overlays sit now under a name (tray menu, Settings)."""
        from PySide6.QtWidgets import QInputDialog

        name, ok = QInputDialog.getText(
            self, "Save Overlay Layout", "Name, e.g. Hauling or Mining:"
        )
        if not ok or not name.strip():
            return
        name = self.overlays.save_layout(name)
        voice = (self.service.config.get("access") or {}).get("voice_control")
        say = f" Say “{name} layout” to use it." if voice else ""
        self._message(f"Saved the {name} overlay layout.{say}")

    def _arrange_then_settings(self, key: str, draft: dict) -> None:
        """An Arrange button in Settings: show that overlay to move, then open Settings
        again on the Overlay page, with the changes you hadn't saved still there."""
        if key.startswith("open:"):
            self._open_then_settings(key.removeprefix("open:"), draft)
            return
        if key == "all":
            box, start = self.overlays, self.overlays.arrange_all
        elif key.startswith("only:"):  # UEX Lookup, the Contract Board, or the notes
            name = key.removeprefix("only:")
            if name == "Notes":
                only = list(self.notes.boxes)
            else:
                only = [e.window for e in self.overlays.entries if e.name == name and e.arranged]
            box = self.overlays

            def start() -> None:
                self.overlays.arrange_all(only)
        else:
            box = {
                "message_overlay": self.message_overlay,
                "scan_overlay": self.scan_overlay,
                "location_overlay": self.location_title,
            }.get(key, self.overlay)
            start = box.arrange

        def back() -> None:
            box.arranged.disconnect(back)
            for k in OWN_LOOK:  # place, and the look
                if k in self.service.config:
                    draft[k] = copy.deepcopy(self.service.config[k])
            QTimer.singleShot(0, lambda: self.open_settings("Overlays", draft))

        box.arranged.connect(back)
        self.overlay.settings_changed()
        QTimer.singleShot(150, start)

    def _open_then_settings(self, what: str, draft: dict) -> None:
        """An Open button in Settings: open that overlay to click and type in, then open
        Settings again when it closes."""
        if what == "prices":
            box = self.prices
        elif what == "board":
            box = self.board
        else:
            box = self.notes.find(what.removeprefix("note:"))
        page = {"prices": "UEX Lookup", "board": "Contract Board"}.get(what, "Notes")
        if box is None:
            QTimer.singleShot(0, lambda: self.open_settings(page, draft))
            return

        def back(editing: bool) -> None:
            if editing:
                return
            box.editing_changed.disconnect(back)
            QTimer.singleShot(0, lambda: self.open_settings(page, draft))

        box.editing_changed.connect(back)
        QTimer.singleShot(150, box, lambda: box.start_editing(keys=True))

    def _dictate(self, said) -> None:
        if self._notes_ready():
            self.notes.dictate(*said)

    def _notes_ready(self) -> bool:
        if self.notes.on:
            return True
        self._message("Notes are off. Turn them on in Settings › Overlays.")
        return False

    def _headtrack(self, status) -> None:
        """Head tracking lost the player's face, or has it back: say so over the game."""
        marker = status.get("marker") if isinstance(status, dict) else ""
        if marker:
            self.overlay.show_message(marker, name="Head Tracking")

    def _seq_message(self, payload) -> None:
        """A sequence's message step ran: show it on the overlay the step picked."""
        from dudecmd.store.commands import OWN_OVERLAY

        step, name = payload
        own = step.overlay == OWN_OVERLAY
        if own and not (self.service.config.get("message_overlay") or {}).get("enabled", True):
            return  # Custom Messages is switched off
        box = self.message_overlay if own else self.overlay
        box.show_message(step.message, step.icon, step.color, name)

    def _scan(self, scan) -> None:
        """A mining scan value the screen reader found: show what it means."""
        s = self.service.config.get("screen", {})
        if s.get("enabled") and s.get("scan"):
            self.scan_overlay.show_scan(scan)

    def _prompt(self, text: str) -> None:
        self.overlay.show_prompt(text)
        self._message(text)

    def app_command(self, name: str) -> None:
        """A spoken app command (Settings › Accessibility › Voice control)."""
        if name == "mute":
            self.set_muted(True)
        elif name == "mute_toggle":  # a macro pad button: one press mutes, the next unmutes
            self.set_muted(not self.service.muted)
        elif name.startswith("layout:"):  # "hauling layout"
            if self.overlays.apply_layout(name.removeprefix("layout:")):
                self._message(f"Using the {name.removeprefix('layout:')} overlay layout.")
        elif name == "focus":  # Overlay Focus: click the notes, or back to the game
            if not self.overlays.interactive():
                self._message("No overlays to click yet. Add a note from the tray menu.")
            else:
                self.overlays.toggle_focus()
        elif name == "contracts":  # the Contract Board key: open or close it
            self.board.toggle_editing()
        elif name == "show_contracts":
            self.board.start_editing()
        elif name == "hide_contracts":
            self.board.stop_editing()
        elif name == "status":
            self._status_report()
        elif name == "next_stop":
            from dudecmd.contracts.board import summary

            text = summary(self.contracts.board(), self.contracts.stop_order)
            self.overlay.show_message(
                text or "No contracts on the board.", name=self.overlay.speaker or "Next stop"
            )
        elif name in ("prices", "show_prices", "hide_prices"):
            if name == "hide_prices":
                self.prices.stop_editing()
            elif self._prices_ready():
                card = self.price_card
                grow = card.entry if card.isVisible() and not self.prices.editing else None
                if name == "show_prices":
                    self.prices.start_editing()
                else:
                    self.prices.toggle_editing()
                if grow is not None and self.prices.editing:
                    self.prices.show_entry(grow)  # the small size grows: same item
        elif name in ("edit_notes", "show_notes", "toggle_notes") and not self._notes_ready():
            pass
        elif name == "edit_notes":
            self.notes.edit_all()
        elif name == "show_notes":
            self.notes.show_all()
        elif name == "hide_notes":
            self.notes.hide_all()
        elif name == "toggle_notes":  # a macro pad button: one press shows, the next hides
            self.notes.toggle_all()
        elif name == "overlays":  # Hide All, or bring them back
            hidden = self.overlays.toggle_hidden()
            self._message("Overlays hidden." if hidden else "Overlays showing again.")
        elif name == "show":
            self.bring_to_front()
        elif name == "settings":
            self.bring_to_front()
            self.open_settings()
        else:
            page = {"commands": "Commands", "sequences": "Sequences", "diagnostics": "Diagnostics"}
            if name in page:
                self.bring_to_front()
                self.show_page(page[name])

    def apply_appearance(self) -> None:
        """Settings › Accessibility changed how things look: restyle without a restart."""
        from PySide6.QtWidgets import QApplication

        from dudecmd.ui import access

        app = QApplication.instance()
        if app is None or self.theme is None:
            return
        access.apply_appearance(app, self.theme, self.service.config)
        self.commands_tab.reload()
        self.update()

    def check_updates(self) -> None:
        from dudecmd.update import client

        if client.install_root() is None:
            self._message("Updates only work in the installed app, not when running from source.")
            return
        self._message("Checking for updates…")
        self.update_banner.check(silent=False, report=self._message)

    def quick_search(self) -> None:
        from dudecmd.ui.quick_search import QuickSearch

        dlg = QuickSearch(self.service, self)
        if dlg.exec() != QuickSearch.DialogCode.Accepted or dlg.chosen is None:
            return
        hit = dlg.chosen
        if hit.kind == "action":
            self.show_action(hit.target)
        elif hit.kind == "sequence":
            self.tabs.setCurrentWidget(self.sequences_tab)
            self.sequences_tab._select(hit.target)
        else:
            self.open_settings(hit.target)

    def user_guide(self) -> None:
        from dudecmd.ui.guide import GuideDialog

        GuideDialog(self).exec()

    def privacy_policy(self) -> None:
        from dudecmd.ui.guide import GuideDialog, privacy_path

        GuideDialog(self, path=privacy_path(), title="NOVA Privacy Policy").exec()

    def whats_new(self) -> None:
        from dudecmd.ui.whats_new import WhatsNewDialog

        if self.whats_new_banner.isVisible():  # seen now, either way
            self.whats_new_banner.done()
            WhatsNewDialog(self.whats_new_banner.releases, self).exec()
        else:
            WhatsNewDialog(parent=self).exec()

    def tour(self, key: str = "start") -> None:
        from dudecmd.ui.tour import Tour

        self._tour = Tour(self, key)
        self._tour.start()

    def _fill_tours(self) -> None:
        """Feature Tours in the logo menu: each one, ticked once it's been taken."""
        from dudecmd.ui.tour import TOURS

        self.tours_menu.clear()
        done = set(self.service.config["ui"].get("tours_done") or [])
        for key, t in TOURS.items():
            a = self.tours_menu.addAction(t.title, lambda k=key: self.tour(k))
            a.setToolTip(t.about)
            a.setCheckable(True)
            a.setChecked(key in done)
        self.tours_menu.setToolTipsVisible(True)

    def copy_referral(self) -> None:
        from PySide6.QtGui import QGuiApplication

        from dudecmd import REFERRAL_CODE

        QGuiApplication.clipboard().setText(REFERRAL_CODE)
        self._message(f"Copied the referral code {REFERRAL_CODE}.")

    def feedback(self) -> None:
        """Open the NOVA Discord server, where bugs and ideas are posted."""
        import webbrowser

        import dudecmd

        webbrowser.open(dudecmd.FEEDBACK_URL)

    def donate(self) -> None:
        """Open the donation page in the browser."""
        import dudecmd

        if not dudecmd.donations_ready():
            self._message("Donations aren't set up yet. Thanks for thinking of it!")
            return
        import webbrowser

        webbrowser.open(dudecmd.DONATE_URL)

    def about(self) -> None:
        from dudecmd.ui.about import AboutDialog

        AboutDialog(self).exec()

    def bring_to_front(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def restart(self) -> None:
        app = QApplication.instance()
        if app is not None:
            app.setProperty("restart", True)
        self.quit_app()

    def quit_app(self) -> None:
        self._quitting = True
        self.close()

    def closeEvent(self, event: QCloseEvent) -> None:
        if (
            self.service is not None
            and not self._quitting
            and self.service.config["ui"].get("minimize_to_tray", True)
            and self.tray.isVisible()
            and self.tray.isSystemTrayAvailable()  # GNOME has none without an extension
        ):
            event.ignore()
            self.hide()
            if getattr(self, "_told_tray", False):
                return
            self._told_tray = True
            self.tray.showMessage(
                "NOVA is still listening",
                "Right-click the tray icon to quit.",
                self.tray.icon(),
                3000,
            )
            return
        if self.service is not None:
            from dudecmd.store.config import save_config

            for box in (
                self.overlay,
                self.message_overlay,
                self.scan_overlay,
                self.location_title,
            ):
                box.end_arrange()
                box.close()
                if box.bar is not None:
                    box.bar.close()
            save_config(self.service.config)
            if self.flight_log is not None:
                self.flight_log.close()
            self.service.shutdown()
            self.tray.hide()
            self.update_banner.apply_on_exit()
        event.accept()
        QApplication.instance().quit()
