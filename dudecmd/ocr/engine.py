"""Find and read text in a picture with the PP-OCRv5 mobile models.

Pictures are numpy arrays, height x width x 3, uint8, RGB. Boxes are (x, y, w, h) in the
picture's pixels. Text in Star Citizen's interface runs left to right, so boxes are upright
rectangles; the detector's slanted-box handling isn't needed.
"""

from __future__ import annotations

import math
import os
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np

DET_MODEL = "PP-OCRv5_mobile_det_onnx"
REC_MODEL = "en_PP-OCRv5_mobile_rec_onnx"
MODELS = (DET_MODEL, REC_MODEL)
SOURCE = "https://huggingface.co/PaddlePaddle/{name}/resolve/main/{file}"
FILES = ("inference.onnx", "inference.yml")

REC_HEIGHT = 48  # the reader sees every line 48 pixels tall
REC_MIN_WIDTH = 320
REC_BATCH = 8
DET_MULTIPLE = 32  # the finder needs sides that divide by 32
DET_THRESH = 0.3  # a pixel this sure is text
DET_BOX_THRESH = 0.6  # a box whose pixels average this sure is kept
DET_UNCLIP = 1.5  # the finder marks the middle of a line; this grows it to the whole line
DET_MIN_SIDE = 3
DET_MEAN = np.array([0.485, 0.456, 0.406], np.float32)  # in the model's BGR order
DET_STD = np.array([0.229, 0.224, 0.225], np.float32)

DIGITS = "0123456789"
NUMBERS = DIGITS + ".,%-+"


def models_dir() -> Path:
    from dudecmd.speech.engine import models_dir as root

    return root() / "ocr"


def installed(root: Path | None = None) -> bool:
    root = root or models_dir()
    return all((root / m / f).is_file() for m in MODELS for f in FILES)


def read_charset(yml: Path) -> list[str]:
    """The reader's characters, from the character_dict list in its inference.yml.
    Index 0 is CTC's blank and the last is a space, as PaddleOCR's decoder has them."""
    chars: list[str] = []
    inside = False
    for raw in yml.read_text(encoding="utf-8").splitlines():
        if raw.strip() == "character_dict:":
            inside = True
            continue
        if not inside:
            continue
        if not raw.startswith("  - "):
            break
        chars.append(_yaml_scalar(raw[4:]))
    if not chars:
        raise ValueError(f"no character_dict in {yml}")
    return ["", *chars, " "]


def _yaml_scalar(s: str) -> str:
    if len(s) >= 2 and s[0] == s[-1] == "'":
        return s[1:-1].replace("''", "'")
    if len(s) >= 2 and s[0] == s[-1] == '"':
        import json

        return json.loads(s)
    return s


@dataclass
class Line:
    text: str
    score: float  # 0..1, how sure the reader is, averaged over the characters it kept
    box: tuple[int, int, int, int] = (0, 0, 0, 0)

    @property
    def center(self) -> tuple[int, int]:
        x, y, w, h = self.box
        return x + w // 2, y + h // 2


@dataclass
class Timing:
    find_ms: float = 0.0
    read_ms: float = 0.0
    lines: int = 0


