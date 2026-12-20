"""The logo in the top bar, which is also the menu button.

On hover the logo lights up, streaks of light spiral into the hole, and the black hole
breathes, slowly: it swells, staying round, holds, then settles back, until the pointer
leaves. It stays alive while its menu is open. When the pointer leaves, the swell eases
back from wherever it is. With Reduce Motion on, only the glow changes. The hole is drawn a
bit larger here than in the app icon.

It paints itself straight onto the button in logical coordinates, so nothing is rounded to
whole pixels and nothing is rescaled at 125% or 150% scaling. Every value comes from the
time since the hover began, never from a frame count, so a late frame doesn't slow it.
Set DUDECMD_FRAME_STATS=1 to log how evenly the frames land and how long each takes.
"""

from __future__ import annotations

import logging
import math
import os
import time
from collections.abc import Callable

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QToolButton

log = logging.getLogger(__name__)

EASE_S = 0.25  # how long the light takes to come up or go down
SETTLE_S = 0.9  # how long it takes to melt back into the calm pose
WAKE_AFTER_S = 0.35  # how long the pointer must stay before the cycle fades in
WAKE_S = 0.6  # how long the cycle takes to fade in
SETTLE_FROM = 0.86  # the opening cycle settles here: after the nova, once the star has re-formed
CYCLE_S = 13.5  # one breath, from still to its fullest and back
INFALL_PACE = 6.0 / 9.0  # the swirls keep their own speed, whatever the breath does
HOLE = 1.12  # the hole's size against the app icon's
SWELL = 0.5  # at its fullest breath the hole is half as big again

# The shape of one breath, as parts of CYCLE_S. They add up to 1; the rest is the pause.
INHALE = 0.40  # swells (ease in and out, cubic)
HOLD = 0.10  # stays full
EXHALE = 0.40  # settles (ease in and out, sine: a little softer than the swell)
REST = 1.0 - INHALE - HOLD - EXHALE  # stays still before the next one

MIN_HZ, MAX_HZ = 60, 120  # frame rate follows the screen, within these
EDGE, PAD_LEFT, PAD_RIGHT = 1, 3, 18  # #brandMenu's border and padding in style.qss


def _ease_cubic(x: float) -> float:
    return 4 * x**3 if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2


def _ease_sine(x: float) -> float:
    return -(math.cos(math.pi * x) - 1) / 2


def breath_curve(t: float) -> float:
    """How full the breath is (0..1) at `t` breaths: in, hold, out, rest."""
    t %= 1.0
    if t < INHALE:
        return _ease_cubic(t / INHALE)
    t -= INHALE
    if t < HOLD:
        return 1.0
    t -= HOLD
    if t < EXHALE:
        return 1.0 - _ease_sine(t / EXHALE)
    return 0.0


def inhale_phase(amount: float) -> float:
    """The point on the way in where the breath is this full, so a breath can pick up
    where an earlier one was settling back from, without a jump."""
    amount = max(0.0, min(1.0, amount))
    lo, hi = 0.0, INHALE
    for _ in range(30):
        mid = (lo + hi) / 2
        if breath_curve(mid) < amount:
            lo = mid
        else:
            hi = mid
    return hi


def frame_ms(refresh_hz: float) -> int:
    """One frame at the screen's refresh rate, kept between 60 and 120 a second."""
    hz = min(MAX_HZ, max(MIN_HZ, refresh_hz or MIN_HZ))
    return max(1, round(1000 / hz))


class FrameStats:
    """Debug only: frame intervals and paint times while the logo animates."""

    def __init__(self) -> None:
        self.gaps: list[float] = []
        self.paints: list[float] = []
        self._last = 0.0

    def frame(self, now: float) -> None:
        if self._last:
            self.gaps.append((now - self._last) * 1000)
        self._last = now

    def report(self) -> str:
        def line(name: str, xs: list[float]) -> str:
            if not xs:
                return f"{name}: none"
            s = sorted(xs)
            p95 = s[min(len(s) - 1, int(0.95 * len(s)))]
            return f"{name}: mean {sum(s) / len(s):.2f} p95 {p95:.2f} worst {s[-1]:.2f} ms"

        return f"{line('frames', self.gaps)}; {line('paint', self.paints)}"

    def reset(self) -> None:
        self.gaps.clear()
        self.paints.clear()
        self._last = 0.0


