"""How well and how fast the OCR models read game-style text, on this PC.

    python tools/ocr_bench.py            # accuracy and speed on made-up game text
    python tools/ocr_bench.py --save     # also writes the test pictures to out/ocr-bench/

The pictures are drawn here: labels and numbers like Star Citizen's, in condensed
sci-fi fonts, small and large, with a glow, on dark noisy backgrounds. They stand in
for real screenshots until we have some; tools/ocr_try.py reads real ones.
"""

from __future__ import annotations

import argparse
import os
import random
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if sys.platform != "win32":  # Windows draws with its own fonts and opens no window anyway
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

LABELS = [
    "ACCEPT",
    "Request Landing",
    "QUANTUM TRAVEL",
    "Accept Offer",
    "RETRIEVE SHIP",
    "Store Ship",
    "Commodities",
    "SELL ALL",
    "CONFIRM",
    "Exit Seat",
    "Hangar 03",
    "Open Doors",
    "Quantanium (Raw)",
    "Hadanite",
    "Agricium (Ore)",
    "Laranite",
    "Bexalite",
    "Taranite",
    "Inert Materials",
    "Port Tressler",
    "Set Route",
    "Claim All",
]
NUMBERS = [
    "4,370",
    "3170",
    "12.35%",
    "8,620",
    "0.48",
    "1,700",
    "12,450",
    "32%",
    "145.21",
    "1,245,300",
    "3,385",
    "62.7",
]
FONTS = ["Saira SemiCondensed", "Bahnschrift SemiCondensed", "Segoe UI", "Lato"]
SIZES = [11, 13, 16, 20, 28]  # pixel heights; 11-13 is small HUD text at 1080p
COLORS = ["#E6F7FF", "#5FD3F3", "#F2B84B", "#9EE6A0", "#FFFFFF"]


def backdrop(w: int, h: int, rng: random.Random):
    """A dark, uneven, noisy background, like a cockpit or a station wall."""
    import numpy as np

    base = np.array([rng.randint(5, 35), rng.randint(10, 40), rng.randint(20, 55)], np.float32)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    shade = 1 + 0.6 * np.sin(xx / max(w, 1) * rng.uniform(1, 4) + yy / max(h, 1) * 2)
    img = base[None, None] * shade[..., None]
    img += np.random.default_rng(rng.randint(0, 1 << 30)).normal(0, 9, (h, w, 3))
    return np.clip(img, 0, 255).astype(np.uint8)


def draw(img, items, rng: random.Random, glow: bool = True):
    """Draws each (text, font, px, color, x, y) onto the picture."""
    import numpy as np
    from PySide6.QtGui import QColor, QFont, QImage, QPainter

    h, w = img.shape[:2]
    data = np.ascontiguousarray(img)
    qimg = QImage(data.data, w, h, w * 3, QImage.Format.Format_RGB888).copy()
    p = QPainter(qimg)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    for text, family, px, color, x, y in items:
        f = QFont(family)
        f.setPixelSize(px)
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, rng.choice([100, 100, 106]))
        p.setFont(f)
        if glow:
            c = QColor(color)
            c.setAlpha(40)
            p.setPen(c)
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                p.drawText(x + dx, y + dy, text)
        p.setPen(QColor(color))
        p.drawText(x, y, text)
    p.end()
    from dudecmd.ocr.capture import from_qimage

    return from_qimage(qimg)


def text_size(text: str, family: str, px: int) -> tuple[int, int, int]:
    from PySide6.QtGui import QFont, QFontMetrics

    f = QFont(family)
    f.setPixelSize(px)
    m = QFontMetrics(f)
    return m.horizontalAdvance(text), m.ascent(), m.descent()


def cer(want: str, got: str) -> float:
    from rapidfuzz.distance import Levenshtein

    return Levenshtein.distance(want, got) / max(1, len(want))


def same(want: str, got: str) -> bool:
    return " ".join(want.split()) == " ".join(got.split())


def squash(text: str) -> str:
    """Lower case, no spaces: how a button name is matched."""
    return "".join(text.lower().split())


def line_samples(rng: random.Random):
    """One crop per (text, font, size): the text with a few pixels round it, as you'd
    get by cutting out a button or a value you know the place of."""
    out = []
    for text in LABELS + NUMBERS:
        for family in FONTS:
            for px in SIZES:
                w, asc, desc = text_size(text, family, px)
                pad = rng.randint(3, 8)
                img = backdrop(w + 2 * pad, asc + desc + 2 * pad, rng)
                img = draw(img, [(text, family, px, rng.choice(COLORS), pad, pad + asc)], rng)
                out.append((text, family, px, img))
    return out


def screen_sample(rng: random.Random, width=1920, height=1080):
    """A made-up 1080p screen with labels and numbers scattered on it."""
    img = backdrop(width, height, rng)
    items, want = [], []
    taken: list[tuple[int, int, int, int]] = []
    pool = LABELS + NUMBERS
    rng.shuffle(pool)
    for text in pool:
        family, px = rng.choice(FONTS), rng.choice(SIZES[1:])
        w, asc, desc = text_size(text, family, px)
        for _ in range(50):
            x, y = rng.randint(20, width - w - 20), rng.randint(20, height - asc - desc - 20)
            box = (x - 12, y - 12, w + 24, asc + desc + 24)
            if not any(_overlap(box, t) for t in taken):
                taken.append(box)
                items.append((text, family, px, rng.choice(COLORS), x, y + asc))
                want.append((text, family, px))
                break
    return draw(img, items, rng), want


