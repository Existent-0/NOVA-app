"""Phrase conflict checks, run when a command is saved."""

from __future__ import annotations

from dataclasses import dataclass

from rapidfuzz import fuzz

from dudecmd.matching.normalize import DEFAULT_FILLERS, normalize

SIMILAR_THRESHOLD = 85.0
SIMILAR_WARNING = "These could get mixed up. Try wording that starts differently."
SHORT_WARNING = "One short word is easy to mishear. Two or three words work better."
SHORT_LETTERS = 6


def short_word_warning(phrase: str, fillers: tuple[str, ...] = ()) -> str:
    """One word under six letters is easy to mishear, so warn (but allow it)."""
    words = normalize(phrase, fillers or DEFAULT_FILLERS).split()
    if len(words) == 1 and len(words[0]) < SHORT_LETTERS:
        return SHORT_WARNING
    return ""


@dataclass(frozen=True)
class Conflict:
    blocking: bool  # True: identical phrase on another command (save is blocked)
    phrase: str
    other_command_id: str
    other_phrase: str
    score: float
    message: str


def _one_word_apart(a: str, b: str) -> bool:
    """ "deploy landing gear" vs "retract landing gear": same words but one.

    Fuzzy scores for such pairs are only ~75, yet a misheard first word fires the
    wrong command, so they get the warning too.
    """
    wa, wb = a.split(), b.split()
    return len(wa) == len(wb) >= 3 and sum(x != y for x, y in zip(wa, wb, strict=True)) == 1


def check_phrases(
    command_id: str,
    phrases: list[str],
    others: dict[str, list[str]],
    fillers: tuple[str, ...] = DEFAULT_FILLERS,
) -> list[Conflict]:
    """Compare a command's phrases against every other command's phrases."""
    out: list[Conflict] = []
    for p in phrases:
        np_ = normalize(p, fillers)
        if not np_:
            continue
        for oid, oplist in others.items():
            if oid == command_id:
                continue
            for op in oplist:
                no = normalize(op, fillers)
                if not no:
                    continue
                if np_ == no:
                    out.append(Conflict(True, p, oid, op, 100.0, "This phrase is already used."))
                    continue
                s = fuzz.ratio(np_, no)  # whole-phrase similarity, not partial
                if s >= SIMILAR_THRESHOLD or _one_word_apart(np_, no):
                    out.append(Conflict(False, p, oid, op, s, SIMILAR_WARNING))
    return out
