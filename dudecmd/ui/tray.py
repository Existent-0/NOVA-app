"""Tray icon: color shows the state (gray idle, blue listening, amber processing, red muted
or error). Menu: Mute Voice Commands, Refresh Binds, Open, Quit."""

from __future__ import annotations

from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

STATE_COLORS = {
    "Idle": "#9D96AE",
    "Listening": "#4C8DFF",
    "Processing": "#E0A23A",
    "Muted": "#E05561",
    "Error": "#E05561",
}


def make_icon(color: str) -> QIcon:
    """The black hole icon with its disk in the state color."""
    from dudecmd.ui.icon import tray_icon

    return tray_icon(color)


class Tray(QSystemTrayIcon):
    def __init__(self, window) -> None:
        super().__init__(make_icon(STATE_COLORS["Idle"]), window)
        self.window = window
        self.setToolTip("NOVA")
        menu = QMenu()
        self.mute = QAction("Mute Voice Commands", menu, checkable=True)
        self.mute.toggled.connect(window.set_muted)
        reload = QAction("Refresh Binds", menu)
        reload.triggered.connect(window.service.reload_binds)
        open_ = QAction("Open", menu)
        open_.triggered.connect(window.bring_to_front)
        quit_ = QAction("Quit", menu)
        quit_.triggered.connect(window.quit_app)
        for a in (self.mute, reload, open_):
            menu.addAction(a)
        # Overlay layouts: switch, or keep the current arrangement under a name.
        self.layouts = menu.addMenu("Overlay Layouts")
        self.layouts.aboutToShow.connect(self._fill_layouts)
        board = QAction("Contract Board", menu)
        board.triggered.connect(lambda: window.board.start_editing())
        menu.addAction(board)
        prices = QAction("UEX Lookup", menu)
        prices.triggered.connect(lambda: window.app_command("show_prices"))
        menu.addAction(prices)
        self.notes_menu = menu.addMenu("Notes")
        self.notes_menu.aboutToShow.connect(self._fill_notes)
        menu.addSeparator()
        menu.addAction(quit_)
        self.setContextMenu(menu)
        self._menu = menu
        self.activated.connect(self._activated)

    def _fill_layouts(self) -> None:
        m, ov = self.layouts, self.window.overlays
        m.clear()
        current = self.window.service.config.get("overlay_layout")
        for name in ov.layouts():
            a = m.addAction(name)
            a.setCheckable(True)
            a.setChecked(name == current)
            a.triggered.connect(lambda _=False, n=name: self.window.use_layout(n))
        if ov.layouts():
            m.addSeparator()
        m.addAction("Save Current Layout…").triggered.connect(self.window.save_layout)

    def _fill_notes(self) -> None:
        m, notes = self.notes_menu, self.window.notes
        m.clear()
        m.addAction("New Note").triggered.connect(lambda: notes.new_note())
        if notes.boxes:
            m.addAction("Edit Notes").triggered.connect(notes.edit_all)
            m.addSeparator()
            for box in notes.boxes:
                a = m.addAction(box.note.name)
                a.triggered.connect(lambda _=False, b=box: b.start_editing())

    def _activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.window.bring_to_front()

    def set_state(self, state: str) -> None:
        if state == getattr(self, "_state", None):
            return  # the system tray redraws on every setIcon
        self._state = state
        self.setIcon(make_icon(STATE_COLORS.get(state, STATE_COLORS["Idle"])))
        self.setToolTip(f"NOVA – {state}")
