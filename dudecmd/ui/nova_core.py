"""NOVA's mark, alive: a black hole that feeds, swells, collapses and goes nova, again and again.

One cycle (CYCLE_S seconds):

1. Feed. Streams of matter spiral in from all round, faster and brighter as they near the
   hole, and vanish at its edge. The hole grows with what it takes in, and the infall gets
   heavier as it grows.
2. Collapse. The hole caves in on itself, down to a point, dragging the disk and every
   last streak in with it. The core gets brighter as it shrinks.
3. Nova. A flash, diffraction spikes, a shockwave ring, and the swallowed matter thrown back
   out.
4. Rebirth. The hole re-forms from the point, overshoots a little and settles, and the
   feeding starts again.

Smoothness: every frame comes from the clock (seconds), never a frame count. Particles are
fixed at the start; where each one is comes from its own seed and the clock. The only state
is two clocks (cycle time, and the feed clock, which runs faster while the hole feeds
harder), so a late frame never slows or jumps the motion. Light is added with
CompositionMode_Plus, so overlapping streaks glow instead of piling up as flat paint.

`NovaCore.paint` draws into any rectangle at any size: the 64 px logo in the top bar, the
splash screen, or a still for the app icon.
"""

from __future__ import annotations

import math
import random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPen, QRadialGradient

CYCLE_S = 10.0
FEED_END = 0.60  # parts of a cycle: feed until here
COLLAPSE_END = 0.70  # then collapse; the nova goes off here
NOVA_END = 0.78  # the point stays small until here, then the hole re-forms
TILT = -14.0  # degrees: the disk's tilt on screen
SQUASH = 0.34  # the disk seen from just above its plane
BIG = 1.6  # hole size at the end of feeding, against its resting size
POINT = 0.12  # hole size at the bottom of the collapse
REST_HEAT = 0.55  # how brightly the rings glow at rest
REST_SCALE = 1.3  # the hole at rest, a little larger than mid-cycle, so it fills its tile

HOT = "#F7F2FF"
LAVENDER = "#C9A8FF"
VIOLET = "#9B6CF0"
BLUE = "#9CC4FF"
EMBER = "#FFC08A"
SHOCK = "#D8C6FF"


def _c(hex_: str, alpha: float) -> QColor:
    c = QColor(hex_)
    c.setAlphaF(max(0.0, min(1.0, alpha)))
    return c


