"""Pictures for the reader: part of the screen, or a saved screenshot. Needs a running
QGuiApplication (the app has one; tools make their own)."""

from __future__ import annotations

from pathlib import Path

import numpy as np


def from_qimage(image) -> np.ndarray:
    """A QImage as an H x W x 3 RGB uint8 array (a copy)."""
    from PySide6.QtGui import QImage

    img = image.convertToFormat(QImage.Format.Format_RGB888)
    w, h, stride = img.width(), img.height(), img.bytesPerLine()
    buf = np.frombuffer(img.constBits(), np.uint8, count=stride * h)
    return buf.reshape(h, stride)[:, : w * 3].reshape(h, w, 3).copy()


def load(path: Path | str) -> np.ndarray:
    from PySide6.QtGui import QImage

    img = QImage(str(path))
    if img.isNull():
        raise OSError(f"couldn't open {path}")
    return from_qimage(img)


def grab(region: tuple[int, int, int, int] | None = None, screen: int = 0) -> np.ndarray:
    """The screen, or a region of it (x, y, w, h in that screen's own pixels). Comes back
    in real pixels even when Windows scales the desktop."""
    from PySide6.QtGui import QGuiApplication

    screens = QGuiApplication.screens()
    scr = screens[screen] if 0 <= screen < len(screens) else QGuiApplication.primaryScreen()
    ratio = scr.devicePixelRatio()
    if region is None:
        pix = scr.grabWindow(0)
    else:
        x, y, w, h = (round(v / ratio) for v in region)  # Qt wants logical pixels
        pix = scr.grabWindow(0, x, y, w, h)
    return from_qimage(pix.toImage())


def save(image: np.ndarray, path: Path | str) -> None:
    from PySide6.QtGui import QImage

    h, w = image.shape[:2]
    data = np.ascontiguousarray(image)
    QImage(data.data, w, h, w * 3, QImage.Format.Format_RGB888).copy().save(str(path))
