"""The banner that tells players about game actions once: the game keeps them off until the
player turns them on in its own options, and NOVA can't do that for them."""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton

log = logging.getLogger(__name__)
TEXT = (
    "NOVA now supports Telemetry Actions. Enable Game Telemetry and "
    "Game Telemetry Actions here: Options › Comms, FOIP, VR &amp; Head Tracking"
)


class ActionsBanner(QFrame):
    def __init__(self, window) -> None:
        super().__init__()
        self.service = window.service
        self.setObjectName("updateBanner")
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 6, 10, 6)
        h.setSpacing(8)
        self.text = QLabel(TEXT)
        self.text.setObjectName("updateText")
        self.text.setTextFormat(Qt.TextFormat.RichText)
        self.text.setWordWrap(True)
        h.addWidget(self.text, 1)
        self.got_it = QPushButton("Got It")
        self.got_it.setObjectName("bannerButton")
        self.got_it.setCursor(Qt.CursorShape.PointingHandCursor)
        self.got_it.clicked.connect(self.done)
        h.addWidget(self.got_it)
        self.hide()

    def look(self) -> None:
        """Show it, unless the player has seen it or turned game actions off."""
        link = self.service.config.get("game_link") or {}
        wanted = link.get("enabled", True) and link.get("actions", True)
        self.setVisible(bool(wanted) and not link.get("actions_told"))

    def done(self) -> None:
        from dudecmd.store.config import save_config

        self.hide()
        self.service.config.setdefault("game_link", {})["actions_told"] = True
        try:
            save_config(self.service.config)
        except OSError:
            log.exception("Couldn't save that the game actions banner was seen")