def _smooth(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def _out_back(x: float, k: float = 1.4) -> float:
    """Ease out past the end a little, then settle on it."""
    x -= 1
    return 1 + (k + 1) * x**3 + k * x**2


def hole_scale(u: float) -> float:
    """The hole's size (1 = resting) at cycle phase `u` (0..1)."""
    if u < FEED_END:
        return 1 + (BIG - 1) * _smooth(u / FEED_END)
    if u < COLLAPSE_END:
        x = (u - FEED_END) / (COLLAPSE_END - FEED_END)
        return BIG - (BIG - POINT) * x**2.6  # slow at first, then caves in
    if u < NOVA_END:
        return POINT
    return POINT + (1 - POINT) * _out_back((u - NOVA_END) / (1 - NOVA_END))


def feed_speed(u: float) -> float:
    """How fast matter falls in: heavier as the hole grows, a rush in the collapse."""
    if u < FEED_END:
        return 0.75 + 0.9 * (u / FEED_END)
    if u < COLLAPSE_END:
        return 3.2
    if u < NOVA_END:
        return 1.0
    return 0.7


def feed_amount(u: float) -> float:
    """How much infall shows (0..1): gone after the nova, back as the hole re-forms."""
    if u < FEED_END:
        return 0.6 + 0.4 * (u / FEED_END)
    if u < COLLAPSE_END:
        return 1.0
    if u < NOVA_END:
        return max(0.0, 1 - (u - COLLAPSE_END) / (NOVA_END - COLLAPSE_END) * 3)
    return 0.6 * _smooth((u - NOVA_END) / (1 - NOVA_END) * 1.6 - 0.4)


def reach(u: float) -> float:
    """How far out the infall starts: the whole field is pulled in during the collapse."""
    if FEED_END <= u < COLLAPSE_END:
        return 1 - 0.55 * (u - FEED_END) / (COLLAPSE_END - FEED_END)
    return 1.0


def since_nova(u: float) -> float | None:
    """Seconds since the nova went off, or None before it."""
    if u < COLLAPSE_END:
        return None
    return (u - COLLAPSE_END) * CYCLE_S


class NovaCore:
    """The black hole's clocks and particles. Call `advance(dt)` each frame, then `paint`."""

    def __init__(self, particles: int = 220, ejecta: int = 72, seed: int = 7) -> None:
        rng = random.Random(seed)
        palette = (LAVENDER,) * 5 + (HOT,) * 3 + (BLUE,) * 2 + (EMBER,) * 2
        self.particles = [
            (
                rng.uniform(0, math.tau),  # where round the hole it starts
                rng.uniform(1.4, 3.0),  # seconds from the edge of the field to the hole
                rng.random(),  # how far in it starts
                rng.uniform(0.9, 1.9),  # turns on the way in
                rng.uniform(0.6, 1.4),  # width
                rng.choice(palette),
                rng.uniform(0.55, 1.0),  # how far out it starts, against the field
            )
            for _ in range(particles)
        ]
        self.ejecta = [
            (
                rng.uniform(0, math.tau),
                rng.uniform(0.45, 1.0),  # speed, against the field
                rng.uniform(0.7, 1.5),
                rng.choice((HOT, HOT, BLUE, LAVENDER)),
            )
            for _ in range(ejecta)
        ]
        self.t = 0.0  # seconds
        self.feed = 0.0  # the feed clock: seconds of infall, run at feed_speed

    def advance(self, dt: float) -> None:
        dt = max(0.0, min(0.1, dt))  # a long stall pauses the motion, never jumps it
        self.feed += dt * feed_speed(self.phase())
        self.t += dt

    def seek(self, phase: float) -> NovaCore:
        """Jump to a point in the cycle (for a still), running the feed clock up to it."""
        target = phase * CYCLE_S
        self.t = self.feed = 0.0
        while self.t + 1 / 60 < target:
            self.advance(1 / 60)
        return self

    @property
    def cycle_s(self) -> float:
        return CYCLE_S

    def rest_at(self, t: float) -> None:
        """Stop the cycle clock at `t` seconds (a cycle's start), keeping the infall where
        it is, so the still frame and the next start match."""
        self.t = t

    def phase(self) -> float:
        return (self.t / CYCLE_S) % 1.0

    # -- drawing --
    def paint(
        self,
        p: QPainter,
        center: QPointF,
        radius: float,
        field: float,
        lit: float = 1.0,
        still: bool = False,
        calm: float = 0.0,
    ) -> None:
        """Draw at `center`, `radius` being the hole's resting radius and `field` how far
        out the infall starts. `lit` dims everything but the hole (0..1).

        `calm` (0..1) blends toward the resting pose: the hole at its resting size inside
        its glowing rings, no comets, no flash. 1 is fully at rest, whatever the cycle is
        doing, so easing it up is how the logo settles. `still` is the same as calm=1."""
        calm = 1.0 if still else max(0.0, min(1.0, calm))
        u = self.phase()
        r = radius * (hole_scale(u) * (1 - calm) + REST_SCALE * calm)
        tn = None if calm >= 1.0 else since_nova(u)
        charge = 0.0  # the core brightening as it collapses
        if FEED_END <= u < COLLAPSE_END:
            charge = ((u - FEED_END) / (COLLAPSE_END - FEED_END)) ** 3 * (1 - calm)
        fa = feed_amount(u) * (1 - calm) + REST_HEAT * calm
        w = max(0.6, radius / 22)  # line widths follow the size

        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        self._glow(p, center, radius, r, fa, lit, charge)
        streaks = [] if calm >= 1.0 else self._streaks(center, radius, r, field, u, w)
        lit_streaks = lit * (1 - calm)
        for s in streaks:
            if s[0]:
                self._draw_streak(p, s, lit_streaks)
        self._disk(p, center, r, fa, lit, front=False, w=w)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        self._hole(p, center, r, charge, lit, w)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        self._disk(p, center, r, fa, lit, front=True, w=w)
        for s in streaks:
            if not s[0]:
                self._draw_streak(p, s, lit_streaks)
        if tn is not None:
            self._nova(p, center, radius, field, tn, lit * (1 - calm), w)
        p.restore()

    def _glow(self, p, c, radius, r, fa, lit, charge) -> None:
        strength = (0.35 + 0.35 * fa) * lit
        g = QRadialGradient(c, max(r, radius * 0.6) * 3.6)
        g.setColorAt(0.0, _c(VIOLET, 0.55 * strength))
        g.setColorAt(0.35, _c(VIOLET, 0.22 * strength))
        g.setColorAt(1.0, _c(VIOLET, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawEllipse(c, max(r, radius * 0.6) * 3.6, max(r, radius * 0.6) * 3.6)

    def _streaks(self, c, radius, r, field, u, w) -> list:
        amount = feed_amount(u)
        if amount <= 0.01:
            return []
        out = []
        far_all = field * reach(u)
        cos_t, sin_t = math.cos(math.radians(TILT)), math.sin(math.radians(TILT))

        def at(theta0: float, turns: float, far: float, a: float) -> tuple[float, float, float]:
            rr = r * 1.02 + (far - r) * (1 - a) ** 1.7
            th = theta0 + math.tau * turns * a**1.9
            # Far out it falls from every side; near the hole it flattens into the disk.
            flat = SQUASH + (0.92 - SQUASH) * (1 - a) ** 1.4
            x, y = rr * math.cos(th), rr * math.sin(th) * flat
            return c.x() + x * cos_t - y * sin_t, c.y() + x * sin_t + y * cos_t, th

        for theta0, life, start, turns, width, color, out_k in self.particles:
            a = (self.feed / life + start) % 1.0
            far = max(r * 1.5, far_all * out_k)
            hx, hy, th = at(theta0, turns, far, a)
            tail = 0.05 + 0.12 * a**2  # comets stretch as they whip in
            mx, my, _ = at(theta0, turns, far, max(0.0, a - tail * 0.35))
            tx, ty, _ = at(theta0, turns, far, max(0.0, a - tail))
            near = a**2
            fade = min(1.0, a / 0.12) * min(
                1.0, (1 - a) / 0.06
            )  # in from the dark, out at the edge
            alpha = amount * fade * (0.22 + 0.5 * near)
            hot = HOT if a > 0.9 else color  # white-hot right at the edge
            back = math.sin(th) < 0 and a > 0.55  # only near ones can pass behind the hole
            width_px = max(1.0, w * width * (0.65 + 0.7 * near))
            if radius < 16:  # the small logo: fewer, bolder streaks so they still read
                alpha = min(1.0, alpha * 1.7)
            out.append(
                (back, QPointF(tx, ty), QPointF(mx, my), QPointF(hx, hy), hot, alpha, width_px)
            )
        return out

    @staticmethod
    def _draw_streak(p, s, lit) -> None:
        """A comet: a bright head, and a tail that thins and fades to nothing behind it.
        The tail is two pieces along the path, so it follows the curve as it whips in."""
        _, tail, mid, head, color, alpha, width = s
        a = alpha * lit
        if a < 0.01:
            return
        far = QLinearGradient(tail, mid)  # the faint end of the tail
        far.setColorAt(0.0, _c(color, 0.0))
        far.setColorAt(1.0, _c(color, 0.35 * a))
        pen = QPen(QBrush(far), width * 0.55)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        p.setPen(pen)
        p.drawLine(tail, mid)
        near = QLinearGradient(mid, head)  # brightening toward the head
        near.setColorAt(0.0, _c(color, 0.35 * a))
        near.setColorAt(1.0, _c(color, a))
        pen = QPen(QBrush(near), width * 0.85)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawLine(mid, head)
        dot = QPen(_c(HOT, min(1.0, a * 1.1)), width * 1.5)  # the head itself, hot
        dot.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(dot)
        p.drawPoint(head)

    def _disk(self, p, c, r, fa, lit, front: bool, w: float) -> None:
        heat = (0.45 + 0.55 * fa) * lit
        if heat <= 0.01 or r < 0.5:
            return
        p.save()
        p.translate(c)
        p.rotate(TILT)
        start = 180 * 16 if front else 0
        bands = 12  # close and wide enough to overlap: one glowing band, not rings
        for k in range(bands):
            v = k / (bands - 1)
            rx = r * (1.3 + 1.5 * v)
            ry = rx * SQUASH
            color = HOT if v < 0.2 else (LAVENDER if v < 0.6 else VIOLET)
            alpha = heat * (0.5 - 0.44 * v)
            pen = QPen(_c(color, alpha), max(w, r * 0.2 * (1 - 0.45 * v)))
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(QRectF(-rx, -ry, 2 * rx, 2 * ry), start, 180 * 16)
        p.restore()

    def _hole(self, p, c, r, charge, lit, w) -> None:
        if r < 0.3:
            return
        shade = QRadialGradient(c, r * 1.25)  # a soft dark rim, the light bent away
        shade.setColorAt(0.78, QColor(0, 0, 0, 255))
        shade.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(shade)
        p.drawEllipse(c, r * 1.25, r * 1.25)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        ring = QPen(_c(HOT, (0.55 + 0.45 * charge) * max(0.4, lit)), w * (1.2 + 1.6 * charge))
        p.setPen(ring)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, r, r)
        if charge > 0:
            core = QRadialGradient(c, r * 2.6)
            core.setColorAt(0.0, _c(HOT, 0.9 * charge))
            core.setColorAt(0.4, _c(LAVENDER, 0.35 * charge))
            core.setColorAt(1.0, _c(LAVENDER, 0.0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(core)
            p.drawEllipse(c, r * 2.6, r * 2.6)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

    def _nova(self, p, c, radius, field, tn, lit, w) -> None:
        flash = math.exp(-tn * 3.0) * min(1.0, tn / 0.04) * lit
        # The flash: a white core and a wide violet bloom.
        if flash > 0.005:
            bloom = QRadialGradient(c, radius * 9)
            bloom.setColorAt(0.0, _c(HOT, flash))
            bloom.setColorAt(0.12, _c(HOT, 0.7 * flash))
            bloom.setColorAt(0.35, _c(VIOLET, 0.35 * flash))
            bloom.setColorAt(1.0, _c(VIOLET, 0.0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bloom)
            p.drawEllipse(c, radius * 9, radius * 9)
            self._spikes(p, c, radius, flash, w)
        # The shockwave: a ring in the disk's plane and a fainter round one.
        if tn < 3.0:
            grow = 1 - math.exp(-tn * 1.5)
            fade = math.exp(-tn * 1.25) * lit
            sr = radius * 0.4 + field * 0.95 * grow
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.save()
            p.translate(c)
            p.rotate(TILT)
            p.setPen(QPen(_c(SHOCK, 0.85 * fade), w * (2.6 - 1.4 * grow)))
            p.drawEllipse(QPointF(0, 0), sr, sr * SQUASH * 1.25)
            p.restore()
            p.setPen(QPen(_c(LAVENDER, 0.35 * fade), w * 1.2))
            p.drawEllipse(c, sr * 0.7, sr * 0.7)
        # Ejecta: what it swallowed, thrown back out.
        if tn < 3.2:
            grow = 1 - math.exp(-tn * 1.9)
            fade = math.exp(-tn * 1.05) * lit
            for phi, speed, width, color in self.ejecta:
                d = radius * 0.3 + field * 1.05 * speed * grow
                tail = d - radius * (0.4 + 4.0 * math.exp(-tn * 2.2)) * speed
                dx, dy = math.cos(phi), math.sin(phi) * 0.8
                t0 = QPointF(c.x() + dx * max(0.0, tail), c.y() + dy * max(0.0, tail))
                head = QPointF(c.x() + dx * d, c.y() + dy * d)
                self._draw_streak(
                    p,
                    (
                        False,
                        t0,
                        (t0 + head) / 2,
                        head,
                        color,
                        fade * (0.5 + 0.5 * speed),
                        w * width * 1.2,
                    ),
                    1.0,
                )

    @staticmethod
    def _spikes(p, c, radius, flash, w) -> None:
        """Diffraction spikes: four long and four short, the star's flare."""
        for angle, length, width in (
            (0, 7.5, 1.6), (90, 7.5, 1.6), (180, 7.5, 1.6), (270, 7.5, 1.6),
            (45, 3.2, 1.0), (135, 3.2, 1.0), (225, 3.2, 1.0), (315, 3.2, 1.0),
        ):  # fmt: skip
            p.save()
            p.translate(c)
            p.rotate(angle + TILT * 0.5)
            L = radius * length * (0.6 + 0.4 * flash)
            pen = QPen(_c(HOT, flash), w * width * 1.4)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            # fade along the spike: draw it as a few segments, dimmer outward
            steps = 6
            for k in range(steps):
                a0, a1 = k / steps, (k + 1) / steps
                pen.setColor(_c(HOT, flash * (1 - a0) ** 1.6))
                pen.setWidthF(w * width * 1.4 * (1 - 0.7 * a0))
                p.setPen(pen)
                p.drawLine(QPointF(L * a0, 0), QPointF(L * a1, 0))
            p.restore()
