"""The one bar shown during Arrange All (O2): what to do, and Done."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton

MANY = "Drag the overlays where you want them. Edges snap to each other."
ONE = "Drag the overlay where you want it. Edges snap to the others and the screen."


class ArrangeAllBar(QFrame):
    done = Signal()

    def __init__(self, manager) -> None:
        super().__init__(None)
        self.manager = manager
        self.setObjectName("overlayBar")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 8, 8, 8)
        lay.setSpacing(12)
        self.text = QLabel(MANY)
        lay.addWidget(self.text)
        ok = QPushButton("Done")
        ok.setObjectName("primary")
        ok.clicked.connect(self.done)
        lay.addWidget(ok)

    def say(self, count: int) -> None:
        self.text.setText(MANY if count > 1 else ONE)

    def place(self) -> None:
        """Bottom center of the main screen, out of the way of the overlays' usual spot."""
        self.adjustSize()
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        a = screen.availableGeometry()
        self.move(a.center().x() - self.width() // 2, a.bottom() - self.height() - 60)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.done.emit()
        else:
            super().keyPressEvent(event)
