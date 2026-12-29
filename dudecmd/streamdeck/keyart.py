"""Macro Pad key pictures: a glyph for what the keybind does, a short caption under it,
and a badge for how (toggle, hold, step up, ...), in NOVA's colors.

assets/keyart/keys.txt says which picture goes with which keybind. The glyphs are Star
Citizen icons that Cloud Imperium Games licenses for community tools (assets/keyart/cig,
from its StarDeck plug-in, with its licence) where one fits, and NOVA's own (VOID
below) everywhere else. Sequences get a key with their name on it.

Pictures are drawn on request for the plug-in and kept, so each is only drawn once.
Drawing only uses QImage and QPainter, which work off the UI thread.
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass, replace
from pathlib import Path

log = logging.getLogger(__name__)

N = 288  # drawn at this size, then scaled down: keys show at 72 to 144 pixels
SIZE = 144

# -- glyphs NOVA draws itself (viewBox 0 0 100 100, white) ----------------------

_S = 'fill="none" stroke="#fff" stroke-width="9" stroke-linecap="round" stroke-linejoin="round"'
_CURVE = f'<path {_S} d="M24 80 C24 46 40 30 68 30"/><path {_S} d="M55 17 L69 30 L55 43"/>'
_PITCH = f'<path {_S} d="M18 78 C52 78 70 62 70 26"/><path {_S} d="M57 39 L70 25 L83 39"/>'
_ROLL = (
    f'<path {_S} d="M50 18 A32 32 0 1 1 18 50"/><path {_S} d="M7 61 L18 48 L30 60"/>'
    '<circle cx="50" cy="50" r="9" fill="#fff"/>'
)
_T = 'fill="none" stroke="#fff" stroke-linecap="round" stroke-linejoin="round"'
# filled faintly, outlined
_F = 'fill="#fff" fill-opacity=".3" stroke="#fff" stroke-linecap="round" stroke-linejoin="round"'
_SHIP = (
    f'<circle {_T} cx="50" cy="50" r="30" stroke-width="3" opacity=".45"/>'
    f'<path {_F} stroke-width="3.5" d="M50 32 L55 44 L66 54 V59 L55 56 L53 64 H47'
    ' L45 56 L34 59 V54 L45 44 Z"/>'
)
_FLAT = (
    f'<ellipse {_T} cx="50" cy="50" rx="32" ry="12" stroke-width="3" opacity=".45"/>'
    f'<path {_F} stroke-width="3" d="M50 44 L58 56 L50 53 L42 56 Z"/>'
)
_ARROW = f'<path {_S} d="M50 90 V12 M28 34 L50 12 L72 34"/>'
_HULL = (
    f'<path {_F} stroke-width="5" d="M50 26 L58 44 L74 58 V66 L58 62 L55 74 H45'
    ' L42 62 L26 66 V58 L42 44 Z"/>'
)
_SEAT_AT = (
    '<g transform="translate({x} {y})">'
    f'<path {_T} stroke-width="9" d="M26 8 L32 50 Q33 56 40 56 H68"/>'
    f'<path {_T} stroke-width="7" d="M50 56 V74 M36 76 H64"/></g>'
)
_ROVER = (
    f'<path {_F} stroke-width="5" d="M8 72 V58 Q8 52 14 52 H40 L50 40 H72 Q78 40 80 46'
    ' L90 58 V72 Z"/>'
    '<circle cx="28" cy="76" r="10" fill="#fff"/><circle cx="72" cy="76" r="10" fill="#fff"/>'
)
_STAND = (
    '<circle cx="50" cy="12" r="9" fill="#fff"/>'
    f'<path {_S} d="M50 26 V58 M32 44 L50 34 L68 44 M50 58 L38 90 M50 58 L62 90"/>'
)
_WALK = (
    '<circle cx="56" cy="12" r="9" fill="#fff"/>'
    f'<path {_S} d="M53 26 L47 54 M51 32 L61 46 M51 32 L40 44'
    ' M47 54 L60 70 L56 90 M47 54 L38 72 L26 84"/>'
)
VOID = {
    "boost": (
        '<path fill="#fff" d="M98 30 L98 70 L80 78 L80 22 Z"/>'
        '<path fill="#fff" d="M76 39 L76 61 C50 59 26 55 2 50 C26 45 50 41 76 39 Z"/>'
        '<path fill="#fff" d="M76 24 L76 35 C58 33 40 29 20 21 C40 22 58 23 76 24 Z"/>'
        '<path fill="#fff" d="M76 76 L76 65 C58 67 40 71 20 79 C40 78 58 77 76 76 Z"/>'
    ),
    "cone-wide": (
        '<path fill="#fff" fill-opacity=".28" stroke="#fff"'
        ' stroke-width="7" stroke-linejoin="round"'
        ' d="M50 84 L8 34 Q50 2 92 34 Z"/><circle cx="50" cy="84" r="8" fill="#fff"/>'
    ),
    "cone-narrow": (
        '<path fill="#fff" fill-opacity=".28" stroke="#fff"'
        ' stroke-width="7" stroke-linejoin="round"'
        ' d="M50 84 L36 14 Q50 6 64 14 Z"/><circle cx="50" cy="84" r="8" fill="#fff"/>'
    ),
    "yaw-right": _CURVE,
    "yaw-left": f'<g transform="translate(100 0) scale(-1 1)">{_CURVE}</g>',
    "pitch-up": _PITCH,
    "pitch-down": f'<g transform="translate(0 100) scale(1 -1)">{_PITCH}</g>',
    "roll-right": _ROLL,
    "roll-left": f'<g transform="translate(100 0) scale(-1 1)">{_ROLL}</g>',
    "camera": (
        f'<rect {_S} x="12" y="32" width="76" height="50"'
        f' rx="9"/><circle {_S} cx="50" cy="57" r="14"/>'
        '<rect fill="#fff" x="34" y="18" width="32" height="14" rx="4"/>'
    ),
    "stopwatch": (
        f'<circle {_S} cx="50" cy="56" r="32"/><path {_S} d="M50 56 L50 36"/>'
        '<rect fill="#fff" x="41" y="6" width="18" height="11" rx="3"/>'
    ),
    "wind": (
        f'<path {_S} d="M10 36 H60 C76 36 76 16 60 16"/><path'
        f' {_S} d="M10 56 H76 C92 56 92 80 76 80"/>'
        f'<path {_S} d="M10 76 H44"/>'
    ),
    "crosshair": (
        f'<circle {_S} cx="50" cy="50" r="26"/><path {_S}'
        ' d="M50 6 V22 M50 78 V94 M6 50 H22 M78 50 H94"/>'
        '<circle cx="50" cy="50" r="6" fill="#fff"/>'
    ),
    "pip": (
        f'<circle {_S} cx="66" cy="34" r="17"/><path {_S} d="M22 64 V92 M8 78 H36"/>'
        '<path fill="none" stroke="#fff" stroke-width="6"'
        ' stroke-dasharray="6 8" d="M34 66 L54 46"/>'
    ),
    "converge": f'<path {_S} d="M8 18 L84 50 L8 82"/><circle cx="84" cy="50" r="10" fill="#fff"/>',
    "arrows-v": f'<path {_S} d="M50 8 V92 M34 24 L50 8 L66 24 M34 76 L50 92 L66 76"/>',
    "arrows-h": f'<path {_S} d="M8 50 H92 M24 34 L8 50 L24 66 M76 34 L92 50 L76 66"/>',
    "cruise": (
        f'<path {_T} stroke-width="6" d="M18 68 A34 34 0 1 1 82 68"/>'
        f'<path {_T} stroke-width="3" d="M24 52 L30 54 M38 32'
        ' L42 37 M50 26 V32 M62 32 L58 37 M76 52 L70 54"/>'
        f'<path {_T} stroke-width="5" d="M50 66 L70 42"/><circle'
        ' cx="50" cy="66" r="6" fill="#fff"/>'
    ),
    "shield-front": _SHIP + f'<path {_T} stroke-width="9" d="M30.7 27.0 A30 30 0 0 1 69.3 27.0"/>',
    "shield-back": _SHIP + f'<path {_T} stroke-width="9" d="M69.3 73.0 A30 30 0 0 1 30.7 73.0"/>',
    "shield-left": _SHIP + f'<path {_T} stroke-width="9" d="M27.0 69.3 A30 30 0 0 1 27.0 30.7"/>',
    "shield-right": _SHIP + f'<path {_T} stroke-width="9" d="M73.0 30.7 A30 30 0 0 1 73.0 69.3"/>',
    "shield-top": _FLAT + f'<path {_T} stroke-width="8" d="M24 50 Q50 18 76 50"/>',
    "shield-bottom": _FLAT + f'<path {_T} stroke-width="8" d="M24 50 Q50 82 76 50"/>',
    "mobiglas": (
        f'<rect {_F} stroke-width="6" x="20" y="28" width="60" height="44" rx="10"/>'
        f'<path {_T} stroke-width="4" d="M32 42 H68 M32 54 H58"/>'
        f'<path {_T} stroke-width="4" d="M38 28 V18 M62 28 V18 M38 72 V82 M62 72 V82"/>'
    ),
    # A seat from the side, facing right: leave it to the right, or eject up out of it.
    "seat-exit": _SEAT_AT.format(x=-12, y=8) + f'<path {_S} d="M56 34 H94 M80 20 L94 34 L80 48"/>',
    "eject": _SEAT_AT.format(x=0, y=22) + f'<path {_S} d="M50 34 V4 M32 20 L50 4 L68 20"/>',
    # A screen with a pulse line: how the ship's parts are doing.
    "diagnostics": (
        f'<rect {_T} stroke-width="7" x="8" y="14" width="84" height="58" rx="9"/>'
        f'<path {_T} stroke-width="6" d="M18 46 H34 L42 28 L54 62 L62 42 H82"/>'
        f'<path {_T} stroke-width="7" d="M50 72 V86 M34 88 H66"/>'
    ),
    # A ring station on its spine, twin towers above and a small ring below, at an angle.
    "request-landing": (
        '<g transform="rotate(-28 50 50)">'
        f'<path {_T} stroke-width="5" d="M50 30 V96"/>'
        f'<ellipse {_T} stroke-width="7" cx="50" cy="50" rx="42" ry="14"/>'
        f'<ellipse {_T} stroke-width="5" cx="50" cy="82" rx="18" ry="6"/>'
        '<rect fill="#fff" x="37" y="1" width="9.5" height="28" rx="3.5"/>'
        '<rect fill="#fff" x="53.5" y="1" width="9.5" height="28" rx="3.5"/>'
        "</g>"
    ),
    # Power from one source split three ways.
    "resources": (
        '<path fill="#fff" d="M56 2 L32 40 H48 L42 62 L68 22 H52 Z"/>'
        f'<path {_T} stroke-width="6" d="M50 64 V72 M20 72 H80 M20 72 V82 M50 72 V82 M80 72 V82"/>'
        '<circle cx="20" cy="90" r="7" fill="#fff"/><circle cx="50" cy="90" r="7" fill="#fff"/>'
        '<circle cx="80" cy="90" r="7" fill="#fff"/>'
    ),
    # Plain arrows with a stem, for a direction on its own.
    "arrow-up": _ARROW,
    "arrow-down": f'<g transform="rotate(180 50 50)">{_ARROW}</g>',
    "arrow-left": f'<g transform="rotate(-90 50 50)">{_ARROW}</g>',
    "arrow-right": f'<g transform="rotate(90 50 50)">{_ARROW}</g>',
    # The ship from above (or from the side, for up and down) with where it moves.
    "ship-forward": f'<g transform="translate(0 22)">{_HULL}</g>'
    + f'<path {_S} d="M50 36 V6 M34 22 L50 6 L66 22"/>',
    "ship-back": f'<g transform="translate(0 -22)">{_HULL}</g>'
    + f'<path {_S} d="M50 64 V94 M34 78 L50 94 L66 78"/>',
    "ship-left": f'<g transform="translate(22 0)">{_HULL}</g>'
    + f'<path {_S} d="M36 50 H6 M22 34 L6 50 L22 66"/>',
    "ship-right": f'<g transform="translate(-22 0)">{_HULL}</g>'
    + f'<path {_S} d="M64 50 H94 M78 34 L94 50 L78 66"/>',
    # Up and down: the ship level, as on Shield Top and Bottom.
    "ship-up": f'<g transform="translate(0 30)">{_FLAT}</g>'
    + f'<path {_S} d="M50 58 V8 M34 24 L50 8 L66 24"/>',
    "ship-down": f'<g transform="translate(0 -30)">{_FLAT}</g>'
    + f'<path {_S} d="M50 42 V92 M34 76 L50 92 L66 76"/>',
    # A rover from the side, facing right.
    "drive": _ROVER + f'<path {_S} d="M24 14 H80 M66 2 L80 14 L66 26"/>',
    "reverse": _ROVER + f'<path {_S} d="M76 14 H20 M34 2 L20 14 L34 26"/>',
    # Someone on foot.
    "walk": _WALK,
    "sprint": (
        '<circle cx="64" cy="13" r="9" fill="#fff"/>'
        f'<path {_S} d="M60 26 L46 52 M58 32 L72 40 L76 30 M58 32 L44 38 L36 30'
        ' M46 52 L62 64 L56 86 M46 52 L32 66 L14 68"/>'
        f'<path {_T} stroke-width="6" opacity=".6" d="M4 30 H20 M8 46 H26 M4 62 H16"/>'
    ),
    "jump": (
        '<circle cx="50" cy="11" r="9" fill="#fff"/>'
        f'<path {_S} d="M50 24 V50 M50 30 L34 16 M50 30 L66 16'
        ' M50 50 L38 60 L44 74 M50 50 L62 60 L56 74"/>'
        f'<path {_T} stroke-width="6" opacity=".6" d="M20 94 H80"/>'
    ),
    "crouch": (
        '<circle cx="62" cy="34" r="9" fill="#fff"/>'
        f'<path {_S} d="M56 46 L42 66 M54 52 L68 64 M42 66 L62 74 L60 88 M42 66 L28 78 L40 88"/>'
        f'<path {_T} stroke-width="6" opacity=".6" d="M12 96 H88"/>'
    ),
    "prone": (
        '<circle cx="84" cy="58" r="9" fill="#fff"/>'
        f'<path {_S} d="M72 64 H34 L10 68 M64 64 L78 76"/>'
        f'<path {_T} stroke-width="6" opacity=".6" d="M4 84 H96"/>'
    ),
    "lean-left": f'<g transform="rotate(-20 50 92)">{_STAND}</g>',
    "lean-right": f'<g transform="rotate(20 50 92)">{_STAND}</g>',
    # Up and down from where you are (the line): not the same as forward and back.
    "rise": f'<path {_T} stroke-width="6" opacity=".6" d="M14 90 H86"/>'
    + f'<path {_S} d="M50 76 V10 M30 30 L50 10 L70 30"/>',
    "sink": f'<path {_T} stroke-width="6" opacity=".6" d="M14 10 H86"/>'
    + f'<path {_S} d="M50 24 V90 M30 70 L50 90 L70 70"/>',
    # Rings that turn on their own: aim that moves (gimbals), or that holds steady.
    "gimbal": (
        f'<circle {_T} stroke-width="7" cx="50" cy="50" r="40"/>'
        f'<ellipse {_T} stroke-width="6" cx="50" cy="50" rx="40" ry="15"'
        ' transform="rotate(-30 50 50)"/>'
        f'<ellipse {_T} stroke-width="4" opacity=".6" cx="50" cy="50" rx="15" ry="40"/>'
        '<circle cx="50" cy="50" r="9" fill="#fff"/>'
    ),
    # The brake warning light: ( ! )
    "brake": (
        f'<circle {_T} stroke-width="8" cx="50" cy="50" r="27"/>'
        f'<path {_T} stroke-width="8" d="M16 22 Q4 50 16 78 M84 22 Q96 50 84 78"/>'
        '<rect fill="#fff" x="45" y="31" width="10" height="24" rx="4"/>'
        '<circle cx="50" cy="66" r="5.5" fill="#fff"/>'
    ),
    # Seeing in the dark: an eye with a crescent moon.
    "night-vision": (
        f'<path {_T} stroke-width="7" d="M6 60 Q36 28 66 60 Q36 92 6 60 Z"/>'
        '<circle cx="36" cy="60" r="10" fill="#fff"/>'
        '<path fill="#fff" d="M78 6 A20 20 0 1 0 96 34 A15 15 0 1 1 78 6 Z"/>'
    ),
    # A torch and its beam.
    "flashlight": (
        '<g transform="rotate(-35 40 60)">'
        f'<rect {_F} stroke-width="6" x="10" y="50" width="40" height="20" rx="4"/>'
        f'<path {_F} stroke-width="6" d="M50 46 L62 40 V80 L50 74 Z"/></g>'
        f'<path {_T} stroke-width="6" d="M70 30 L90 18 M74 42 L96 40 M64 20 L72 4"/>'
    ),
    # Zero gravity: push off a surface, or let go of it and drift away.
    "push-off": (
        f'<path {_T} stroke-width="6" opacity=".6" d="M10 92 H90"/>'
        f'<path {_S} d="M50 80 V10 M32 28 L50 10 L68 28"/>'
        f'<path {_T} stroke-width="6" d="M30 84 L22 74 M70 84 L78 74"/>'
    ),
    "let-go": (
        f'<path {_T} stroke-width="6" opacity=".6" d="M10 10 V90"/>'
        f'<path {_T} stroke-width="9" stroke-dasharray="10 12" d="M28 50 H82"/>'
        f'<path {_S} d="M74 34 L90 50 L74 66"/>'
    ),
    # -- where the game's licensed icons have nothing for the action ------------------------
    # A cockpit screen with buttons down both sides.
    "mfd": (
        f'<rect {_F} stroke-width="6" x="22" y="14" width="56" height="72" rx="8"/>'
        f'<path {_T} stroke-width="7" d="M6 32 H12 M6 50 H12 M6 68 H12'
        ' M88 32 H94 M88 50 H94 M88 68 H94"/>'
        f'<path {_T} stroke-width="5" d="M34 36 H66 M34 50 H58 M34 64 H62"/>'
    ),
    # Target brackets: with a target in them, or empty.
    "target": (
        f'<path {_T} stroke-width="8" d="M12 34 V12 H34 M66 12 H88 V34'
        ' M88 66 V88 H66 M34 88 H12 V66"/>'
        '<path fill="#fff" d="M50 32 L68 50 L50 68 L32 50 Z"/>'
    ),
    "target-open": (
        f'<path {_T} stroke-width="8" d="M12 34 V12 H34 M66 12 H88 V34'
        ' M88 66 V88 H66 M34 88 H12 V66"/>'
        f'<path {_T} stroke-width="5" opacity=".6" d="M50 34 L66 50 L50 66 L34 50 Z"/>'
    ),
    "zoom": f'<circle {_F} stroke-width="9" cx="42" cy="42" r="27"/>'
    f'<path {_T} stroke-width="13" d="M63 63 L88 88"/>',
    "save": (
        f'<path {_F} stroke-width="6" d="M16 14 H70 L86 30 V86 H16 Z"/>'
        '<rect fill="#fff" x="30" y="14" width="34" height="20"/>'
        f'<rect {_T} stroke-width="6" x="30" y="54" width="40" height="32"/>'
    ),
    # Three sliders: trim and modifier settings.
    "trim": (
        f'<path {_T} stroke-width="6" opacity=".55" d="M12 24 H88 M12 50 H88 M12 76 H88"/>'
        '<circle cx="66" cy="24" r="11" fill="#fff"/><circle cx="34" cy="50" r="11"'
        ' fill="#fff"/><circle cx="54" cy="76" r="11" fill="#fff"/>'
    ),
    # On-foot gear, from the side, pointing right.
    "rifle": (
        f'<path {_F} stroke-width="5" d="M4 34 H58 L64 26 H96 V44 H72 L66 52'
        ' H56 L48 78 H32 L38 52 H24 L14 68 H4 Z"/>'
    ),
    "pistol": (
        f'<path {_F} stroke-width="5" d="M12 28 H88 V46 H50 L44 80 H24 L30 46 H12 Z"/>'
        f'<path {_T} stroke-width="4" d="M50 46 Q52 62 40 60"/>'
    ),
    "knife": (
        f'<path {_F} stroke-width="5" d="M40 60 L80 22 Q92 14 94 18 Q90 36 52 72 Z"/>'
        f'<path {_T} stroke-width="7" d="M30 52 L48 74"/>'
        f'<path {_T} stroke-width="13" d="M34 70 L12 88"/>'
    ),
    "grenade": (
        f'<circle {_F} stroke-width="6" cx="46" cy="60" r="30"/>'
        '<rect fill="#fff" x="35" y="18" width="22" height="14" rx="3"/>'
        f'<path {_T} stroke-width="6" d="M57 24 Q78 22 80 44"/>'
        f'<circle {_T} stroke-width="4" cx="26" cy="22" r="8"/>'
    ),
    "magazine": (
        f'<path {_F} stroke-width="6" d="M30 18 H64 L72 84 Q56 92 40 86 Z"/>'
        '<rect fill="#fff" x="40" y="6" width="18" height="10" rx="5"/>'
        f'<path {_T} stroke-width="4" d="M38 38 H64 M40 54 H66"/>'
    ),
    # A part that fits onto a gun or tool: a tube on a rail.
    "attachment": (
        f'<rect {_F} stroke-width="6" x="8" y="42" width="84" height="22" rx="8"/>'
        f'<path {_T} stroke-width="6" d="M24 42 V30 M40 42 V30 M56 42 V30 M72 42 V30"/>'
    ),
    # Three rounds: the gun's fire mode.
    "fire-mode": (
        '<path fill="#fff" d="M12 84 V44 Q21 18 30 44 V84 Z"/>'
        '<path fill="#fff" d="M41 84 V44 Q50 18 59 44 V84 Z"/>'
        '<path fill="#fff" d="M70 84 V44 Q79 18 88 44 V84 Z"/>'
    ),
    "gadget": (
        f'<circle {_F} stroke-width="6" cx="40" cy="60" r="26"/>'
        '<circle cx="40" cy="60" r="7" fill="#fff"/>'
        f'<path {_T} stroke-width="6" d="M66 32 A16 16 0 0 1 78 44 M70 14 A32 32 0 0 1 94 38"/>'
    ),
    # A bottle: food, drink, and medicine.
    "consumable": (
        f'<path {_F} stroke-width="6" d="M40 8 H60 V24 L72 38 V90 H28 V38 L40 24 Z"/>'
        f'<path {_T} stroke-width="6" d="M28 58 H72"/>'
    ),
    "hand": (
        f'<path {_T} stroke-width="11" d="M32 52 V24 M46 48 V14 M60 48 V16 M74 54 V28"/>'
        f'<path {_F} stroke-width="5" d="M26 50 H80 V68 Q78 92 54 92 Q32 92 26 72 Z"/>'
        f'<path {_T} stroke-width="11" d="M26 64 L12 50"/>'
    ),
    # A mouse with its left button pressed.
    "mouse": (
        f'<rect {_T} stroke-width="7" x="24" y="8" width="52" height="84" rx="26"/>'
        '<path fill="#fff" d="M50 8 Q24 8 24 34 V42 H50 Z"/>'
        f'<path {_T} stroke-width="6" d="M50 8 V42 M24 42 H76"/>'
    ),
    "close": f'<path {_T} stroke-width="13" d="M22 22 L78 78 M78 22 L22 78"/>',
    "check": f'<path {_T} stroke-width="13" d="M14 52 L40 78 L88 24"/>',
    # A snowflake: the ship's coolers.
    "cooler": (
        f'<path {_S} d="M50 8 V92 M14 29 L86 71 M14 71 L86 29"/>'
        f'<path {_T} stroke-width="7" d="M38 14 L50 24 L62 14 M38 86 L50 76 L62 86'
        ' M16 44 L28 37 L24 22 M84 56 L72 63 L76 78 M16 56 L28 63 L24 78 M84 44 L72 37 L76 22"/>'
    ),
    # Quantum interdiction: rings spreading from a point.
    "qed": (
        '<circle cx="50" cy="50" r="12" fill="#fff"/>'
        f'<circle {_T} stroke-width="6" cx="50" cy="50" r="27"/>'
        f'<circle {_T} stroke-width="5" stroke-dasharray="9 9" opacity=".7"'
        ' cx="50" cy="50" r="42"/>'
    ),
    "emp": (
        f'<circle {_T} stroke-width="6" opacity=".5" cx="50" cy="50" r="42"/>'
        '<path fill="#fff" d="M58 6 L26 56 H46 L40 94 L76 40 H56 Z"/>'
    ),
    "list": (
        '<circle cx="18" cy="26" r="7" fill="#fff"/><circle cx="18" cy="50" r="7"'
        ' fill="#fff"/><circle cx="18" cy="74" r="7" fill="#fff"/>'
        f'<path {_S} d="M36 26 H88 M36 50 H88 M36 74 H88"/>'
    ),
    "vr": (
        f'<path {_F} stroke-width="6" d="M8 34 Q8 26 16 26 H84 Q92 26 92 34 V62'
        ' Q92 70 84 70 H62 L50 56 L38 70 H16 Q8 70 8 62 Z"/>'
    ),
    "wrench": (
        f'<path {_F} stroke-width="5" d="M64 10 A24 24 0 0 0 44 42 L12 74 L26 88 L58 56'
        ' A24 24 0 0 0 90 36 L74 44 L60 40 L56 26 Z"/>'
    ),
    "horn": (
        '<path fill="#fff" d="M10 38 H30 L60 16 V84 L30 62 H10 Z"/>'
        f'<path {_T} stroke-width="7" d="M70 36 Q78 50 70 64 M80 24 Q96 50 80 76"/>'
    ),
    "chat": (
        f'<path {_F} stroke-width="6" d="M12 20 Q12 12 20 12 H80 Q88 12 88 20 V58'
        ' Q88 66 80 66 H44 L26 84 V66 H20 Q12 66 12 58 Z"/>'
        '<circle cx="34" cy="39" r="6" fill="#fff"/><circle cx="50" cy="39" r="6"'
        ' fill="#fff"/><circle cx="66" cy="39" r="6" fill="#fff"/>'
    ),
}

# -- look --------------------------------------------------------------------------------

BG = "#0E0C14"
RAISED = "#221D2E"
ACCENT = "#7851A9"
LIGHT = "#C9B2EE"
TEXT = "#F1EDF8"
MUTED = "#5E576F"
GREEN = "#3FB68B"
AMBER = "#E0A23A"
RED = "#E05561"
# look: glow color, glow strength, glyph color, status light (on: filled, off: empty)
LOOKS = {
    "ready": (ACCENT, 0.50, LIGHT, None),
    "on": (GREEN, 0.42, TEXT, GREEN),
    "off": (None, 0.0, MUTED, MUTED),
    "good": (GREEN, 0.42, TEXT, None),
    "caution": (AMBER, 0.42, "#F7DFB2", None),
    "danger": (RED, 0.48, "#F6C4C9", None),
}
CHIPS = {"toggle", "hold", "up", "down", "plus", "minus", "next", "prev", "max", "min"}
CHIPS |= {"reset", "lock", "unlock"}
FONT = "Saira SemiCondensed"


@dataclass(frozen=True)
class Key:
    glyph: str
    chip: str
    caption: str
    look: str


def _root() -> Path:
    from dudecmd.streamdeck.plugin import _base

    return _base() / "assets" / "keyart"


def parse(text: str) -> dict[str, Key]:
    """keys.txt -> {keybind id: Key}. Lines it can't read are skipped (and logged)."""
    out: dict[str, Key] = {}
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")] + ["", "", "", ""]
        kid, glyph, chip, caption, look = parts[:5]
        look = look or "ready"
        if "/" not in kid or not glyph or look not in LOOKS:
            log.warning("keys.txt line %d isn't readable: %s", n, raw)
            continue
        out[kid] = Key(glyph, chip, caption, look)
    return out