class Ocr:
    """Both models, loaded the first time they're needed. Safe to share across threads:
    onnxruntime sessions are, and loading is behind a lock."""

    def __init__(self, root: Path | None = None, threads: int = 2) -> None:
        self.root = root or models_dir()
        self.threads = threads
        self._lock = threading.Lock()
        self._det = None
        self._rec = None
        self._charset: list[str] | None = None
        self._run_options = None
        self.last = Timing()

    # -- loading --
    def _session(self, name: str):
        import onnxruntime as ort

        so = ort.SessionOptions()
        so.log_severity_level = 3  # the converted models warn about unused weights
        so.intra_op_num_threads = self.threads
        so.inter_op_num_threads = 1
        # Workers busy-wait after a run by default: ~17% of a pass's CPU for no speed here.
        so.add_session_config_entry("session.intra_op.allow_spinning", "0")
        path = str(self.root / name / "inference.onnx")
        if self._run_options is None:
            # onnxruntime keeps a scratch pool for speed. Left alone it stays as big as the
            # largest picture so far (700 MB after a 3440 x 1440 screen); this hands the
            # spare back after every run. Turning the pool off instead makes the first
            # read of every new line width several times slower.
            self._run_options = ort.RunOptions()
            self._run_options.add_run_config_entry("memory.enable_memory_arena_shrinkage", "cpu:0")
        return ort.InferenceSession(path, so, providers=["CPUExecutionProvider"])

    def _reader(self):
        with self._lock:
            if self._rec is None:
                self._charset = read_charset(self.root / REC_MODEL / "inference.yml")
                self._rec = self._session(REC_MODEL)
        return self._rec, self._charset

    def _finder(self):
        with self._lock:
            if self._det is None:
                self._det = self._session(DET_MODEL)
        return self._det

    # -- reading --
    def read_line(self, image: np.ndarray, allowed: str | None = None) -> Line:
        """Read one line of text that fills the picture, like a button or a value."""
        return self.read_lines([image], allowed)[0]

    def read_lines(self, images: list[np.ndarray], allowed: str | None = None) -> list[Line]:
        import time

        t = time.perf_counter()
        rec, charset = self._reader()
        keep = _allowed_mask(charset, allowed) if allowed else None
        out: list[Line | None] = [None] * len(images)
        order = sorted(range(len(images)), key=lambda i: _ratio(images[i]))
        for start in range(0, len(order), REC_BATCH):
            group = order[start : start + REC_BATCH]
            width = max(REC_MIN_WIDTH, *(_rec_width(images[i]) for i in group))
            batch = np.stack([_rec_input(images[i], width) for i in group])
            (probs,) = rec.run(None, {"x": batch}, self._run_options)
            for i, p in zip(group, probs, strict=True):
                text, score = ctc_decode(p, charset, keep)
                out[i] = Line(text, score, (0, 0, images[i].shape[1], images[i].shape[0]))
        self.last = Timing(read_ms=(time.perf_counter() - t) * 1000, lines=len(images))
        return [line for line in out if line is not None]

    def find(self, image: np.ndarray, max_side: int = 1920) -> list[tuple[int, int, int, int]]:
        """Boxes around the lines of text in a picture, top to bottom, left to right."""
        det = self._finder()
        x, (cw, ch) = _det_input(image, max_side)
        (prob,) = det.run(None, {"x": x}, self._run_options)
        h, w = image.shape[:2]
        boxes = []
        for bx, by, bw, bh in boxes_from_map(prob[0, 0], cw, ch):
            bw, bh = min(bw, w - bx), min(bh, h - by)  # nothing in the padding
            if bw >= DET_MIN_SIDE and bh >= DET_MIN_SIDE:
                boxes.append((bx, by, bw, bh))
        return sorted(boxes, key=lambda b: (round(b[1] / max(8, b[3])), b[0]))

    def read(
        self,
        image: np.ndarray,
        max_side: int = 1920,
        allowed: str | None = None,
        min_score: float = 0.5,
    ) -> list[Line]:
        """Every line of text in the picture, with where it is. Lines the reader is less
        sure of than min_score are left out: they're mostly specks and icons."""
        import time

        t = time.perf_counter()
        boxes = self.find(image, max_side)
        found = (time.perf_counter() - t) * 1000
        crops = [image[y : y + h, x : x + w] for x, y, w, h in boxes]
        lines = self.read_lines(crops, allowed) if crops else []
        read = self.last.read_ms if crops else 0.0
        for line, box in zip(lines, boxes, strict=True):
            line.box = box
        self.last = Timing(find_ms=found, read_ms=read, lines=len(lines))
        return [line for line in lines if line.text.strip() and line.score >= min_score]


def best_match(lines: list[Line], phrase: str, cutoff: float = 80) -> Line | None:
    """The line that reads most like the phrase (case and spacing ignored), if any is
    close enough. Partial matches count, so "accept" finds "ACCEPT CONTRACT"."""
    from rapidfuzz import fuzz

    want = " ".join(phrase.lower().split())
    best, best_score = None, cutoff
    for line in lines:
        got = " ".join(line.text.lower().split())
        if not got:
            continue
        score = max(fuzz.ratio(want, got), fuzz.partial_ratio(want, got) - 5)
        if score >= best_score:
            best, best_score = line, score
    return best


# -- the reader's input and output --
def _ratio(image: np.ndarray) -> float:
    return image.shape[1] / max(1, image.shape[0])


def _rec_width(image: np.ndarray) -> int:
    return max(1, math.ceil(REC_HEIGHT * _ratio(image)))


