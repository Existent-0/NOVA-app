"""Finding a piece of text in the game window, for a Sequence's Click Text and Wait for
Text steps.

Only while Optical Character Recognition is turned on (Settings), and only while Star
Citizen is the active window. Each look grabs the game window, reads every line of text
in it, and picks the line that reads most like the text wanted. Case, spacing, and
punctuation don't matter, and a letter or two the reader gets wrong still matches; a line
that only shares a word or two with it doesn't.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from dudecmd import system

CLOSE_ENOUGH = 85  # out of 100: how alike a line must read to count


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def match_score(want: str, got: str) -> float:
    """How alike two lines read, 0 to 100. The whole of `want` has to be there: a line
    with the text plus a little more (an arrow, a count) still scores high."""
    from rapidfuzz import fuzz

    a, b = _plain(want), _plain(got)
    if not a or not b:
        return 0.0
    if a == b:
        return 100.0
    score = fuzz.ratio(a, b)
    if f" {a} " in f" {b} ":  # every word, in order, with a little extra around it
        extra = len(b) - len(a)
        score = max(score, 95.0 - 2 * extra)  # a mark or two beside it, not more words
    return score


def best_line(lines, want: str):
    """The line that reads most like `want`, if any is close enough."""
    best, best_score = None, CLOSE_ENOUGH - 0.01
    for line in lines:
        s = match_score(want, line.text)
        if s > best_score:
            best, best_score = line, s
    return best


class TextFinder:
    """Looks for text in the game window. `engine` gives the OCR engine (or None while
    OCR is off); `hide` gives our own windows' ids, painted over before reading."""

    def __init__(self, engine: Callable[[], object], hide: Callable[[], tuple] = tuple) -> None:
        self.engine = engine
        self.hide = hide

    @property
    def ready(self) -> bool:
        return self.engine() is not None

    def find(self, text: str) -> tuple[int, int] | None:
        """Where on screen the middle of `text` is, or None if it isn't there (or the game
        isn't the active window)."""
        ocr = self.engine()
        if ocr is None:
            return None
        grabbed = system.grab_game_window(tuple(self.hide()))
        if grabbed is None:
            return None
        image, (ox, oy), _size = grabbed
        line = best_line(ocr.read(image), text)
        if line is None:
            return None
        cx, cy = line.center
        return ox + cx, oy + cy


HIT_PAD_PX = 6  # a click this close outside a line's box still counts as on it


def text_at(lines, x: int, y: int, max_len: int = 60) -> str | None:
    """The line of text at (x, y) in the picture, for recording a click as Click Text.

    None if the click wasn't on text, or the text wouldn't make a good step: too short,
    too long, or another line on screen reads like it (Click Text could pick that one)."""
    hits = []
    for line in lines:
        bx, by, bw, bh = line.box
        if (
            bx - HIT_PAD_PX <= x <= bx + bw + HIT_PAD_PX
            and by - HIT_PAD_PX <= y <= by + bh + HIT_PAD_PX
        ):
            hits.append(line)
    if not hits:
        return None
    hit = min(hits, key=lambda ln: ln.box[2] * ln.box[3])  # the smallest: the button, not a panel
    text = " ".join(hit.text.split())
    if len(_plain(text)) < 2 or len(text) > max_len:
        return None
    if sum(match_score(text, ln.text) >= CLOSE_ENOUGH for ln in lines) != 1:
        return None
    return text