_keys: dict[str, Key] | None = None
_lock = threading.Lock()
_cache: dict[tuple, bytes] = {}
_raw_cache: dict[str, object] = {}


_fingerprint: str | None = None


def fingerprint() -> str:
    """Changes whenever any key picture may look different (keys.txt or the drawing code
    changed), so the plug-in knows to fetch its pictures again."""
    global _fingerprint
    if _fingerprint is None:
        import hashlib

        h = hashlib.sha1(usedforsecurity=False)
        for f in (_root() / "keys.txt", Path(__file__)):
            try:
                h.update(f.read_bytes())
            except OSError:
                pass
        _fingerprint = h.hexdigest()[:12]
    return _fingerprint


def keys() -> dict[str, Key]:
    global _keys
    if _keys is None:
        try:
            _keys = parse((_root() / "keys.txt").read_text(encoding="utf-8"))
        except OSError as exc:
            log.warning("Macro Pad key pictures aren't available: %s", exc)
            _keys = {}
    return _keys


def has_key(keybind_id: str) -> bool:
    return keybind_id in keys()


# -- drawing -----------------------------------------------------------------------------


def _fonts() -> None:
    from PySide6.QtGui import QFontDatabase

    if FONT in QFontDatabase.families():
        return
    from dudecmd.streamdeck.plugin import fonts_dir

    for f in fonts_dir().glob("Saira*.ttf"):
        QFontDatabase.addApplicationFont(str(f))


