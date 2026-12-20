"""The app icon: the black hole from the loading screen.

A black event horizon with a thin bright photon ring, light bent over its top, and a
tilted accretion disk whose back half passes behind the hole and front half in front,
the same as on the splash screen. The tile version
is the window, taskbar, shortcut and installer icon; the tray version drops the tile and
colors the disk by state.
"""

from __future__ import annotations

import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)

DISK = "#C9A8FF"  # the accretion disk's color in the app icon
BARS = DISK  # kept for callers that pass a state color
TILE = "#09070E"
GLOW = "#8A5CE0"
LIGHT = "#F1E6FF"
HOLE_R = 46
TILT = -8  # degrees, as on the splash screen


def _color(hex_: str, alpha: float = 1.0) -> QColor:
    c = QColor(hex_)
    c.setAlphaF(max(0.0, min(1.0, alpha)))
    return c


def _disk(p: QPainter, c: QPointF, s: float, color: str, front: bool, small: bool) -> None:
    """Half the accretion disk: the back (top) half or the front (bottom) half."""
    p.save()
    p.translate(c)
    p.rotate(TILT)
    start = 180 * 16 if front else 0
    bands = ((1.30, 1.0, 7.0), (1.65, 0.7, 5.0), (2.05, 0.38, 4.0))
    if small:
        bands = ((1.35, 1.0, 9.0), (1.9, 0.55, 7.0))
    for grow, alpha, width in bands:
        rx = HOLE_R * grow * s
        ry = rx * 0.2
        grad = QLinearGradient(QPointF(-rx, 0), QPointF(rx, 0))
        for pos, f in ((0.0, 0.25), (0.5, 1.0), (1.0, 0.25)):
            grad.setColorAt(pos, _color(LIGHT if grow < 1.5 else color, alpha * f))
        pen = QPen(grad, width * s)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(-rx, -ry, 2 * rx, 2 * ry), start, 180 * 16)
    p.restore()


SWELL = 0.12  # how far the hole swells at its fullest breath


def breath_amount(breath: float) -> float:
    """0 at the start and end of a breath, 1 at its fullest: an unhurried swell."""
    return math.sin(math.pi * (breath % 1.0)) ** 2


def hole_path(c: QPointF, r: float, b: float, breath: float, swell: float = SWELL) -> QPainterPath:
    """The event horizon: a circle that swells by `swell` at the fullest breath (b = 1)
    and settles back. `breath` is kept for callers; the shape doesn't depend on it."""
    path = QPainterPath()
    k = r * (1 + swell * max(0.0, b))
    path.addEllipse(c, k, k)
    return path


# The app and taskbar icons draw the hole this much larger than the design, so it fills its
# square like other apps' icons do (the disk runs to the tile's edges). The tray icon has
# no tile to fill, so its own zoom just lets the disk's tips reach the edge. The menu logo
# keeps 1.0.
ICON_ZOOM = 1.85
SMALL_ZOOM = 2.1  # taskbar and title-bar sizes: the hole fills more of the tile
# The tile fills its square but for a hair, like other apps' icons in the taskbar.
TILE_M = 3
TILE_R = 48
TRAY_ZOOM = 1.6

# Matter falling in on hover: how many streaks, how long one takes from the edge of the
# tile to the hole, and how many times it goes round on the way.
INFALL = 16
INFALL_S = 4.5
INFALL_TURNS = 1.4
SQUASH = 0.42  # they fall in the disk's plane, seen from just above it


def _infall(p: QPainter, c: QPointF, s: float, hr: float, t: float, amount: float, back: bool):
    """Streaks of light spiraling into the hole, faster as they near it. `back` draws
    the ones behind the hole (above it in the disk's plane), else the ones in front."""
    p.save()
    p.translate(c)
    p.rotate(TILT)
    far, near = 122.0, hr * 1.02
    for i in range(INFALL):
        start = (i * 2.39996) % (2 * math.pi)  # spread round evenly, never in step
        u0 = (t / INFALL_S + i / INFALL) % 1.0  # how far in, 0 at the edge, 1 gone
        trail = []
        for k in range(7):  # the streak: its head and a fading tail behind it
            u = u0 - k * 0.022
            if u < 0:
                break
            r = near + (far - near) * (1 - u) ** 1.6
            a = start + 2 * math.pi * INFALL_TURNS * u**1.8
            trail.append((u, QPointF(r * math.cos(a) * s, r * math.sin(a) * s * SQUASH)))
        if len(trail) < 2 or (trail[0][1].y() < 0) != back:
            continue
        fade = min(1.0, u0 / 0.25) * min(1.0, (1 - u0) / 0.12)  # in from nothing, out at the hole
        edge = hr * 1.06 * s  # it vanishes at the horizon: never drawn across the hole
        for k in range(len(trail) - 1):
            (u, a_pt), (_u, b_pt) = trail[k], trail[k + 1]
            if math.hypot(a_pt.x(), a_pt.y()) < edge or math.hypot(b_pt.x(), b_pt.y()) < edge:
                continue
            tail = 1 - k / (len(trail) - 1)
            color = LIGHT if u > 0.6 else DISK
            pen = QPen(_color(color, 0.9 * fade * tail * amount), (1.2 + 2.2 * u * tail) * s)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawLine(a_pt, b_pt)
    p.restore()


