"""What a mobiGlas contract page says, from the lines the screen reader found on it.

The page's PRIMARY OBJECTIVES list says, word for word, what the log's "New Objective"
lines say: "Deliver 0/23 SCU of Aluminum to Everus Harbor above Hurston." So the board
reads them the same way. The list wraps long lines and can scroll; each pass gives what's
in view, and the reads add up.

Where things are is measured from the PRIMARY OBJECTIVES heading, in heading heights
and widths, so it holds whatever the screen size and wherever the hologram sits: the
objectives run below it, the contract's title sits up and to its left. (From five 3440 x
1440 screenshots: the heading 363 x 37 px; the list to 2 heading widths right and 18
heights down; the title 2 widths left, 1 to 4.6 heights up.)

The Details text beside it says things like "8 SCU or smaller": a box size, not an
amount. It isn't read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

HEADING = "PRIMARY OBJECTIVES"
# Boxes shaped like the heading, as a share of the window's height and width to height.
HEADING_HEIGHT = (0.016, 0.034)
HEADING_SHAPE = (7.0, 13.0)
# (left, top, right, bottom) from the heading's top left, in its widths (x) and heights (y).
OBJECTIVES = (-0.1, 1.0, 2.4, 17.0)
TITLE = (-2.15, -4.7, -0.02, -0.8)

_WORDS = r"(?:deliver|collect|pick ?up|drop ?off|transport|retrieve|bring)\b"
_STARTS = re.compile("^" + _WORDS, re.I)
# A bullet the reader took for a letter ("D Collect..."), at a row's start or mid-row.
_BULLET_WORD = re.compile(r"(^|[.:;]\s+)\S{1,2}\s+(?=" + _WORDS + ")", re.I)
_SPLIT = re.compile(r"(?<=\.)\s+(?=" + _WORDS + ")", re.I)
_BULLET = re.compile(r"^[\W_]+|^[oO◇◆]\s+(?=[A-Z])")


@dataclass
class Offer:
    """One contract page as read: its title and every objective seen on it so far."""

    title: str
    objectives: list[str] = field(default_factory=list)
    at: float = 0.0  # time.monotonic() of the last read

    def add(self, more: list[str]) -> bool:
        new = [o for o in more if o not in self.objectives]
        self.objectives += new
        return bool(new)


def is_heading(text: str) -> bool:
    plain = re.sub(r"[^A-Z]", "", text.upper())
    return plain in ("PRIMARYOBJECTIVES", "PRIMARYOBJECTIVE") or (
        plain.startswith("PRIMARY") and plain.endswith("OBJECTIVES")
    )


def heading_like(box, window_height: int) -> bool:
    _x, _y, w, h = box
    lo, hi = HEADING_HEIGHT
    return h > 0 and HEADING_SHAPE[0] <= w / h <= HEADING_SHAPE[1] and lo <= h / window_height <= hi


def region(heading, part) -> tuple[int, int, int, int]:
    """(x, y, w, h) in the same pixels as the heading's box."""
    x, y, w, h = heading
    left, top, right, bottom = part
    x0, y0 = round(x + left * w), round(y + top * h)
    return x0, y0, max(1, round(x + right * w) - x0), max(1, round(y + bottom * h) - y0)


def rows(lines) -> list[str]:
    """Lines of text (each with .text and .box) as rows top to bottom, each row's pieces
    joined left to right."""
    items = sorted((ln for ln in lines if ln.text.strip()), key=lambda ln: ln.box[1])
    out: list[list] = []
    for ln in items:
        mid = ln.box[1] + ln.box[3] / 2
        if out:
            last = out[-1][-1]
            if abs(mid - (last.box[1] + last.box[3] / 2)) < last.box[3] * 0.5:
                out[-1].append(ln)
                continue
        out.append([ln])
    return [" ".join(p.text.strip() for p in sorted(r, key=lambda ln: ln.box[0])) for r in out]


def _clean(text: str) -> str:
    text = _BULLET.sub("", text.strip()).strip()
    text = _BULLET_WORD.sub(lambda m: m.group(1), text)
    # Roman numerals the reader spells with l and |: "Pyro lI" is Pyro II.
    text = re.sub(r"(?<=\s)[lI|]{2,3}\b", lambda m: "I" * len(m.group()), text)
    text = re.sub(r"(?<![A-Za-z])[Oo](?=\s*/\s*\d)", "0", text)  # "O/23": the reader's 0
    text = re.sub(r"(?<=/)\s*[Oo](?=\d)|(?<=\d)[Oo](?=\d|\s*SCU)", "0", text)
    text = re.sub(r"\s*/\s*", "/", text)
    return " ".join(text.split())


def objectives(lines) -> list[str]:
    """The objectives under the heading, each a whole sentence, wrapped lines joined."""
    out: list[str] = []
    for row in rows(lines):
        text = _clean(row)
        if not text:
            continue
        # A row can hold two objectives when a bullet read as a letter: split them.
        for part in _SPLIT.split(text):
            part = _drop_button(part)
            if not part:
                continue
            if _STARTS.match(part):
                out.append(part)
            elif out:
                out[-1] += " " + part
            # else: a stray line above the first objective
    return [o.rstrip(" .") for o in out]


def _drop_button(text: str) -> str:
    """Without a trailing "ACCEPT OFFER" (capitals only: never part of a sentence)."""
    words = text.split()
    while words and len(re.sub(r"[^A-Za-z]", "", words[-1])) >= 4 and words[-1].isupper():
        if words[-1] == "SCU":
            break
        words.pop()
    return " ".join(words)


def title(lines) -> str:
    """The contract's title, its rows joined, without the [BP]* marks."""
    text = " ".join(rows(lines))
    text = re.sub(r"\[\s*BP\s*\]\s*\*?", "", text)
    return " ".join(text.replace("*", " ").split())
