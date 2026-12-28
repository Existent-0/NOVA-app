"""Location Titles: where you are, for a few seconds, as you get there.

Plain text over the game with no box behind it: the place, what it's in, and the stardate
and time. A soft dark edge around the letters keeps them readable over a bright sky. It
fades in, stays a moment, and fades out. When to show is dudecmd/telemetry/arrivals.py.
"""

from __future__ import annotations

import math
from datetime import datetime

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QPainter,
    QPainterPath,
    QPen,
)

from dudecmd.telemetry.arrivals import Place, stardate
from dudecmd.ui.overlay import RADIUS, Overlay, _side
from dudecmd.ui.widgets.common import PALETTE

KEY = "location_overlay"
PLACE = "place"
WIDTH = 720
FADE_IN_MS, FADE_OUT_MS = 350, 500
PAD = 8  # px: room for the letters' dark edge
SMALLEST = 0.5  # a long name shrinks this far before it's cut short
# The dark edge: (how far it reaches, as a part of the letter size; how dark)
EDGE = ((0.24, 0.14), (0.15, 0.24), (0.08, 0.55))
LINE = 1.32  # a line's height, as a part of the letter size


def _line(font: QFont) -> float:
    return font.pixelSize() * LINE


class LocationTitle(Overlay):
    opacity_label = "Strength"
    opacity_tip = "How solid the text is"
    place = Place("", "")
    when = ""

    def __init__(self, service, save=None, *, title_font: str = "", body_font: str = "") -> None:
        super().__init__(service, save, title_font=title_font, body_font=body_font, key=KEY)

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.get("enabled", True))

    @property
    def size_hints(self) -> tuple[str, str]:
        return "The place", "What it's in, and the stardate"

    # -- where it sits --
    def default_spot(self) -> QRect:
        """Bottom left of the main screen, measured on the whole screen like the game."""
        screen = QGuiApplication.primaryScreen()
        area = screen.geometry() if screen else QRect(0, 0, 1920, 1080)
        h = self._need()
        x = area.left() + round(area.width() * 0.03)
        y = area.bottom() + 1 - round(area.height() * 0.06) - h
        return QRect(x, y, min(WIDTH, area.width() * 2 // 5), h)

    def _need(self) -> int:
        head, body = self._fonts()
        lines = 2 + bool(self.cfg.get("stardate", True))
        tall = _line(head) + (lines - 1) * _line(body)
        return math.ceil(tall + PAD * 2)

    def _low(self, g: QRect) -> bool:
        """In the lower half of its screen, where the text keeps to the box's bottom."""
        screen = QGuiApplication.screenAt(g.center()) or QGuiApplication.primaryScreen()
        return screen is None or g.center().y() > screen.geometry().center().y()

    def fit_text(self) -> None:
        """Tall enough for every line, growing away from the nearer screen edge."""
        g, need = self.geometry(), self._need()
        if g.height() < need:
            top = g.bottom() + 1 - need if self._low(g) else g.top()
            self.setGeometry(QRect(g.left(), top, g.width(), need))

    def fit_scans(self) -> None:  # called when arranging starts and when a size changes
        self.fit_text()
        if self.bar is not None and self.arranging:
            self.bar.follow(self.geometry())

    # -- showing it --
    def show_place(self, place: Place, when: datetime | None = None) -> None:
        if not self.enabled or self.arranging or self.suppressed:
            return
        self.linger.stop()
        self.fade.stop()
        up = self.isVisible()
        self.place, self.status = place, PLACE
        self.when = stardate(when or datetime.now()) if self.cfg.get("stardate", True) else ""
        still = self._still()
        if not up:
            self.setWindowOpacity(1.0 if still else 0.0)
            self.setGeometry(self.saved_geometry())
            self.fit_text()
            self.show()
        self.raise_()  # stay above a borderless game window
        self.update()
        if still:
            self.setWindowOpacity(1.0)
        else:
            self.fade.setDuration(FADE_IN_MS)
            self.fade.setStartValue(self.windowOpacity())
            self.fade.setEndValue(1.0)
            self.fade.start()
        self.linger.start(int(float(self.cfg.get("linger_s", 4)) * 1000) + FADE_IN_MS)

    def _fade_out(self) -> None:
        self.fade.setDuration(FADE_OUT_MS)
        super()._fade_out()

    # -- drawing --
    def _fonts(self) -> tuple[QFont, QFont]:
        dpi = self.logicalDpiY() / 72
        fonts = []
        for size, weight in zip(
            self.text_sizes(), (QFont.Weight.DemiBold, QFont.Weight.Medium), strict=True
        ):
            f = QFont(self.title_font)
            f.setPixelSize(max(6, round(size * dpi)))
            f.setWeight(weight)
            fonts.append(f)
        return fonts[0], fonts[1]

    def _lines(self) -> list[tuple[str, QFont]]:  # type: ignore[override]
        head, body = self._fonts()
        if self.arranging:
            place = Place("Everus Harbor", "Hurston")
            when = stardate(datetime.now()) if self.cfg.get("stardate", True) else ""
        else:
            place, when = self.place, self.when
        lines = [(place.name, head), (place.within, body), (when, body)]
        return [(t, f) for t, f in lines if t]

    def _fitted(self, text: str, font: QFont, room: float) -> tuple[str, QFont]:
        """A long name gets smaller to fit the box, then is cut short."""
        wide = QFontMetricsF(font).horizontalAdvance(text)
        if wide > room > 0:
            font = QFont(font)
            font.setPixelSize(max(6, int(font.pixelSize() * max(SMALLEST, room / wide))))
            text = QFontMetricsF(font).elidedText(text, Qt.TextElideMode.ElideRight, room)
        return text, font

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.arranging:  # a box to grab; it's gone when you're done
            bg = QColor(PALETTE["background"])
            bg.setAlphaF(0.45)
            p.setBrush(bg)
            p.setPen(QPen(QColor(PALETTE["accent_light"]), 2, Qt.PenStyle.DashLine))
            p.drawRoundedRect(r, RADIUS, RADIUS)
        room = self.width() - PAD * 2
        lines = [self._fitted(t, f, room) for t, f in self._lines()]
        tall = sum(_line(f) for _t, f in lines)
        side = _side(self.geometry())
        y = self.height() - PAD - tall if self._low(self.geometry()) else float(PAD)
        p.setOpacity(max(0.0, min(1.0, float(self.cfg.get("opacity", 0.85)))))
        color = QColor(self.cfg.get("color") or PALETTE["text"])
        for text, font in lines:
            fm = QFontMetricsF(font)
            wide = fm.horizontalAdvance(text)
            x = {"left": PAD, "right": self.width() - PAD - wide}.get(
                side, (self.width() - wide) / 2
            )
            shape = QPainterPath()
            shape.addText(x, y + (_line(font) + fm.capHeight()) / 2, font, text)
            p.setBrush(Qt.BrushStyle.NoBrush)
            for reach, dark in EDGE:
                edge = QColor("black")
                edge.setAlphaF(dark)
                width = min(PAD * 2.0, max(2.0, font.pixelSize() * reach))
                p.strokePath(
                    shape,
                    QPen(
                        edge,
                        width,
                        Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin,
                    ),
                )
            p.fillPath(shape, color)
            y += _line(font)
        p.setOpacity(1.0)
        if self.arranging:
            self._paint_arrange(p, r)
        p.end()
