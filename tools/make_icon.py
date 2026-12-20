"""Write assets/icon.ico (the app icon at the standard Windows sizes) and assets/icon.png
(256 px, for the Linux AppImage) for the build.

Run with:  python tools/make_icon.py
"""

from __future__ import annotations

import io
import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dudecmd.ui.icon import icon_pixmap  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)


def png_bytes(size: int) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    icon_pixmap(size).save(buf, "PNG")
    return bytes(buf.data())


def build_ico(images: list[tuple[int, bytes]]) -> bytes:
    """An .ico holding PNG images (supported since Windows Vista)."""
    out = io.BytesIO()
    out.write(struct.pack("<HHH", 0, 1, len(images)))
    offset = 6 + 16 * len(images)
    for size, data in images:
        dim = 0 if size >= 256 else size
        out.write(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset))
        offset += len(data)
    for _, data in images:
        out.write(data)
    return out.getvalue()


def main() -> None:
    QApplication.instance() or QApplication([])
    target = Path(__file__).resolve().parents[1] / "assets" / "icon.ico"
    target.write_bytes(build_ico([(s, png_bytes(s)) for s in SIZES]))
    print(f"wrote {target}")
    png = target.with_suffix(".png")
    png.write_bytes(png_bytes(256))
    print(f"wrote {png}")


if __name__ == "__main__":
    main()