class LogoMenuButton(QToolButton):
    """NOVA: when the window first opens, the black hole runs its whole cycle once (feed,
    collapse, nova, rebirth: ui/nova_core.py), then eases into its calm pose: the hole at
    rest inside its glowing rings. Nothing redraws while it rests.

    A pointer passing over only brightens it a little. Kept there for a moment, the cycle
    fades in and plays for as long as the pointer stays (or the menu is open). When the
    pointer leaves, whatever it is doing melts back into the calm pose within a second, and
    the next time it wakes it starts from the beginning of a cycle. It pauses while the
    window is minimized. With Reduce Motion on it is always the calm pose."""

    def __init__(self, size: int, still: Callable[[], bool], parent=None) -> None:
        super().__init__(parent)
        from dudecmd.ui.nova_core import NovaCore

        self._size = size
        self._still = still  # Reduce Motion, checked when the logo is shown
        self._hover = False
        self._menu_open = False
        self._still_now = False
        self._lit = 0.0  # extra light under the pointer, 0..1
        self._calm = 1.0  # 1 = the resting pose (ui/nova_core.py, paint's calm)
        self._intro = False  # playing the one cycle it plays when the window first opens
        self._played = False
        self._held = 0.0  # seconds the pointer has stayed
        self._core = NovaCore(particles=64, ejecta=26, seed=3)
        self._last = 0.0
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self.stats = FrameStats() if os.environ.get("DUDECMD_FRAME_STATS") == "1" else None
        self.setIconSize(QSize(size, size))  # sizes the button; the logo is painted
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def setMenu(self, menu) -> None:  # noqa: N802 - Qt override
        super().setMenu(menu)
        if menu is not None:
            menu.aboutToShow.connect(lambda: self._set_menu_open(True))
            menu.aboutToHide.connect(lambda: self._set_menu_open(False))

    def _set_menu_open(self, on: bool) -> None:
        self._menu_open = on
        self._wake()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self._held = 0.0
        self._wake()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        super().leaveEvent(event)

    def _alive(self) -> bool:
        return self._hover or self._menu_open

    def _wake(self) -> None:
        if not self._still_now:
            self._start()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._still_now = self._still()
        if not self._still_now and not self._played:
            self._played = self._intro = True
            self._calm = 0.0
            self._start()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        super().hideEvent(event)

    def _start(self) -> None:
        if not self._timer.isActive():
            screen = self.screen()
            self._timer.setInterval(frame_ms(screen.refreshRate() if screen else 60))
            self._last = time.monotonic()
            if self.stats:
                self.stats.reset()
            self._timer.start()

    def _tick(self) -> None:
        now = time.monotonic()
        dt, self._last = now - self._last, now
        win = self.window()
        if win.isMinimized() or not win.isVisible():
            return  # paused: the clock carries on from here when it's back
        if self.stats:
            self.stats.frame(now)
        alive = self._alive()
        if alive:
            self._held += dt
        step = dt / EASE_S
        self._lit = min(1.0, self._lit + step) if alive else max(0.0, self._lit - step)
        playing = self._intro or (alive and self._held >= WAKE_AFTER_S)
        # Settling, the motion slows with the calm and comes to a stop, so it never seems
        # to speed up again on its way to rest.
        ease = 1.0 if playing else (1.0 - self._calm) ** 2
        self._core.advance(dt * ease)
        if self._intro and self._core.phase() >= SETTLE_FROM and self._core.t < self._core.cycle_s:
            # The nova is over and the star has re-formed: rest from here, before the
            # next cycle's feeding speeds up.
            self._intro = False
        playing = self._intro or (alive and self._held >= WAKE_AFTER_S)
        if playing:
            self._calm = max(0.0, self._calm - dt / WAKE_S)
        else:
            self._calm = min(1.0, self._calm + dt / SETTLE_S)
        self.update()
        if self._calm >= 1.0 and self._lit == 0.0 and not alive and not self._intro:
            self._timer.stop()
            # Rest at the start of a cycle, so the next wake begins with it feeding.
            cycle = self._core.cycle_s
            self._core.rest_at(math.ceil(self._core.t / cycle) * cycle)
            if self.stats:
                log.info("Logo animation: %s", self.stats.report())

    def is_animating(self) -> bool:
        return self._timer.isActive()

    # -- painting --
    def logo_rect(self) -> QRectF:
        """Where the logo sits: inside the button's edge and padding (style.qss,
        #brandMenu), left of the menu arrow, centered."""
        area = QRectF(self.rect()).adjusted(EDGE + PAD_LEFT, EDGE, -(EDGE + PAD_RIGHT), -EDGE)
        s = float(self._size)
        return QRectF(area.center().x() - s / 2, area.center().y() - s / 2, s, s)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        from PySide6.QtGui import QColor, QPainterPath

        t0 = time.perf_counter() if self.stats else 0.0
        super().paintEvent(event)  # the hover box and the menu arrow; there's no icon
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.logo_rect()
        tile = QPainterPath()
        tile.addRoundedRect(r, r.width() * 0.2, r.width() * 0.2)
        p.fillPath(tile, QColor("#07060B"))
        p.setClipPath(tile)
        lit = self._lit * self._lit * (3 - 2 * self._lit)
        calm = self._calm * self._calm * (3 - 2 * self._calm)  # eased in and out
        self._core.paint(
            p,
            r.center(),
            r.width() * 0.13,
            r.width() * 0.66,
            lit=0.8 + 0.2 * lit,
            still=self._still_now,
            calm=calm,
        )
        p.end()
        if self.stats and self._timer.isActive():
            self.stats.paints.append((time.perf_counter() - t0) * 1000)
