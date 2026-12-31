"""What head tracking sees and what it sends, drawn.

CameraView    the camera picture, mirrored, with a mask over the player's face.
ResultHead    a plain head wearing the same mask, turned the way the game is told.

The mask is Face Mesh's own net of points. Pictures arrive from the tracker's process as
small JPEGs and are drawn and dropped: nothing here keeps or saves one.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

import numpy as np
from PySide6.QtCore import QLineF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from dudecmd.ui.widgets.common import PALETTE


@cache
def mesh() -> dict:
    """Face Mesh's standard face: points (x right, y up, z toward the viewer) and the
    edges between them."""
    path = Path(__file__).resolve().parents[1] / "headtrack" / "data" / "face_mesh.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return {
        "points": np.array(data["points"], float),
        "edges": np.array(data["edges"], int),
        "contours": np.array(data["contours"], int),
    }


def _pen(color: str, alpha: int, width: float = 1.0) -> QPen:
    c = QColor(color)
    c.setAlpha(alpha)
    pen = QPen(c)
    pen.setWidthF(width)
    return pen


def _mirror(image: QImage) -> QImage:
    """Left to right, like a mirror, which is how people expect to see themselves."""
    if hasattr(image, "flipped"):  # Qt 6.9 on; mirrored() is on its way out
        return image.flipped(Qt.Orientation.Horizontal)
    return image.mirrored(True, False)


class CameraView(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(240, 180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.image: QImage | None = None
        self.points: np.ndarray | None = None
        self.held = False
        self.message = ""
        self.setAccessibleName("Camera picture")

    def show_status(self, status: dict) -> None:
        """Take the newest picture and points from the tracker's status, if it has any."""
        jpeg = status.get("picture")
        if jpeg:
            image = QImage.fromData(jpeg, "JPG")
            self.image = _mirror(image) if not image.isNull() else None
            raw = status.get("points") or b""
            self.points = np.frombuffer(raw, np.float32).reshape(-1, 2) if raw else None
        self.held = status.get("state") in ("Face lost", "Holding")
        self.update()

    def clear(self, message: str = "") -> None:
        self.image, self.points, self.message = None, None, message
        self.update()

    def sizeHint(self):  # noqa: N802
        from PySide6.QtCore import QSize

        return QSize(400, 300)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(PALETTE["background"]))
        if self.image is None:
            p.setPen(QColor(PALETTE["muted"]))
            p.drawText(
                self.rect().adjusted(12, 12, -12, -12),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                self.message,
            )
            return
        iw, ih = self.image.width(), self.image.height()
        scale = min(self.width() / iw, self.height() / ih)
        w, h = iw * scale, ih * scale
        box = QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(box, self.image)
        pts = self.points
        if pts is None or len(pts) < 468:
            return
        # The picture is mirrored, so the points are too.
        xs = box.left() + (1.0 - pts[:, 0]) * w
        ys = box.top() + pts[:, 1] * h
        color = PALETTE["muted"] if self.held else PALETTE["accent"]
        m = mesh()
        p.setPen(_pen(color, 70 if self.held else 110, 0.8))
        p.drawLines([QLineF(xs[a], ys[a], xs[b], ys[b]) for a, b in m["edges"]])
        p.setPen(_pen(color, 150 if self.held else 235, 1.4))
        p.drawLines([QLineF(xs[a], ys[a], xs[b], ys[b]) for a, b in m["contours"]])


class ResultHead(QWidget):
    """The plain head, turned by the view NOVA is giving the game."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(160, 160)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.view = (0.0, 0.0, 0.0)
        self.lean = 0.0
        self.live = False
        self.setAccessibleName("The view the game is given")

    def show_status(self, status: dict) -> None:
        self.view = tuple(status.get("view") or (0.0, 0.0, 0.0))
        self.lean = float(status.get("lean") or 0.0)
        self.live = status.get("state") in ("Tracking", "Face lost", "Holding")
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        from dudecmd.headtrack.shape import rotation_from_angles

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(PALETTE["background"]))
        m = mesh()
        yaw, pitch, roll = self.view
        pts = m["points"] @ rotation_from_angles(yaw, pitch, roll).T
        scale = min(self.width(), self.height()) / 24.0 * (1.0 + self.lean / 60.0)
        cx, cy = self.width() / 2, self.height() / 2
        xs, ys, zs = cx + pts[:, 0] * scale, cy - pts[:, 1] * scale, pts[:, 2]
        color = PALETTE["accent"] if self.live else PALETTE["muted"]
        # Edges facing away are drawn fainter, which is what makes it read as a solid.
        front, back = [], []
        for a, b in m["edges"]:
            (front if zs[a] + zs[b] > 0 else back).append(QLineF(xs[a], ys[a], xs[b], ys[b]))
        p.setPen(_pen(color, 45, 0.8))
        p.drawLines(back)
        p.setPen(_pen(color, 120, 0.9))
        p.drawLines(front)
        p.setPen(_pen(color, 235, 1.4))
        p.drawLines(
            [QLineF(xs[a], ys[a], xs[b], ys[b]) for a, b in m["contours"] if zs[a] + zs[b] > 0]
        )
        p.setPen(QColor(PALETTE["muted"]))
        text = f"{yaw:+.0f}°  {pitch:+.0f}°" + (f"  roll {roll:+.0f}°" if abs(roll) >= 0.5 else "")
        text += f"  lean {self.lean:+.0f} cm" if abs(self.lean) >= 0.5 else ""
        p.drawText(
            QRectF(0, self.height() - 22, self.width(), 18), Qt.AlignmentFlag.AlignCenter, text
        )
