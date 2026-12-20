"""Open Mic wake phrase: "computer, landing gear" only acts on what follows "computer".

The speech model doesn't always write the wake phrase the same way ("hey void" can come
out as "a void" or "hey, voids"), so the start of what was heard is compared loosely, a
word more or less included.
"""

from __future__ import annotations

from rapidfuzz import fuzz

from dudecmd.matching.normalize import DEFAULT_FILLERS, normalize

WAKE_MIN_SCORE = 80.0  # how close the start of what was heard must be to the wake phrase
FIRST_WORD_MIN = 70.0


def split_wake(text: str, wake: str, fillers=DEFAULT_FILLERS) -> tuple[bool, str]:
    """(heard the wake phrase at the start, the words after it)."""
    w = normalize(wake, fillers) or normalize(wake, ())
    t = normalize(text, fillers) if normalize(wake, fillers) else normalize(text, ())
    if not w or not t:
        return False, ""
    wake_words, words = w.split(" "), t.split(" ")
    n = len(wake_words)
    best, best_k = 0.0, 0
    for k in range(max(1, n - 1), min(len(words), n + 1) + 1):
        score = fuzz.ratio(" ".join(words[:k]), w)
        if score > best:
            best, best_k = score, k
    # The first word has to look like the wake phrase's first word too, so "I compute…"
    # doesn't pass for "computer".
    if best < WAKE_MIN_SCORE or fuzz.ratio(words[0], wake_words[0]) < FIRST_WORD_MIN:
        return False, ""
    return True, " ".join(words[best_k:])


def split_wake_any(text: str, wakes, fillers=DEFAULT_FILLERS) -> tuple[bool, str]:
    """split_wake for several wake phrases ("computer", "ship"): whichever was said. Where
    more than one fits ("ship" and "hey ship"), the one that takes up more of it wins."""
    best: tuple[bool, str] = (False, "")
    for wake in wakes:
        heard, rest = split_wake(text, wake, fillers)
        if heard and (not best[0] or len(rest) < len(best[1])):
            best = (True, rest)
    return best