def _rec_input(image: np.ndarray, width: int) -> np.ndarray:
    w = min(width, _rec_width(image))
    small = resize(image, w, REC_HEIGHT).astype(np.float32)
    small = small[:, :, ::-1]  # RGB -> the model's BGR
    small = (small / 255.0 - 0.5) / 0.5
    out = np.zeros((3, REC_HEIGHT, width), np.float32)
    out[:, :, :w] = small.transpose(2, 0, 1)
    return out


def _allowed_mask(charset: list[str], allowed: str) -> np.ndarray:
    return np.array([i == 0 or c in allowed for i, c in enumerate(charset)])


def ctc_decode(
    probs: np.ndarray, charset: list[str], keep: np.ndarray | None = None
) -> tuple[str, float]:
    """Greedy CTC: the likeliest character at each step, repeats merged, blanks dropped."""
    if keep is not None:
        probs = np.where(keep, probs, 0.0)
    best = probs.argmax(axis=1)
    sure = probs.max(axis=1)
    chars, scores = [], []
    prev = -1
    for idx, s in zip(best, sure, strict=True):
        if idx != prev and idx != 0:
            chars.append(charset[idx] if idx < len(charset) else "")
            scores.append(float(s))
        prev = idx
    return "".join(chars), (sum(scores) / len(scores) if scores else 0.0)


# -- the finder's input and output --
DET_TRIM = 8  # px over a multiple of 32 that are trimmed rather than padded


def _fit(n: int) -> int:
    over = n % DET_MULTIPLE
    if over == 0:
        return n
    return n - over if over <= DET_TRIM and n > DET_MULTIPLE else n + DET_MULTIPLE - over


_DET_SCALE = (1.0 / (255.0 * DET_STD)).astype(np.float32)
_DET_SHIFT = (DET_MEAN / DET_STD).astype(np.float32)


def _det_input(image: np.ndarray, max_side: int) -> tuple[np.ndarray, tuple[int, int]]:
    """The finder's input, and the size in the picture's pixels its map covers. A picture
    that needn't shrink is padded out to sides that divide by 32, not stretched: no
    resize at all (it was most of a pass's time, for a few pixels)."""
    h, w = image.shape[:2]
    scale = min(1.0, max_side / max(h, w))
    if scale >= 1.0:
        # A few pixels over a multiple of 32 are trimmed (an edge sliver holds no whole
        # line); more are padded with black.
        nw, nh = (_fit(n) for n in (w, h))
        small = np.zeros((nh, nw, 3), np.uint8)
        small[: min(h, nh), : min(w, nw)] = image[:nh, :nw]
        covers = (nw, nh)
    else:
        nw = max(DET_MULTIPLE, round(w * scale / DET_MULTIPLE) * DET_MULTIPLE)
        nh = max(DET_MULTIPLE, round(h * scale / DET_MULTIPLE) * DET_MULTIPLE)
        small = resize(image, nw, nh)
        covers = (w, h)
    x = small[:, :, ::-1].astype(np.float32)  # RGB -> the model's BGR
    x *= _DET_SCALE
    x -= _DET_SHIFT
    return np.ascontiguousarray(x.transpose(2, 0, 1)[None]), covers


def boxes_from_map(prob: np.ndarray, width: int, height: int) -> list[tuple[int, int, int, int]]:
    """Upright boxes around each patch of text pixels in the finder's map, grown from the
    middle of the line to all of it, in the original picture's pixels."""
    sy = prob.shape[0] / height
    sx = prob.shape[1] / width
    boxes = []
    for y0, x0, y1, x1 in components(prob > DET_THRESH):
        w, h = x1 - x0, y1 - y0
        if min(w, h) < DET_MIN_SIDE:
            continue
        if float(prob[y0:y1, x0:x1].mean()) < DET_BOX_THRESH:
            continue
        grow = w * h * DET_UNCLIP / (2 * (w + h))
        bx0, by0 = (x0 - grow) / sx, (y0 - grow) / sy
        bx1, by1 = (x1 + grow) / sx, (y1 + grow) / sy
        bx0, by0 = max(0, int(bx0)), max(0, int(by0))
        bx1, by1 = min(width, math.ceil(bx1)), min(height, math.ceil(by1))
        if bx1 - bx0 >= DET_MIN_SIDE and by1 - by0 >= DET_MIN_SIDE:
            boxes.append((bx0, by0, bx1 - bx0, by1 - by0))
    return boxes


