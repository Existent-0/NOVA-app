"""Mark up the Stick Setup Guide's pictures: real screenshots of Configure vJoy, HidHide
and Joystick Gremlin, with numbered callouts that match each step's numbered lines.

    python tools/make_stick_guide_images.py <folder of raw captures>

The raw captures are window grabs (PrintWindow) of the real tools, taken on a real setup:

    vjoy_1.png, vjoy_2.png     Configure vJoy on devices 1 and 2 (384 x 497)
    hh_apps.png, hh_devices.png HidHide's Applications and Devices tabs (744 x 336)
    jg_main.png                Gremlin's main window, a profile open (1416 x 939)
    jg_tools.png               the same, its Tools menu open
    jg_swap.png                Tools › Swap Devices, left stick to left stick (816 x 165)

They stay out of the repository: the Applications list shows the folders on the PC they
were taken on, so its rows are painted over with made-up paths here. Device names are
the sticks' product names. Writes assets/stick_guide/*.png.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "stick_guide"
PALETTE = json.loads((ROOT / "themes" / "nova" / "theme.json").read_text("utf-8"))["palette"]
DO = QColor(PALETTE["accent"])
DONT = QColor(PALETTE["error"])


@dataclass(frozen=True)
class Mark:
    box: tuple[int, int, int, int]  # x1, y1, x2, y2 in the capture
    tag: str  # "1", "2"... or a short word
    dont: bool = False  # red: leave this alone
    side: str = "right"  # where the tag sits: right, left, above, below, corner


# Each picture: the capture, the part to keep (None: all), and its marks.
PICTURES = {
    "vjoy_device_1": (
        "vjoy_1.png",
        None,
        [
            Mark((24, 58, 94, 83), "1", side="right"),
            Mark((38, 138, 128, 332), "2", side="below"),
            Mark((141, 138, 238, 190), "3", side="corner"),
            Mark((141, 196, 242, 334), "4", side="below"),
            Mark((116, 372, 192, 400), "5", side="left"),
        ],
    ),
    "vjoy_device_2": (
        "vjoy_2.png",
        None,
        [
            Mark((24, 58, 94, 83), "1", side="right"),
            Mark((141, 138, 238, 190), "127", side="corner"),
        ],
    ),
    "hidhide_applications": (
        "hh_apps.png",
        None,
        [
            Mark((628, 254, 670, 284), "1", side="above"),
            Mark((34, 91, 470, 110), "2", side="right"),
            Mark((30, 257, 172, 279), "off", dont=True, side="below"),
        ],
    ),
    "hidhide_devices": (
        "hh_devices.png",
        None,
        [
            Mark((86, 38, 144, 64), "1", side="right"),
            Mark((34, 91, 262, 125), "leave", dont=True, side="right"),
            Mark((34, 123, 312, 172), "2", side="right"),
            Mark((30, 287, 152, 309), "3", side="right"),
        ],
    ),
    "gremlin_toolbar": (
        "jg_main.png",
        QRect(8, 30, 432, 76),
        [
            Mark((209, 33, 241, 63), "Save", side="below"),
            Mark((275, 33, 307, 63), "Viewer", side="below"),
            Mark((352, 33, 386, 63), "On", side="below"),
        ],
    ),
    "gremlin_tools_menu": (
        "jg_tools.png",
        QRect(8, 30, 292, 292),
        [
            Mark((48, 35, 98, 61), "1", side="corner"),
            Mark((50, 247, 238, 273), "1", side="right"),
        ],
    ),
    "gremlin_swap": (
        "jg_swap.png",
        None,
        [
            Mark((272, 43, 798, 71), "2", side="left"),
            Mark((272, 77, 798, 105), "3", side="left"),
            Mark((685, 116, 799, 144), "4", side="below"),
        ],
    ),
}

# HidHide's Applications rows, painted over with made-up paths.
APP_ROWS = (
    r"\Device\HarddiskVolume3\Program Files\Nefarius Software Solutions\HidHide\x64"
    r"\HidHideClient.exe",
    r"\Device\HarddiskVolume3\Games\Joystick Gremlin\joystick_gremlin.exe",
    r"\Device\HarddiskVolume3\Games\VKBDevCfg\VKBDevCfg-C.exe",
)


def _clean_apps(img: QImage) -> None:
    p = QPainter(img)
    p.fillRect(QRect(35, 74, 670, 56), QColor("#FFFFFF"))
    font = QFont("Segoe UI")
    font.setPixelSize(12)
    p.setFont(font)
    p.setPen(QColor("#000000"))
    for i, text in enumerate(APP_ROWS):
        p.drawText(QPointF(38, 86 + i * 16), text)
    p.end()


def _tag_rect(box: QRect, text_w: int, side: str, size: QRect) -> QRectF:
    h = 22
    w = max(h, text_w + 14)
    if side == "right":
        x, y = box.right() + 6, box.center().y() - h / 2
    elif side == "left":
        x, y = box.left() - 6 - w, box.center().y() - h / 2
    elif side == "corner":  # on the box's top right corner
        x, y = box.right() - w / 2, box.top() - h / 2
    elif side == "above":
        x, y = box.center().x() - w / 2, box.top() - 6 - h
    else:
        x, y = box.center().x() - w / 2, box.bottom() + 6
    x = max(2, min(size.width() - w - 2, x))
    y = max(2, min(size.height() - h - 2, y))
    return QRectF(x, y, w, h)


def mark_up(img: QImage, marks: list[Mark]) -> QImage:
    out = img.convertToFormat(QImage.Format.Format_ARGB32)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    font = QFont("Segoe UI")
    font.setPixelSize(13)
    font.setBold(True)
    p.setFont(font)
    for m in marks:
        color = DONT if m.dont else DO
        box = QRect(m.box[0], m.box[1], m.box[2] - m.box[0], m.box[3] - m.box[1])
        p.setPen(QPen(color, 3))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(box), 5, 5)
        tag = _tag_rect(box, p.fontMetrics().horizontalAdvance(m.tag), m.side, out.rect())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(tag, 11, 11)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(tag, Qt.AlignmentFlag.AlignCenter, m.tag)
    p.end()
    return out


def main(raw: Path) -> None:
    QApplication.instance() or QApplication([])
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (file, keep, marks) in PICTURES.items():
        img = QImage(str(raw / file))
        if img.isNull():
            sys.exit(f"Missing {raw / file}")
        if file == "hh_apps.png":
            _clean_apps(img)
        if file == "jg_main.png":  # the device tabs under the toolbar: room for the tags
            p = QPainter(img)
            p.fillRect(QRect(0, 66, img.width(), 40), img.pixelColor(600, 48))
            p.end()
        if file == "jg_swap.png":  # room under Swap Bindings for its tag
            img = img.copy(QRect(0, 0, img.width() - 8, img.height() - 8))  # no shadow
            tall = QImage(img.width(), img.height() + 30, QImage.Format.Format_ARGB32)
            tall.fill(img.pixelColor(100, img.height() - 4))
            p = QPainter(tall)
            p.drawImage(0, 0, img)
            p.fillRect(QRect(0, 31, 8, tall.height()), tall.pixelColor(100, tall.height() - 4))
            p.end()
            img = tall
        img = mark_up(img, marks)
        if keep is not None:
            img = img.copy(keep)
        img.save(str(OUT / f"{name}.png"), "PNG")
        print(f"Wrote {name}.png {img.width()}x{img.height()}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