def _tile_rect(s: float) -> QRectF:
    return QRectF(TILE_M * s, TILE_M * s, (256 - 2 * TILE_M) * s, (256 - 2 * TILE_M) * s)


def paint_icon(
    p: QPainter,
    size: float,
    *,
    tile: bool = True,
    bars: str = DISK,
    lit: float = 0.0,
    breath: float | None = None,
    hole: float = 1.0,
    infall: float | None = None,
    zoom: float = 1.0,
    swell: float = SWELL,
    amount: float | None = None,
) -> None:
    """Draw on a size x size canvas (256-unit design, scaled). `bars`: the disk color.

    For the menu button's hover: `lit` (0..1) brightens the glow; `breath` (breaths so far:
    the fraction is how far into this one) makes the hole itself breathe instead: it
    swells, round, then settles back. The glow stays still.
    `hole` draws the hole and its glow larger (1.0 is the app icon) without the disk.
    `infall` (seconds) draws streaks of light spiraling in, as strong as `lit`.
    `zoom` draws everything but the tile larger, kept inside it.
    `amount` (0..1) sets how full the breath is directly, in place of `breath` (the menu
    logo works out its own breath and settling).
    """
    if amount is not None:
        b = amount
    else:
        b = 0.0 if breath is None else breath_amount(breath) * lit
    hr = HOLE_R * hole
    grown = hr * (1 + swell * b)  # the hole as big as it is right now
    s = size / 256.0
    small = size <= 24  # fewer, bolder strokes so it still reads at taskbar size
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    c = QPointF(128 * s, 128 * s)
    p.setPen(Qt.PenStyle.NoPen)
    if tile:
        p.setBrush(QColor(TILE))
        p.drawRoundedRect(_tile_rect(s), TILE_R * s, TILE_R * s)
        haze = QRadialGradient(c, 118 * s)
        haze.setColorAt(0.0, _color("#5B2E9E", 0.6))
        haze.setColorAt(0.5, _color("#3A1C6B", 0.3))
        haze.setColorAt(1.0, _color(TILE, 0.0))
        p.setBrush(haze)
        p.drawRoundedRect(_tile_rect(s), TILE_R * s, TILE_R * s)

    # Everything else stays inside the tile, at its zoom.
    p.save()
    if tile:
        clip = QPainterPath()
        clip.addRoundedRect(_tile_rect(s), TILE_R * s, TILE_R * s)
        p.setClipPath(clip)
    s *= zoom
    # Glow around the hole.
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    gr = (hr + grown) / 2 * 2.2 * s  # the glow grows half as much, so it never fills the tile
    glow = QRadialGradient(c, gr)
    glow.setColorAt(0.35, _color(GLOW, 0.7 + 0.3 * lit))
    glow.setColorAt(1.0, _color(GLOW, 0.0))
    p.setBrush(glow)
    p.drawEllipse(c, gr, gr)
    p.restore()

    ds = s * grown / hr  # the disk grows with the hole, so the hole never swallows it
    _disk(p, c, ds, bars, front=False, small=small)
    if infall is not None and lit > 0:
        _infall(p, c, s, grown, infall, lit, back=True)
    # Event horizon with its photon ring.
    p.setPen(QPen(_color(LIGHT, 0.95), (4 if small else 2.6) * s))
    p.setBrush(QColor("#000000"))
    p.drawPath(hole_path(c, hr * s, b, breath or 0.0, swell))
    _disk(p, c, ds, bars, front=True, small=small)
    if infall is not None and lit > 0:
        _infall(p, c, s, grown, infall, lit, back=False)
    p.restore()


def icon_pixmap(
    size: int,
    *,
    tile: bool = True,
    bars: str = DISK,
    lit: float = 0.0,
    breath: float | None = None,
    hole: float = 1.0,
    infall: float | None = None,
    zoom: float | None = None,
    swell: float = SWELL,
) -> QPixmap:
    if zoom is None:
        zoom = SMALL_ZOOM if size <= 48 else ICON_ZOOM
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    paint_icon(
        p,
        size,
        tile=tile,
        bars=bars,
        lit=lit,
        breath=breath,
        hole=hole,
        infall=infall,
        zoom=zoom,
        swell=swell,
    )
    p.end()
    return pm


def nova_pixmap(size: int) -> QPixmap:
    """NOVA's app icon: a still of the living logo (ui/nova_core.py) on a dark tile, caught
    mid-feed. Small sizes drop the streaks, which only blur at that size."""
    from dudecmd.ui.nova_core import NovaCore

    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size / 256.0
    path = QPainterPath()
    path.addRoundedRect(_tile_rect(s), TILE_R * s, TILE_R * s)
    p.fillPath(path, QColor("#07060B"))
    p.setClipPath(path)
    core = NovaCore(particles=70 if size >= 64 else 0, ejecta=0, seed=5).seek(0.5)
    c = QPointF(size / 2, size / 2)
    core.paint(p, c, size * (0.15 if size >= 48 else 0.2), size * 0.7)
    p.end()
    return pm


def app_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 20, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(nova_pixmap(size))
    return icon


@lru_cache(maxsize=16)  # a handful of state colors, drawn once each
def tray_icon(bars: str) -> QIcon:
    icon = QIcon()
    for size in (16, 20, 24, 32, 64):
        icon.addPixmap(icon_pixmap(size, tile=False, bars=bars, zoom=TRAY_ZOOM))
    return icon