def _overlap(a, b) -> bool:
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def memory_mb() -> float | None:
    if sys.platform != "win32":
        try:
            import resource

            return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
        except ImportError:
            return None
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    c = Counters()
    c.cb = ctypes.sizeof(c)
    get = ctypes.windll.psapi.GetProcessMemoryInfo
    get.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    me = ctypes.windll.kernel32.GetCurrentProcess
    me.restype = wintypes.HANDLE
    if not get(me(), ctypes.byref(c), c.cb):
        return None
    return c.WorkingSetSize / 1e6


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", action="store_true", help="write the pictures to out/ocr-bench/")
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    for f in (ROOT / "themes" / "void" / "fonts").glob("*.ttf"):
        QFontDatabase.addApplicationFont(str(f))
    del app
    have = set(QFontDatabase.families())
    for family in FONTS:
        if family not in have:
            print(f"(No {family} on this PC: Qt draws that row in a stand-in font.)")

    from dudecmd.ocr.engine import NUMBERS as NUMBER_CHARS
    from dudecmd.ocr.engine import Ocr, best_match, installed

    if not installed():
        sys.exit("The OCR models aren't in models/ocr. Run: python tools/fetch_models.py ocr")
    rng = random.Random(args.seed)
    before = memory_mb()
    ocr = Ocr(threads=args.threads)
    t = time.perf_counter()
    ocr._reader()
    ocr._finder()
    load_ms = (time.perf_counter() - t) * 1000
    loaded = memory_mb()

    # 1. Reading a known spot: one line at a time.
    samples = line_samples(rng)
    rows = []
    times = []
    for text, family, px, img in samples:
        allowed = NUMBER_CHARS if text in NUMBERS else None
        t = time.perf_counter()
        line = ocr.read_line(img, allowed)
        times.append((time.perf_counter() - t) * 1000)
        rows.append((text, family, px, line.text, line.score))
    print(f"Threads: {args.threads}.  Load both models: {load_ms:.0f} ms")
    if before and loaded:
        print(f"Memory: {before:.0f} MB before, {loaded:.0f} MB with both models loaded")
    print()
    print(f"Reading a known spot: {len(rows)} crops")
    ok = sum(same(w, g) for w, _, _, g, _ in rows)
    print(f"  exactly right: {ok}/{len(rows)} ({ok / len(rows):.1%})")
    loose = sum(squash(w) == squash(g) for w, _, _, g, _ in rows)
    print(
        f"  right if capitals and spaces don't count: {loose}/{len(rows)} ({loose / len(rows):.1%})"
    )
    for kind, pool in (("labels", LABELS), ("numbers", NUMBERS)):
        part = [r for r in rows if r[0] in pool]
        good = sum(same(r[0], r[3]) for r in part)
        print(f"    {kind}: {good}/{len(part)} exactly right")
    print(f"  characters wrong: {statistics.mean(cer(w, g) for w, _, _, g, _ in rows):.2%}")
    print(f"  time per read: median {statistics.median(times):.1f} ms, worst {max(times):.1f} ms")
    for label, pick in (("size", 2), ("font", 1)):
        groups: dict = {}
        for r in rows:
            groups.setdefault(r[pick], []).append(same(r[0], r[3]))
        print(
            f"  by {label}: "
            + ", ".join(
                f"{k}{'px' if pick == 2 else ''} {sum(v) / len(v):.0%}" for k, v in groups.items()
            )
        )
    misses = [r for r in rows if squash(r[0]) != squash(r[3])]
    if misses:
        print("  misses that capitals and spaces don't explain (wanted -> read):")
        for w, fam, px, g, s in misses[:25]:
            print(f"    {w!r} -> {g!r}  [{fam}, {px}px, sure {s:.2f}]")
        if len(misses) > 25:
            print(f"    ... and {len(misses) - 25} more")
    print()

    # 2. Finding text anywhere on a 1080p screen, then reading it.
    found_rows = []
    for max_side in (1920, 1280, 960):
        hits, total, find_t, read_t = 0, 0, [], []
        for n in range(4):
            img, want = screen_sample(random.Random(args.seed * 100 + n))
            if args.save and max_side == 1920:
                from dudecmd.ocr.capture import save

                out = ROOT / "out" / "ocr-bench"
                out.mkdir(parents=True, exist_ok=True)
                save(img, out / f"screen-{n}.png")
            lines = ocr.read(img, max_side=max_side)
            find_t.append(ocr.last.find_ms)
            read_t.append(ocr.last.read_ms)
            for text, _family, _px in want:
                total += 1
                m = best_match(lines, text, cutoff=90)
                hits += bool(m and same(text, m.text) or m and text in m.text)
        found_rows.append(
            (max_side, hits, total, statistics.median(find_t), statistics.median(read_t))
        )
    print("Finding and reading everything on a made-up 1080p screen (4 screens):")
    for max_side, hits, total, ft, rt in found_rows:
        print(
            f"  finder at {max_side:>4}px: found and read {hits}/{total} ({hits / total:.0%}); "
            f"find {ft:.0f} ms + read {rt:.0f} ms"
        )
    after = memory_mb()
    if after:
        print(f"\nMemory after the full-screen runs: {after:.0f} MB")


if __name__ == "__main__":
    main()
