"""The Discord tip on the Push-to-Talk card: give Discord's Push to Mute the same key, so
voice commands don't go out to friends in a voice channel.

It shows the player's own push-to-talk key as a keycap and keeps it up to date, so the
step to take is right there to copy, not described.
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from dudecmd.ui.widgets.common import PALETTE, label
from dudecmd.ui.widgets.rows import paint_keys

TITLE = "Using Discord with Friends?"
INTRO = (
    "Set Discord's <b>push-to-mute</b> to the same keybind as NOVA's "
    "<b>push-to-talk</b> so your voice commands don't go out to everyone in your channel."
)
PATH = ("User Settings", "System", "Custom Keybinds")
FOOTNOTE = (
    "Only needed if Discord uses Voice Activity. With Discord's own push-to-talk, friends can't "
    "hear you unless you hold that key."
)
STEPS = (
    "In Discord, open User Settings (the gear next to your name at the bottom left), then "
    "go to System › Custom Keybinds. Choose Push to Mute"
)


class HeadsetIcon(QWidget):
    """A headset on a soft accent circle. Drawn in the theme's colors."""

    def __init__(self, size: int = 34, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setAccessibleName("Discord tip")

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s = float(self.width())
        ring = QColor(PALETTE["accent"])
        ring.setAlpha(70)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ring)
        p.drawEllipse(QRectF(0, 0, s, s))
        ink = QColor(PALETTE.get("accent_light", PALETTE["text"]))
        u = s / 34
        p.setPen(QPen(ink, 2.2 * u, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(9 * u, 9 * u, 16 * u, 16 * u), 0, 180 * 16)  # the band
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ink)
        p.drawRoundedRect(QRectF(7.5 * u, 16 * u, 5 * u, 8.5 * u), 2 * u, 2 * u)
        p.drawRoundedRect(QRectF(21.5 * u, 16 * u, 5 * u, 8.5 * u), 2 * u, 2 * u)
        p.end()


class Keycap(QWidget):
    """One key (or combo) drawn like the keycaps in the lists."""

    def __init__(self, text: str = "", parent=None) -> None:
        super().__init__(parent)
        self.text = text

    def set_text(self, text: str) -> None:
        self.text = text
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        w = sum(self.fontMetrics().horizontalAdvance(k) + 24 for k in self.text.split(" + "))
        return QSize(max(30, w), 24)

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        paint_keys(p, QRectF(self.rect()), self.text, self.font(), plain=True)
        p.end()


def _step(n: int, *parts) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setSpacing(6)
    num = QLabel(str(n))
    num.setObjectName("stepNumber")
    num.setAlignment(Qt.AlignmentFlag.AlignCenter)
    num.setFixedSize(20, 20)
    row.addWidget(num)
    row.addSpacing(2)
    for part in parts:
        row.addWidget(part)
    row.addStretch(1)
    return row


def _chip(text: str) -> QLabel:
    c = QLabel(text)
    c.setObjectName("pathChip")
    return c


def _sep() -> QLabel:
    s = QLabel("›")
    s.setObjectName("pathSep")
    return s


class DiscordTip(QFrame):
    def __init__(self, keys: list[str] | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("callout")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 12, 14, 12)
        lay.setSpacing(12)
        lay.addWidget(HeadsetIcon(), 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(8)
        col.addWidget(label(TITLE, "calloutTitle"))
        intro = label(INTRO, "calloutText", wrap=True)
        intro.setTextFormat(Qt.TextFormat.RichText)
        col.addWidget(intro)
        path = []
        for i, part in enumerate(PATH):
            if i:
                path.append(_sep())
            path.append(_chip(part))
        col.addLayout(_step(1, label("In Discord, go to", "calloutText"), *path))
        self.key = Keycap()
        self.press = label("", "calloutText")
        col.addLayout(
            _step(
                2,
                label("Choose <b>Push to Mute</b> and press", "calloutText"),
                self.key,
                self.press,
            )
        )
        col.addWidget(label(FOOTNOTE, "calloutNote", wrap=True))
        lay.addLayout(col, 1)
        self.setAccessibleName(TITLE)
        self.set_keys(keys or [])

    def set_keys(self, keys: list[str]) -> None:
        """The player's push-to-talk keys, as shown (e.g. "Caps Lock")."""
        self.key.set_text(keys[0] if keys else "")
        self.key.setVisible(bool(keys))
        self.press.setText("your push-to-talk key." if not keys else "")
        self.press.setVisible(not keys)
        steps = STEPS
        said = f"and press {keys[0]}." if keys else "and press your push-to-talk key."
        self.setAccessibleDescription(
            f"{INTRO} {steps} {said} {FOOTNOTE}".replace("<b>", "").replace("</b>", "")
        )