def components(mask: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Bounding boxes (y0, x0, y1, x1; ends exclusive) of the 8-connected patches of True
    in a 2-D mask. Works on runs along each row, so it's quick for text-shaped patches."""
    parent: list[int] = []
    bounds: list[list[int]] = []

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    prev: list[tuple[int, int, int]] = []  # (start, end, run id) on the row above
    padded = np.zeros((mask.shape[0], mask.shape[1] + 2), np.int8)
    padded[:, 1:-1] = mask
    edges = np.diff(padded, axis=1)
    for y in range(mask.shape[0]):
        starts = np.flatnonzero(edges[y] == 1)
        if not len(starts):
            prev = []
            continue
        ends = np.flatnonzero(edges[y] == -1)
        row = []
        j = 0
        for s, e in zip(starts.tolist(), ends.tolist(), strict=True):
            rid = len(parent)
            parent.append(rid)
            bounds.append([y, s, y + 1, e])
            # 8-connected: a run touches one above that overlaps it or meets it corner-on.
            while j < len(prev) and prev[j][1] < s:
                j += 1
            k = j
            while k < len(prev) and prev[k][0] <= e:
                a, b = root(rid), root(prev[k][2])
                if a != b:
                    parent[b] = a
                k += 1
            row.append((s, e, rid))
        prev = row
    merged: dict[int, list[int]] = {}
    for i, (y0, x0, y1, x1) in enumerate(bounds):
        r = root(i)
        m = merged.get(r)
        if m is None:
            merged[r] = [y0, x0, y1, x1]
        else:
            m[0], m[1] = min(m[0], y0), min(m[1], x0)
            m[2], m[3] = max(m[2], y1), max(m[3], x1)
    return [tuple(b) for b in merged.values()]


def resize(image: np.ndarray, width: int, height: int) -> np.ndarray:
    """Smooth resize of an H x W x 3 uint8 picture: Qt's (C++, several times quicker)
    when it's there, else numpy."""
    h, w = image.shape[:2]
    if (w, h) == (width, height):
        return image
    if image.ndim == 3 and image.shape[2] == 3:
        fast = _qt_resize(image, width, height)
        if fast is not None:
            return fast
    return _np_resize(image, width, height)


def _qt_resize(image: np.ndarray, width: int, height: int) -> np.ndarray | None:
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QImage
    except ImportError:
        return None
    src = np.ascontiguousarray(image)
    h, w = src.shape[:2]
    q = QImage(src.data, w, h, w * 3, QImage.Format.Format_RGB888)
    out = q.scaled(
        width,
        height,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    ).convertToFormat(QImage.Format.Format_RGB888)
    stride = out.bytesPerLine()
    buf = np.frombuffer(out.constBits(), np.uint8, count=stride * height)
    return buf.reshape(height, stride)[:, : width * 3].reshape(height, width, 3).copy()


def _np_resize(image: np.ndarray, width: int, height: int) -> np.ndarray:
    """Bilinear resize of an H x W x C uint8 picture, in numpy."""
    h, w = image.shape[:2]
    if (w, h) == (width, height):
        return image
    if width < w / 2 or height < h / 2:  # shrinking a lot: average blocks first
        fy, fx = max(1, h // height), max(1, w // width)
        if fy > 1 or fx > 1:
            hh, ww = (h // fy) * fy, (w // fx) * fx
            image = (
                image[:hh, :ww]
                .reshape(hh // fy, fy, ww // fx, fx, -1)
                .mean(axis=(1, 3))
                .astype(np.float32)
            )
            h, w = image.shape[:2]
    ys = (np.arange(height, dtype=np.float32) + 0.5) * (h / height) - 0.5
    xs = (np.arange(width, dtype=np.float32) + 0.5) * (w / width) - 0.5
    ys = np.clip(ys, 0, h - 1)
    xs = np.clip(xs, 0, w - 1)
    y0 = np.floor(ys).astype(np.int32)
    x0 = np.floor(xs).astype(np.int32)
    y1 = np.minimum(y0 + 1, h - 1)
    x1 = np.minimum(x0 + 1, w - 1)
    wy = (ys - y0)[:, None, None]
    wx = (xs - x0)[None, :, None]
    img = image.astype(np.float32)
    top = img[y0][:, x0] * (1 - wx) + img[y0][:, x1] * wx
    bottom = img[y1][:, x0] * (1 - wx) + img[y1][:, x1] * wx
    return np.clip(top * (1 - wy) + bottom * wy + 0.5, 0, 255).astype(np.uint8)


def default_threads() -> int:
    """Two threads: quick enough, and leaves the game its cores."""
    return min(2, os.cpu_count() or 1)