def _svg(name: str) -> bytes:
    if name.startswith("void:"):
        body = VOID[name[5:]]
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">{body}</svg>'.encode()
        )
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
        raise FileNotFoundError(name)  # a name with a folder in it
    return (_root() / "cig" / f"{name}.svg").read_bytes()


def _bounds(img):
    """The part of img that isn't transparent."""
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QImage

    a = img.convertToFormat(QImage.Format.Format_Alpha8)
    w, h, bpl = a.width(), a.height(), a.bytesPerLine()
    data = bytes(a.constBits())
    rows = [y for y in range(h) if any(data[y * bpl : y * bpl + w])]
    if not rows:
        return QRect(0, 0, w, h)
    lo, hi = rows[0], rows[-1]
    cols = [x for x in range(w) if any(data[y * bpl + x] for y in range(lo, hi + 1, 2))]
    return QRect(cols[0], lo, cols[-1] - cols[0] + 1, hi - lo + 1)


def _raw(src: str):
    """The glyph drawn big, white on transparent, trimmed to what's drawn."""
    if src in _raw_cache:
        return _raw_cache[src]
    from PySide6.QtCore import QByteArray, QRectF, Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    name, _, keep = src.partition("@")
    big = 512
    r = QSvgRenderer(QByteArray(_svg(name)))
    img = QImage(big, big, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    vb = r.viewBoxF()
    if vb.isEmpty():
        vb = QRectF(0, 0, r.defaultSize().width(), r.defaultSize().height())
    s = big / max(vb.width(), vb.height(), 1)
    w, h = vb.width() * s, vb.height() * s
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r.render(p, QRectF((big - w) / 2, (big - h) / 2, w, h))
    p.end()
    box = _bounds(img)
    if keep.startswith("left"):
        box.setWidth(max(1, int(box.width() * int(keep[4:]) / 100)))
    out = img.copy(box)
    _raw_cache[src] = out
    return out


def _glyph(src: str, size: int, color: str):
    """The glyph fitted into a size x size square, in color. "+up", "+down" or "+toggle"
    on the end draws that arrow beside it."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen

    src, _, extra = src.partition("+")
    raw = _raw(src)
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    room = size * (0.74 if extra else 1.0)
    s = min(room / raw.width(), size / raw.height())
    w, h = raw.width() * s, raw.height() * s
    x0 = (size - w) / 2 if not extra else (size - w - size * 0.26) / 2
    p = QPainter(img)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    p.drawImage(QRectF(x0, (size - h) / 2, w, h), raw)
    if extra:
        p.setPen(
            QPen(
                Qt.GlobalColor.white,
                size * 0.075,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        ax = x0 + w + size * 0.15
        top, bot = (size - h) / 2 + h * 0.18, (size + h) / 2 - h * 0.02
        hw = size * 0.08
        path = QPainterPath()
        if extra in ("up", "down"):
            tip, tail = (top, bot) if extra == "up" else (bot, top)
            d = 1 if extra == "up" else -1
            path.moveTo(ax, tail)
            path.lineTo(ax, tip)
            path.moveTo(ax - hw, tip + hw * 1.1 * d)
            path.lineTo(ax, tip)
            path.lineTo(ax + hw, tip + hw * 1.1 * d)
        else:  # toggle: an up arrow and a down arrow
            mid = (top + bot) / 2
            path.moveTo(ax - hw * 0.9, top + hw)
            path.lineTo(ax - hw * 0.9, mid + hw)
            path.moveTo(ax - hw * 1.6, top + hw * 1.8)
            path.lineTo(ax - hw * 0.9, top + hw)
            path.lineTo(ax - hw * 0.2, top + hw * 1.8)
            path.moveTo(ax + hw * 0.9, bot - hw)
            path.lineTo(ax + hw * 0.9, mid - hw)
            path.moveTo(ax + hw * 0.2, bot - hw * 1.8)
            path.lineTo(ax + hw * 0.9, bot - hw)
            path.lineTo(ax + hw * 1.6, bot - hw * 1.8)
        p.drawPath(path)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    p.fillRect(img.rect(), QColor(color))
    p.end()
    return img


def _font(px: int, bold: bool = False):
    from PySide6.QtGui import QFont

    f = QFont(FONT, 1)
    f.setPixelSize(px)
    f.setWeight(QFont.Weight.Bold if bold else QFont.Weight.DemiBold)
    f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.5)
    return f


def _caption_lines(text: str, width: float, scale: float = 1.0):
    """The caption's font and lines at a text size (1.0 is the usual): one line as big as
    fits, else two lines, else whatever size keeps the longest line on the key."""
    from PySide6.QtGui import QFontMetricsF

    def fits(px: int, lines: list[str]) -> bool:
        fm = QFontMetricsF(_font(px))
        return all(fm.horizontalAdvance(t) <= width for t in lines)

    one, two = round(36 * scale), round(28 * scale)
    for px in range(one, round(28 * scale) - 1, -1):
        if fits(px, [text]):
            return _font(px), [text]
    words = text.split()
    lines = [text]
    if len(words) > 1:
        cut = min(
            range(1, len(words)),
            key=lambda i: abs(len(" ".join(words[:i])) - len(" ".join(words[i:]))),
        )
        lines = [" ".join(words[:cut]), " ".join(words[cut:])]
    for px in range(two if len(lines) > 1 else round(28 * scale), 11, -1):
        if fits(px, lines):
            return _font(px), lines
    return _font(12), lines


def _tile(p, glow: str | None, strength: float) -> None:
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QColor, QRadialGradient

    p.fillRect(0, 0, N, N, QColor(BG))
    if glow:
        g = QRadialGradient(QPointF(N / 2, N * 0.12), N * 0.68)
        c0, c1 = QColor(glow), QColor(glow)
        c0.setAlphaF(strength)
        c1.setAlphaF(0)
        g.setColorAt(0, c0)
        g.setColorAt(1, c1)
        p.fillRect(0, 0, N, N, g)


def _chip(p, chip: str, ring: str) -> None:
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QPainterPath, QPen

    c = QPointF(N - 50, 50)
    x, y = c.x(), c.y()
    p.setPen(QPen(QColor(ring), 3.5))
    p.setBrush(QColor(RAISED))
    p.drawEllipse(c, 31, 31)
    p.setPen(
        QPen(
            QColor(TEXT),
            6,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
    )
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()

    def line(*pts):
        path.moveTo(x + pts[0][0], y + pts[0][1])
        for dx, dy in pts[1:]:
            path.lineTo(x + dx, y + dy)

    if chip == "up":
        line((0, 14), (0, -14))
        line((-11, -3), (0, -14), (11, -3))
    elif chip == "down":
        line((0, -14), (0, 14))
        line((-11, 3), (0, 14), (11, 3))
    elif chip in ("plus", "minus"):
        line((-14, 0), (14, 0))
        if chip == "plus":
            line((0, -14), (0, 14))
    elif chip in ("next", "prev"):
        d = 1 if chip == "next" else -1
        line((-6 * d, -14), (8 * d, 0), (-6 * d, 14))
    elif chip in ("max", "min"):
        d = -1 if chip == "max" else 1
        line((-13, 2 * d), (0, -9 * d), (13, 2 * d))
        line((-13, 12 * d), (0, 1 * d), (13, 12 * d))
    elif chip == "reset":
        box = QRectF(x - 15, y - 15, 30, 30)
        path.arcMoveTo(box, 120)
        path.arcTo(box, 120, -290)
        line((-15, -15), (-9, -4), (-2, -14))
    elif chip == "toggle":
        line((-14, -7), (12, -7))
        line((6, -13), (12, -7), (6, -1))
        line((14, 7), (-12, 7))
        line((-6, 1), (-12, 7), (-6, 13))
    elif chip == "hold":
        p.drawEllipse(c, 14, 14)
        line((0, -8), (0, 0), (6, 5))
    elif chip in ("lock", "unlock"):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(TEXT))
        p.drawRoundedRect(QRectF(x - 13, y - 2, 26, 18), 3, 3)
        p.setPen(QPen(QColor(TEXT), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        path.moveTo(x - 7, y - 2)
        path.lineTo(x - 7, y - 8)
        path.arcTo(QRectF(x - 7, y - 15, 14, 14), 180, -180 if chip == "lock" else -150)
        if chip == "lock":
            path.lineTo(x + 7, y - 2)
    else:  # a number
        p.setFont(_font(34 if len(chip) < 2 else 28, bold=True))
        p.drawText(QRectF(x - 30, y - 30, 60, 60), Qt.AlignmentFlag.AlignCenter, chip)
        return
    p.drawPath(path)


def _dimmed(img):
    """The key as it shows while NOVA can't press it: faded into the background."""
    from PySide6.QtGui import QColor, QImage, QPainter

    out = QImage(img.size(), QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(QColor(BG))
    p = QPainter(out)
    p.setOpacity(0.35)
    p.drawImage(0, 0, img)
    p.end()
    return out


def _png(img, size: int) -> bytes:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt

    small = img.scaled(
        size, size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
    )
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    small.save(buf, "PNG")
    buf.close()
    return bytes(data.data())


def draw_key(key: Key, *, caption: bool = True, text_size: int = 100):
    """A keybind key as a QImage, N x N. text_size is the caption's size in percent: the
    glyph gets smaller to make room for bigger text."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFontMetricsF, QImage, QPainter, QPen

    _fonts()
    glow, strength, color, light = LOOKS[key.look]
    img = QImage(N, N, QImage.Format.Format_ARGB32_Premultiplied)
    p = QPainter(img)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    _tile(p, glow, strength)
    text = key.caption.upper() if caption else ""
    lines: list[str] = []
    if text:
        font, lines = _caption_lines(text, N - 32, text_size / 100)
        lh = QFontMetricsF(font).height() * 0.92
        top, bottom = 22, (N - 22) - lh * len(lines) - 6  # the room above the caption
        size = int(min(132 if len(lines) < 2 else 116, bottom - top))
        cy = (top + bottom) / 2
    else:
        size, cy = 168, N / 2 + 6
    try:
        glyph = _glyph(key.glyph, size, color)
        p.drawImage(int(N / 2 - size / 2), int(cy - size / 2), glyph)
    except (OSError, KeyError, ValueError) as exc:
        log.warning("Macro Pad key: no glyph %s (%s)", key.glyph, exc)
    if lines:
        p.setFont(font)
        p.setPen(QColor(MUTED if key.look == "off" else TEXT))
        top = (N - 22) - lh * len(lines)
        for i, t in enumerate(lines):
            p.drawText(QRectF(12, top + i * lh, N - 24, lh), Qt.AlignmentFlag.AlignCenter, t)
    if light:  # on and off: a status light in the top-left corner
        box = QRectF(26, 26, 40, 10)
        if key.look == "on":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(light))
        else:
            p.setPen(QPen(QColor(light), 3))
            p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(box, 5, 5)
    if key.chip:
        ring = {"on": GREEN, "good": GREEN, "off": MUTED, "danger": RED, "caution": AMBER}
        _chip(p, key.chip, ring.get(key.look, ACCENT))
    p.end()
    return img


def draw_sequence(name: str, on: bool = True, text_size: int = 100):
    """A Sequence key as a QImage, N x N: its name as big as fits, under a small mark."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QFontMetricsF, QImage, QPainter, QRadialGradient

    _fonts()
    img = QImage(N, N, QImage.Format.Format_ARGB32_Premultiplied)
    p = QPainter(img)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    p.fillRect(0, 0, N, N, QColor(BG))
    if on:
        g = QRadialGradient(QPointF(N / 2, N * 0.1), N * 0.75)
        c0, c1 = QColor(ACCENT), QColor(ACCENT)
        c0.setAlphaF(0.45)
        c1.setAlphaF(0)
        g.setColorAt(0, c0)
        g.setColorAt(1, c1)
        p.fillRect(0, 0, N, N, g)
    p.setPen(Qt.PenStyle.NoPen)
    for i in range(3):  # the Sequence mark: three steps in a row
        c = QColor(ACCENT if on else MUTED)
        c.setAlphaF(0.95 - i * 0.25)
        p.setBrush(c)
        p.drawRoundedRect(QRectF(N / 2 - 52 + i * 38, 30, 28, 14), 7, 7)
    words = name.upper().split() or [""]
    box = QRectF(18, 62, N - 36, N - 90)
    for px in range(round(64 * text_size / 100), 15, -2):
        f = _font(px, bold=True)
        fm = QFontMetricsF(f)
        lines, cur = [], ""
        for w in words:
            t = f"{cur} {w}".strip()
            if not cur or fm.horizontalAdvance(t) <= box.width():
                cur = t
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
        fits = all(fm.horizontalAdvance(t) <= box.width() for t in lines)
        if fits and len(lines) <= 3 and fm.height() * len(lines) <= box.height():
            break
    if len(lines) > 3:
        lines = lines[:3]
        lines[2] = lines[2][:-1] + "…"
    p.setFont(f)
    p.setPen(QColor(TEXT if on else MUTED))
    y = box.top() + (box.height() - fm.height() * len(lines)) / 2
    for t in lines:
        p.drawText(QRectF(0, y, N, fm.height()), Qt.AlignmentFlag.AlignCenter, t)
        y += fm.height()
    p.end()
    return img


def draw_live(g, label: str, text_size: int = 100):
    """A live key as a QImage, N x N: the reading as big as fits, what it's about under it,
    a bar for how full it is, and the key's name at the bottom. g is a gauges.Gauge."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFontMetricsF, QImage, QPainter

    _fonts()
    glow, strength, color, _light = LOOKS[g.look]
    img = QImage(N, N, QImage.Format.Format_ARGB32_Premultiplied)
    p = QPainter(img)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    _tile(p, glow, strength)
    center = Qt.AlignmentFlag.AlignCenter
    top, bottom = 24.0, N - 24.0
    if label:
        font, lines = _caption_lines(label.upper(), N - 32, text_size / 100)
        lh = QFontMetricsF(font).height() * 0.92
        p.setFont(font)
        p.setPen(QColor(MUTED if g.look == "off" else TEXT))
        bottom = N - 22 - lh * len(lines)
        for i, t in enumerate(lines):
            p.drawText(QRectF(12, bottom + i * lh, N - 24, lh), center, t)
        bottom -= 6
    if g.level is not None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(RAISED))
        p.drawRoundedRect(QRectF(28, bottom - 18, N - 56, 12), 6, 6)
        if g.level > 0:
            p.setBrush(QColor(glow or MUTED))
            p.drawRoundedRect(QRectF(28, bottom - 18, max(12.0, (N - 56) * g.level), 12), 6, 6)
        bottom -= 26
    if g.sub:
        font = _font(30)
        words = QFontMetricsF(font).elidedText(g.sub, Qt.TextElideMode.ElideRight, N - 32)
        p.setFont(font)
        p.setPen(QColor(LIGHT))
        p.drawText(QRectF(12, bottom - 38, N - 24, 38), center, words)
        bottom -= 42
    for px in range(112, 23, -2):
        font = _font(px, bold=True)
        fm = QFontMetricsF(font)
        if fm.horizontalAdvance(g.value) <= N - 36 and fm.capHeight() <= bottom - top:
            break
    p.setFont(font)
    p.setPen(QColor(color))
    p.drawText(QRectF(0, top - 40, N, bottom - top + 80), center, g.value)
    p.end()
    return img


TEXT_SIZES = range(50, 251)  # percent


def text_size(value) -> int:
    """A text size from the plug-in, in percent: 100 when it isn't a number."""
    try:
        n = int(round(float(value)))
    except (TypeError, ValueError):
        return 100
    return min(max(n, TEXT_SIZES.start), TEXT_SIZES.stop - 1)


def keybind_png(
    keybind_id: str,
    *,
    caption: bool = True,
    dim: bool = False,
    size: int = SIZE,
    text: int = 100,
    label: str = "",
) -> bytes | None:
    """The key picture for a keybind as PNG bytes, or None if it has none. text is the
    caption's size in percent; label, the player's own caption in place of the usual."""
    key = keys().get(keybind_id)
    if key is None:
        return None
    if label:
        key = replace(key, caption=label)
    ck = ("k", keybind_id, caption, dim, size, text, label)
    with _lock:
        if ck not in _cache:
            if len(_cache) > 4000:
                _cache.clear()
            img = draw_key(key, caption=caption, text_size=text)
            _cache[ck] = _png(_dimmed(img) if dim else img, size)
        return _cache[ck]


def sequence_png(
    name: str, *, on: bool = True, dim: bool = False, size: int = SIZE, text: int = 100
) -> bytes:
    ck = ("s", name, on, dim, size, text)
    with _lock:
        if ck not in _cache:
            if len(_cache) > 4000:
                _cache.clear()
            img = draw_sequence(name, on, text_size=text)
            _cache[ck] = _png(_dimmed(img) if dim else img, size)
        return _cache[ck]


def live_png(g, label: str, text: int = 100, size: int = SIZE) -> bytes:
    """A live key's picture as PNG bytes. Not kept: it changes every second."""
    with _lock:
        return _png(draw_live(g, label, text), size)
