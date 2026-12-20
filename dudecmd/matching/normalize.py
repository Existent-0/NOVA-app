"""Normalization applied to transcripts and saved phrases alike.

* lowercase, strip punctuation
* spelled numbers -> digits ("shields to two" == "shields to 2")
* remove filler words (editable list)
* collapse whitespace
* optionally (stutter tolerance): drop repeated starts ("l l landing", "lan landing") and
  doubled words ("gear gear"), and a few more hesitation sounds
"""

from __future__ import annotations

import re
from functools import lru_cache

DEFAULT_FILLERS = ("uh", "um", "please", "okay")
HESITATIONS = ("er", "erm", "ah", "uhh", "umm", "hmm", "mm", "eh")

_UNITS = {
    "zero": 0,
    "oh": None,  # not a number on its own ("oh" is usually a word)
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
}
_TENS = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}

_PUNCT = re.compile(r"[^\w\s]")
_SPACE = re.compile(r"\s+")


def _under_100(words: list[str], i: int) -> tuple[int, int] | None:
    """Parse "twenty five" / "seven" / "twelve" at i -> (value, next index)."""
    if i >= len(words):
        return None
    w = words[i]
    if w in _TENS:
        value, j = _TENS[w], i + 1
        unit = _UNITS.get(words[j]) if j < len(words) else None
        if unit is not None and 0 < unit < 10:
            value, j = value + unit, j + 1
        return value, j
    if _UNITS.get(w) is not None:
        return _UNITS[w], i + 1
    return None


def _numbers_to_digits(words: list[str]) -> list[str]:
    """Convert runs like "twenty five", "one hundred and two", "two" to digits."""
    out: list[str] = []
    i = 0
    while i < len(words):
        parsed = _under_100(words, i)
        if parsed is None:
            out.append(words[i])
            i += 1
            continue
        value, j = parsed
        if j < len(words) and words[j] == "hundred" and 0 < value < 10:
            value, j = value * 100, j + 1
            k = j + 1 if j < len(words) and words[j] == "and" else j
            rest = _under_100(words, k)
            if rest is not None:
                value, j = value + rest[0], rest[1]
        out.append(str(value))
        i = j
    return out


def _smooth_stutter(words: list[str]) -> list[str]:
    """Drop short false starts that the next word begins with, and doubled words."""
    out: list[str] = []
    for i, w in enumerate(words):
        nxt = words[i + 1] if i + 1 < len(words) else ""
        if nxt and len(w) <= 3 and len(w) < len(nxt) and nxt.startswith(w) and w.isalpha():
            continue  # "l", "la", "lan" before "landing"
        if out and out[-1] == w:
            continue  # "gear gear"
        out.append(w)
    return out


def collapse_repeats(norm: str) -> str:
    """Speech recognition sometimes hears a command twice: "stealth stealth", "landing gear
    landing gear". Keep one copy of a phrase said over again, and of any doubled word."""
    words = norm.split()
    n = len(words)
    for size in range(1, n // 2 + 1):
        if n % size == 0 and words == words[:size] * (n // size):
            words = words[:size]
            break
    out = [w for i, w in enumerate(words) if i == 0 or w != words[i - 1]]
    return " ".join(out)


def normalize(
    text: str, fillers: tuple[str, ...] | list[str] = DEFAULT_FILLERS, stutter: bool = False
) -> str:
    """Lowercase words without punctuation, fillers or (with stutter) false starts, and
    numbers as digits. Cached: the same phrases are normalized after every attempt."""
    return _normalize(text, tuple(fillers), stutter)


@lru_cache(maxsize=8192)
def _normalize(text: str, fillers: tuple[str, ...], stutter: bool) -> str:
    t = text.lower().replace("-", " ").replace("_", " ")
    t = _PUNCT.sub(" ", t)
    words = _SPACE.sub(" ", t).strip().split(" ")
    filler_set = {f.lower() for f in fillers}
    if stutter:
        filler_set |= set(HESITATIONS)
    words = [w for w in words if w and w not in filler_set]
    if stutter:
        words = _smooth_stutter(words)
    words = _numbers_to_digits(words)
    return " ".join(words)
