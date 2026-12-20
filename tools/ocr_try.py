"""Try the OCR on the game: read the screen, a part of it, or saved screenshots.

    python tools/ocr_try.py                          # in 5 s, read the whole screen once
    python tools/ocr_try.py --shots 6 --every 10     # six reads, 10 s apart
    python tools/ocr_try.py --find "request landing" # where is that text?
    python tools/ocr_try.py --region 1400,600,300,40 --line --numbers --every 0.5
                                                     # keep reading one value
    python tools/ocr_try.py --image "X:/StarCitizen/LIVE/ScreenShots"
                                                     # screenshots the game saved

Each read goes to out/ocr/<time>/: the picture, the picture with what was read drawn
on it, and lines.json. Regions are x,y,width,height in screen pixels; marked.png shows
coordinates to copy. --line reads the region as a single line, without the finder.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PICTURES = {".png", ".jpg", ".jpeg", ".bmp"}


def parse_region(text: str | None) -> tuple[int, int, int, int] | None:
    if not text:
        return None
    parts = [int(float(p)) for p in text.replace(" ", "").split(",")]
    if len(parts) != 4 or parts[2] <= 0 or parts[3] <= 0:
        raise SystemExit("--region is x,y,width,height, like 1400,600,300,40")
    return parts[0], parts[1], parts[2], parts[3]


def marked(image, lines, offset=(0, 0)):
    """The picture with a box and the text read drawn over each line."""
    import numpy as np
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen

    from dudecmd.ocr.capture import from_qimage

    h, w = image.shape[:2]
    data = np.ascontiguousarray(image)
    q = QImage(data.data, w, h, w * 3, QImage.Format.Format_RGB888).copy()
    p = QPainter(q)
    f = QFont("Segoe UI")
    f.setPixelSize(13)
    p.setFont(f)
    for line in lines:
        x, y, bw, bh = line.box
        good = line.score >= 0.8
        p.setPen(QPen(QColor("#3CE07A" if good else "#F2B84B"), 1))
        p.drawRect(QRect(x, y, bw, bh))
        label = f"{line.text}  ({line.score:.2f})  @{x + offset[0]},{y + offset[1]}"
        p.fillRect(QRect(x, y + bh + 1, min(w - x, 8 * len(label)), 16), QColor(0, 0, 0, 170))
        p.drawText(x + 3, y + bh + 13, label)
    p.end()
    return from_qimage(q)


def report(name: str, image, lines, ocr, out: Path, offset=(0, 0), find=None) -> None:
    from dudecmd.ocr.capture import save
    from dudecmd.ocr.engine import best_match

    out.mkdir(parents=True, exist_ok=True)
    save(image, out / f"{name}.png")
    save(marked(image, lines, offset), out / f"{name}-marked.png")
    rows = [
        {
            "text": line.text,
            "score": round(line.score, 3),
            "box": [line.box[0] + offset[0], line.box[1] + offset[1], *line.box[2:]],
        }
        for line in lines
    ]
    t = ocr.last
    (out / f"{name}.json").write_text(
        json.dumps({"find_ms": t.find_ms, "read_ms": t.read_ms, "lines": rows}, indent=1),
        encoding="utf-8",
    )
    print(f"\n{name}: {len(lines)} lines, find {t.find_ms:.0f} ms + read {t.read_ms:.0f} ms")
    for r in rows:
        x, y, w, h = r["box"]
        print(f"  {r['score']:.2f}  {r['text']!r:42}  x={x} y={y} w={w} h={h}")
    if find:
        m = best_match(lines, find)
        if m is None:
            print(f"  '{find}': not found")
        else:
            cx, cy = m.center
            print(f"  '{find}': {m.text!r} at x={cx + offset[0]} y={cy + offset[1]}")
    print(f"  saved to {out}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--image", help="a screenshot, or a folder of them, instead of the screen")
    ap.add_argument("--region", help="x,y,width,height: read only this part")
    ap.add_argument("--line", action="store_true", help="read the region as one line")
    ap.add_argument("--numbers", action="store_true", help="read only digits and . , % - +")
    ap.add_argument("--find", help="say where this text is")
    ap.add_argument("--delay", type=float, default=5, help="seconds before the first read")
    ap.add_argument("--shots", type=int, default=1, help="how many reads (0: until Ctrl+C)")
    ap.add_argument("--every", type=float, default=5, help="seconds between reads")
    ap.add_argument("--screen", type=int, default=0, help="which screen, 0 is the first")
    ap.add_argument("--max-side", type=int, default=1920, help="finder size; smaller is faster")
    ap.add_argument("--threads", type=int, default=2)
    args = ap.parse_args()
    if args.line and not args.region and not args.image:
        raise SystemExit("--line needs --region")

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])  # noqa: F841 - Qt needs one

    from dudecmd.ocr import capture
    from dudecmd.ocr.engine import NUMBERS, Ocr, installed

    if not installed():
        sys.exit("The OCR models aren't in models/ocr. Run: python tools/fetch_models.py ocr")
    ocr = Ocr(threads=args.threads)
    allowed = NUMBERS if args.numbers else None
    region = parse_region(args.region)
    out = ROOT / "out" / "ocr" / datetime.now().strftime("%Y-%m-%d_%H%M%S")

    def run(name: str, image, offset=(0, 0)) -> None:
        if args.line:
            line = ocr.read_line(image, allowed)
            print(f"{name}: {line.text!r}  sure {line.score:.2f}  ({ocr.last.read_ms:.0f} ms)")
            return
        lines = ocr.read(image, max_side=args.max_side, allowed=allowed)
        report(name, image, lines, ocr, out, offset, args.find)

    if args.image:
        src = Path(args.image)
        files = (
            sorted(p for p in src.iterdir() if p.suffix.lower() in PICTURES)
            if src.is_dir()
            else [src]
        )
        for f in files:
            image = capture.load(f)
            offset = (0, 0)
            if region:
                x, y, w, h = region
                image, offset = image[y : y + h, x : x + w], (x, y)
            run(f.stem, image, offset)
        return

    print(f"Reading in {args.delay:g} s. Switch to the game now. Ctrl+C stops.")
    time.sleep(args.delay)
    n = 0
    try:
        while args.shots == 0 or n < args.shots:
            n += 1
            t = time.perf_counter()
            image = capture.grab(region, args.screen)
            grab_ms = (time.perf_counter() - t) * 1000
            if image.size == 0 or not image.any():
                print("The picture came back black. Is the game in Borderless mode?")
            size = f"{image.shape[1]}x{image.shape[0]}"
            print(f"[{datetime.now():%H:%M:%S}] grabbed {size} in {grab_ms:.0f} ms")
            run(f"read-{n:03}", image, region[:2] if region else (0, 0))
            if args.shots == 0 or n < args.shots:
                time.sleep(max(0.0, args.every))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    main()
