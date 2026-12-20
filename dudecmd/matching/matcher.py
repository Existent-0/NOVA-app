"""Match a transcript to a saved phrase.

Scoring uses RapidFuzz's full-phrase ratio rather than its weighted ratio (WRatio):
WRatio's partial matching let a short phrase match inside unrelated speech ("power down
the ship" scored 86 against "power on"); the plain ratio scores that 59.

Accept only when the best phrase is strong (score >= threshold) and clearly ahead of the
best phrase belonging to a *different* command (margin >= 8). Exact matches after
normalization are accepted at once. Anything else is a reject ("repeat").
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rapidfuzz import fuzz

from dudecmd.matching.normalize import DEFAULT_FILLERS, collapse_repeats, normalize

PRESETS = {"strict": 90.0, "normal": 85.0, "loose": 78.0}
DEFAULT_MARGIN = 8.0
PATIENT = 70.0  # Accessibility › Patient listening: gentler, with a smaller margin
PATIENT_MARGIN = 6.0
# Per-phrase overrides (Command Editor › right-click a phrase).
STRICT_PHRASE = 92.0
RELAXED_DROP = 10.0  # a relaxed phrase needs this much less than the usual threshold
RELAXED_FLOOR = 60.0


@dataclass(frozen=True)
class PhraseEntry:
    command_id: str
    phrase: str  # as the user typed it
    normalized: str
    mode: str = ""  # "" | strict | relaxed


@dataclass
class MatchResult:
    transcript: str
    normalized: str
    accepted: bool
    command_id: str | None = None
    phrase: str | None = None
    score: float = 0.0
    runner_up_id: str | None = None
    runner_up_score: float = 0.0
    reason: str = ""

    def summary(self) -> str:
        if self.accepted:
            return f"{self.command_id} ({self.score:.0f})"
        return f"no match: {self.reason}"


@dataclass
class Matcher:
    threshold: float = PRESETS["normal"]
    margin: float = DEFAULT_MARGIN
    fillers: tuple[str, ...] = DEFAULT_FILLERS
    entries: list[PhraseEntry] = field(default_factory=list)
    stutter: bool = False  # Accessibility: smooth over false starts and doubled words

    def set_phrases(
        self, phrases: dict[str, list[str]], modes: dict[str, dict[str, str]] | None = None
    ) -> None:
        """phrases: command_id -> phrases (disabled commands should be left out).
        modes: command_id -> {phrase: "strict" | "relaxed"} for per-phrase matching."""
        modes = modes or {}
        self._phrases, self._modes = phrases, modes
        self.entries = [
            PhraseEntry(
                cid, p, normalize(p, self.fillers, self.stutter), modes.get(cid, {}).get(p, "")
            )
            for cid, plist in phrases.items()
            for p in plist
            if normalize(p, self.fillers, self.stutter)
        ]

    def set_stutter(self, on: bool) -> None:
        if on != self.stutter:
            self.stutter = on
            self.set_phrases(getattr(self, "_phrases", {}), getattr(self, "_modes", {}))

    def needs(self, mode: str) -> float:
        """The score a phrase with this per-phrase mode needs."""
        if mode == "strict":
            return max(self.threshold, STRICT_PHRASE)
        if mode == "relaxed":
            return max(RELAXED_FLOOR, self.threshold - RELAXED_DROP)
        return self.threshold

    def match(self, transcript: str) -> MatchResult:
        norm = normalize(transcript, self.fillers, self.stutter)
        result = self._match(transcript, norm)
        if not result.accepted:
            # Heard twice ("stealth, stealth")? Try it once, unless it's saved that way.
            once = collapse_repeats(norm)
            if once and once != norm:
                again = self._match(transcript, once)
                if again.accepted:
                    again.reason += ", heard twice"
                    return again
        return result

    def _match(self, transcript: str, norm: str) -> MatchResult:
        if not norm:
            return MatchResult(transcript, norm, False, reason="empty transcript")
        if not self.entries:
            return MatchResult(transcript, norm, False, reason="no phrases saved")

        exact = {e.command_id for e in self.entries if e.normalized == norm}
        if len(exact) == 1:
            cid = next(iter(exact))
            phrase = next(e.phrase for e in self.entries if e.normalized == norm)
            return MatchResult(transcript, norm, True, cid, phrase, 100.0, reason="exact")

        # Best score per command.
        best: dict[str, tuple[float, str, str]] = {}
        for e in self.entries:
            s = fuzz.ratio(norm, e.normalized)
            if e.command_id not in best or s > best[e.command_id][0]:
                best[e.command_id] = (s, e.phrase, e.mode)
        ranked = sorted(best.items(), key=lambda kv: kv[1][0], reverse=True)
        top_id, (top_score, top_phrase, top_mode) = ranked[0]
        needs = self.needs(top_mode)
        ru_id, ru_score = (ranked[1][0], ranked[1][1][0]) if len(ranked) > 1 else (None, 0.0)
        result = MatchResult(
            transcript, norm, False, top_id, top_phrase, top_score, ru_id, ru_score
        )
        if len(exact) > 1:
            result.reason = "phrase is saved on several commands"
        elif top_score < needs:
            result.reason = f"only a {top_score:.0f}% match, needs {needs:.0f}%"
        elif top_score - ru_score < self.margin:
            result.reason = f"too close to {ru_id} ({ru_score:.0f}% match)"
        else:
            result.accepted = True
            result.reason = "fuzzy"
        # A rejected result still names the top candidate, for the activity log.
        return result
