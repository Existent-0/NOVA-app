"""Diagnostics › Game Link: whether NOVA can read the game's telemetry, and what it
says right now."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QGridLayout, QPushButton, QVBoxLayout, QWidget

from dudecmd.telemetry import client, situation
from dudecmd.ui.widgets import metrics
from dudecmd.ui.widgets.common import label

REFRESH_MS = 250  # four times a second is plenty to read


class GameLinkPanel(QFrame):
    def __init__(self, service, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        self.setObjectName("gameLinkPanel")
        self.setMinimumWidth(260)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(metrics.PAD, metrics.PAD, metrics.PAD, metrics.PAD)
        lay.setSpacing(12)
        self.status = label("", "muted", wrap=True)
        lay.addWidget(self.status)
        self.rows = QWidget()
        self.grid = QGridLayout(self.rows)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(6)
        self.grid.setColumnStretch(1, 1)
        lay.addWidget(self.rows)
        self.all = QPushButton("Show All Readings")
        self.all.setToolTip("Everything the game reports, like gravity, air pressure and speed")
        self.all.setMinimumHeight(metrics.CTL)
        self.all.clicked.connect(self._show_all)
        lay.addWidget(self.all, 0, Qt.AlignmentFlag.AlignLeft)
        self._window = None
        lay.addStretch(1)
        self._shown: list[tuple[str, str]] = []
        self.timer = QTimer(self)
        self.timer.setInterval(REFRESH_MS)
        self.timer.timeout.connect(self.refresh)
        self.refresh()

    def showEvent(self, event) -> None:  # noqa: N802
        self.timer.start()
        self.refresh()
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        self.timer.stop()
        super().hideEvent(event)

    def _show_all(self) -> None:
        if self._window is None:
            from dudecmd.ui.readings_window import ReadingsWindow

            self._window = ReadingsWindow(self.service, self.window())
        self._window.show()
        self._window.raise_()
        self._window.activateWindow()

    def refresh(self) -> None:
        link = self.service.game_link
        if link is None:
            self.status.setText("Off. Turn on Use Telemetry in Settings › General.")
            self._set_rows(self._mining())
            return
        where = f"Star Citizen {link.channel_name}" if link.channel_name else ""
        self.status.setText(client.status_text(link.status, where))
        connected = link.status == client.CONNECTED
        rows = situation.summary(link.frame) if connected else []
        game = getattr(self.service.pipeline, "game", None)
        if connected and game is not None:
            rows = [*rows, ("Game actions", game.status())]
        self._set_rows(rows + self._mining())

    def _mining(self) -> list[tuple[str, str]]:
        """How Mining Signatures' screen reading is going, or nothing while it's off."""
        reader = getattr(self.service, "screen", None)
        return [("Mining Signatures", reader.status())] if reader is not None else []

    def _set_rows(self, rows: list[tuple[str, str]]) -> None:
        if rows == self._shown:
            return
        self._shown = rows
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        for i, (name, value) in enumerate(rows):
            self.grid.addWidget(label(name, "statName"), i, 0, Qt.AlignmentFlag.AlignTop)
            self.grid.addWidget(label(value, wrap=True), i, 1)
        self.rows.setVisible(bool(rows))
