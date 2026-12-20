"""Animated splash shown while the keybinds and the speech model load.

NOVA's black hole sits above the title and runs its whole cycle (ui/nova_core.py): it
feeds on matter streaming in from every side and swells, collapses to a point, goes nova
with a flash, a shockwave and ejecta, then re-forms. A progress line follows the load steps.

Smoothness: everything that doesn't move is painted once into cached layers, and the
animation runs on its own clock that advances at most one frame per tick. When the
loader briefly holds up the UI thread, the motion pauses and carries on from where it was
instead of jumping ahead.
"""

from __future__ import annotations

import math
import random

from PySide6.QtCore import (
    QElapsedTimer,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QFont,
    QGuiApplication,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QWidget

from dudecmd.ui.icon import breath_amount, hole_path

W, H = 860, 484
STARS = 0
FPS_MS = 16
MAX_STEP_S = 1 / 30  # the animation clock never jumps more than this per tick
HOLE = QPointF(W * 0.5, H * 0.36)
HOLE_R = 34.0
FIELD = 470.0  # how far out the infall starts
BREATH_S = 6.0
TITLE = "NOVA"
TAGLINE = "NEURAL ONBOARD VOICE ASSISTANT"


def _c(hex_: str, alpha: int = 255) -> QColor:
    c = QColor(hex_)
    c.setAlpha(max(0, min(255, int(alpha))))
    return c


class Splash(QWidget):
    def __init__(self, theme, version: str, steps: int = 3, still: bool = False) -> None:
        super().__init__(
            None,
            Qt.WindowType.SplashScreen
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(W, H)
        self.theme = theme
        self.version = version
        self.steps = max(1, steps)
        self.still = still  # Reduce motion: a still picture, no spinning or fading
        self.step = 0
        self.message = ""
        self._shown = 0.0  # progress as drawn, eases toward the real value
        self._rng = random.Random(7)
        self._stars = [self._new_star(fresh=True) for _ in range(STARS)]
        self._t = 0.0  # animation time (see MAX_STEP_S)
        self._clock = QElapsedTimer()
        self._clock.start()
        self._last = 0.0
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._fade: QPropertyAnimation | None = None
        from dudecmd.ui.nova_core import NovaCore

        self._core = NovaCore(particles=340, ejecta=110, seed=11).seek(0.18)
        self._backdrop = self._paint_backdrop()
        self._title_layer = self._paint_title()

    # -- public API (mirrors the bits of QSplashScreen the app used) --
    def showMessage(self, text: str, *_args) -> None:  # noqa: N802
        self.message = text
        self.update()

    def advance(self, text: str) -> None:
        """Next load step: move the progress line along and show what's happening."""
        self.step = min(self.steps, self.step + 1)
        self.showMessage(text)

    def start(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            self.move(geo.center().x() - W // 2, geo.center().y() - H // 2)
        self.setWindowOpacity(0.0)
        self.show()
        if not self.still:
            self._timer.start(FPS_MS)
        self._animate_opacity(0.0, 1.0, 350)

    def finish(self, _window=None) -> QPropertyAnimation:
        self.step = self.steps
        self.message = "Ready."
        anim = self._animate_opacity(self.windowOpacity(), 0.0, 380)
        anim.finished.connect(self.close)
        return anim

    def closeEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        super().closeEvent(event)

    def _animate_opacity(self, a: float, b: float, ms: int) -> QPropertyAnimation:
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(1 if self.still else ms)
        self._fade.setStartValue(a)
        self._fade.setEndValue(b)
        self._fade.start()
        return self._fade

    def time(self) -> float:
        return self._t

    # -- animation --
    def _new_star(self, fresh: bool = False) -> list[float]:
        r = self._rng
        dist = r.uniform(HOLE_R * 1.6, W * 0.62) if fresh else r.uniform(W * 0.45, W * 0.65)
        angle = r.uniform(0, math.tau)
        bright = r.uniform(0.3, 1.0)
        return [angle, dist, angle, dist, bright]  # angle, dist, previous angle/dist, bright

    def _tick(self) -> None:
        now = self._clock.elapsed() / 1000
        dt = max(0.0, min(MAX_STEP_S, now - self._last))
        self._last = now
        self._t += dt
        self._core.advance(dt)
        for s in self._stars:
            s[2], s[3] = s[0], s[1]
            # Faster and tighter the closer they get: a slow spiral that whips in.
            pull = 2600.0 / max(s[1], HOLE_R)
            s[1] -= (18 + pull) * dt
            s[0] += (0.10 + 900.0 / max(s[1], HOLE_R) ** 1.5) * dt
            if s[1] <= HOLE_R * 1.05:
                s[:] = self._new_star()
        target = self.step / self.steps
        self._shown += (target - self._shown) * min(1.0, dt * 4)
        self.update()

    # -- cached layers --
    def _paint_backdrop(self) -> QPixmap:
        th = self.theme
        pm = QPixmap(W, H)
        pm.fill(QColor(th.color("background")))
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        image = th.image("splash")
        if image:
            img = QPixmap(str(image))
            if not img.isNull():
                img = img.scaled(
                    W,
                    H,
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                p.setOpacity(0.35)
                p.drawPixmap(0, 0, img)
                p.setOpacity(1.0)
        for cx, cy, r, color, alpha in (
            (0.18, 0.25, 0.60, "accent_deep", 90),
            (0.85, 0.80, 0.50, "accent_deep", 70),
        ):
            g = QRadialGradient(QPointF(W * cx, H * cy), W * r)
            g.setColorAt(0, _c(th.color(color), alpha))
            g.setColorAt(1, _c(th.color(color), 0))
            p.fillRect(0, 0, W, H, g)
        rng = random.Random(3)  # a fixed field of faint background stars
        for _ in range(140):
            a = rng.randint(30, 120)
            p.setPen(QPen(_c("#FFFFFF", a), rng.choice((0.8, 1.0, 1.4))))
            p.drawPoint(QPointF(rng.uniform(0, W), rng.uniform(0, H)))
        p.end()
        return pm

    def _paint_title(self) -> QPixmap:
        """The title with its glow, painted once (the shine sweep is drawn live)."""
        th = self.theme
        pm = QPixmap(W, 110)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setFont(self._title_font())
        rect = QRectF(0, 10, W, 64)
        for dx, dy, a in ((0, 0, 90), (-2, 0, 45), (2, 0, 45), (0, -2, 35), (0, 2, 35)):
            p.setPen(_c(th.color("accent"), a))
            p.drawText(rect.translated(dx, dy), Qt.AlignmentFlag.AlignCenter, TITLE)
        p.setPen(QColor(th.color("text")))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, TITLE)
        sub = QFont(th.title_font, 10)
        sub.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 5)
        p.setFont(sub)
        p.setPen(QColor(th.color("accent_light")))
        p.drawText(
            QRectF(0, rect.bottom() + 4, W, 22),
            Qt.AlignmentFlag.AlignCenter,
            TAGLINE,
        )
        p.end()
        return pm

    def _title_font(self) -> QFont:
        f = QFont(self.theme.title_font, 40)
        f.setBold(True)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 22)
        return f

    # -- drawing --
    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, W, H), 14, 14)
        p.setClipPath(clip)
        t = self._t
        p.drawPixmap(0, 0, self._backdrop)
        self._starfield(p)
        self._black_hole(p, t)
        self._title(p, t)
        self._hud(p, t)
        self._progress(p, t)
        p.setClipping(False)
        p.setPen(QPen(_c(self.theme.color("accent"), 140), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(0.6, 0.6, W - 1.2, H - 1.2), 14, 14)
        p.end()

    def _starfield(self, p: QPainter) -> None:
        light = QColor(self.theme.color("accent_light"))
        cx, cy = HOLE.x(), HOLE.y()
        for a, d, pa, pd, bright in self._stars:
            sx, sy = cx + math.cos(a) * d, cy + math.sin(a) * d * 0.82
            px, py = cx + math.cos(pa) * pd, cy + math.sin(pa) * pd * 0.82
            near = max(0.0, 1 - (d - HOLE_R) / (W * 0.5))
            c = QColor(light) if near > 0.6 else QColor(255, 255, 255)
            fade = min(1.0, (d - HOLE_R) / 30)  # dim right at the edge
            c.setAlpha(int((50 + 205 * near) * bright * fade))
            pen = QPen(c, 0.7 + 1.6 * near)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawLine(QPointF(px, py), QPointF(sx, sy))

    def _disk(self, p: QPainter, t: float, front: bool, pulse: float) -> None:
        """The accretion disk as a band of glowing ellipses; the back half is drawn
        before the hole and the front half over it."""
        light = self.theme.color("accent_light")
        p.save()
        p.translate(HOLE)
        p.rotate(-8)
        start = 180 * 16 if front else 0
        bands = 18
        for k in range(bands):
            u = k / (bands - 1)
            rx = HOLE_R * (1.35 + 1.9 * u)
            ry = rx * 0.17
            spin = QConicalGradient(QPointF(0, 0), (t * 50 + k * 9) % 360)
            base = 190 * (1 - u) ** 1.5 * pulse
            for pos, f in ((0.0, 1.0), (0.3, 0.55), (0.5, 1.0), (0.8, 0.55), (1.0, 1.0)):
                spin.setColorAt(pos, _c("#F1E6FF" if u < 0.25 else light, base * f))
            p.setPen(QPen(spin, 4.2 - 2.0 * u))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(QRectF(-rx, -ry, 2 * rx, 2 * ry), start, 180 * 16)
        p.restore()

    def _black_hole(self, p: QPainter, t: float) -> None:
        self._core.paint(p, HOLE, HOLE_R, FIELD, still=self.still)

    def _old_black_hole(self, p: QPainter, t: float) -> None:
        th = self.theme
        accent = th.color("accent")
        pulse = 1.0  # the glow holds still; the hole itself breathes
        breath = t / BREATH_S
        b = 0.0 if self.still else breath_amount(breath)
        g = QRadialGradient(HOLE, HOLE_R * 3.4)
        g.setColorAt(0.2, _c(accent, 130 * pulse))
        g.setColorAt(1.0, _c(accent, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawEllipse(HOLE, HOLE_R * 3.4, HOLE_R * 3.4)
        self._disk(p, t, front=False, pulse=pulse)
        # Event horizon with a thin photon ring.
        p.setPen(QPen(_c("#F4EDFF", 235 * pulse), 1.6))
        p.setBrush(QColor("#000000"))
        p.drawPath(hole_path(HOLE, HOLE_R, b, breath))
        self._disk(p, t, front=True, pulse=pulse)

    def _title(self, p: QPainter, t: float) -> None:
        th = self.theme
        top = H * 0.62
        rise = min(1.0, t / 0.7)
        ease = 1 - (1 - rise) ** 3
        y = top + 16 * (1 - ease)
        p.setOpacity(ease)
        p.drawPixmap(QPointF(0, y), self._title_layer)
        # A shine sweeping across the letters every few seconds.
        sweep = (t % 3.6) / 3.6 * 1.8 - 0.4
        if 0 <= sweep <= 1:
            g = QLinearGradient(0, 0, W, 0)
            g.setColorAt(max(0.0, sweep - 0.06), _c("#FFFFFF", 0))
            g.setColorAt(sweep, _c("#FFFFFF", 200))
            g.setColorAt(min(1.0, sweep + 0.06), _c("#FFFFFF", 0))
            p.setFont(self._title_font())
            p.setPen(QPen(g, 1))
            p.drawText(QRectF(0, y + 10, W, 64), Qt.AlignmentFlag.AlignCenter, TITLE)
        p.setOpacity(1.0)
        _ = th

    def _hud(self, p: QPainter, t: float) -> None:
        th = self.theme
        p.setPen(QPen(_c(th.color("accent_light"), 150), 1.4))
        m, L = 16, 20
        for x, y, sx, sy in (
            (m, m, 1, 1),
            (W - m, m, -1, 1),
            (m, H - m, 1, -1),
            (W - m, H - m, -1, -1),
        ):
            p.drawLine(QPointF(x, y), QPointF(x + sx * L, y))
            p.drawLine(QPointF(x, y), QPointF(x, y + sy * L))
        p.setFont(QFont(th.mono_font, 8))
        p.setPen(_c(th.color("muted"), 220))
        cursor = "_" if int(t * 2) % 2 == 0 else " "
        p.drawText(
            QRectF(m + 10, m + 6, 300, 16),
            Qt.AlignmentFlag.AlignLeft,
            ("VOICE LINK // ONLINE" if self.step >= self.steps else "VOICE LINK // STARTING")
            + cursor,
        )
        p.drawText(
            QRectF(W - m - 310, m + 6, 300, 16), Qt.AlignmentFlag.AlignRight, f"v{self.version}"
        )
        from dudecmd import REFERRAL_CODE

        p.setPen(_c(th.color("accent_light"), 200))
        p.drawText(
            QRectF(W - m - 310, m + 22, 300, 16),
            Qt.AlignmentFlag.AlignRight,
            f"REFERRAL // {REFERRAL_CODE}",
        )

    def _progress(self, p: QPainter, t: float) -> None:
        th = self.theme
        m = 40
        y = H - 46
        width = W - 2 * m
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_c(th.color("border"), 200))
        p.drawRoundedRect(QRectF(m, y, width, 3), 1.5, 1.5)
        done = max(0.03, self._shown) * width
        g = QLinearGradient(m, 0, m + done, 0)
        g.setColorAt(0, QColor(th.color("accent_deep")))
        g.setColorAt(1, QColor(th.color("accent_light")))
        p.setBrush(g)
        p.drawRoundedRect(QRectF(m, y, done, 3), 1.5, 1.5)
        head = QRadialGradient(QPointF(m + done, y + 1.5), 14)
        pulse = 0.7 + 0.3 * math.sin(t * 5)
        head.setColorAt(0, _c(th.color("accent_light"), 230 * pulse))
        head.setColorAt(1, _c(th.color("accent_light"), 0))
        p.setBrush(head)
        p.drawEllipse(QPointF(m + done, y + 1.5), 14, 14)
        p.setFont(QFont(th.font, 9))
        p.setPen(QColor(th.color("text")))
        p.drawText(QRectF(m, y + 10, width, 18), Qt.AlignmentFlag.AlignLeft, self.message)
        p.setPen(QColor(th.color("muted")))
        p.drawText(
            QRectF(m, y + 10, width, 18), Qt.AlignmentFlag.AlignRight, "Created by Existent_0"
        )
