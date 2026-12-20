"""Phrase coach: practical tips drawn from what the Diagnostics page has heard this session.

Helpful, not naggy: a tip needs a pattern, never one bad try. A phrase is only offered when
the same command came close twice, or when it missed and then ran on the next try (so we
know what you meant). Two commands only "sound alike" after two close calls. Nothing is
said about phrases you haven't had trouble with.

Pure logic so it can be tested without a window. Each tip may carry one fix the user can
apply with a click (adding what was heard as another phrase). Every tip has a stable key,
so a dismissed tip stays dismissed.
"""

from __future__ import annotations

import statistics
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from dudecmd.matching.conflicts import check_phrases, short_word_warning
from dudecmd.matching.normalize import normalize

NEAR_MISS_MIN = 55.0  # below this, what was heard probably wasn't meant for that command
ALIKE_GAP = 8.0  # a runner-up this close behind the winner means two commands sound alike
SLOW_MS = 900.0
MAX_TIPS = 3
RETRY = 2  # a miss, then the same command runs within this many tries: you meant it
SILENT_MIN = 3  # empty attempts out of the last ten before mentioning the microphone
SLOW_MIN = 5  # commands timed before saying they're slow


@dataclass(frozen=True)
class Tip:
    text: str
    # ("add_phrase", command id, phrase) or None
    fix: tuple[str, str, str] | None = None
    fix_label: str = ""
    key: str = ""  # stays the same for the same advice, for dismissing it


def coach(
    entries: Iterable,
    phrases: dict[str, list[str]],
    label_of: Callable[[str], str],
    fillers: tuple[str, ...] = (),
    dismissed: Iterable[str] = (),
    light: bool = False,
) -> list[Tip]:
    """Tips for the latest attempts, most useful first. `phrases` is every command's and
    sequence's phrases by id; `label_of` names a command id."""
    entries = list(entries)
    dismissed = set(dismissed)
    tips: list[Tip] = []
    used = {normalize(p, fillers) for ps in phrases.values() for p in ps}

    # 1. Near misses: what you said came close to a command but didn't run it, and it
    # wasn't a one-off.
    misses: dict[tuple[str, str], list[int]] = {}  # (command, wording) -> where
    per_cmd: dict[str, int] = {}
    heard_as: dict[tuple[str, str], str] = {}
    for i, e in enumerate(entries):
        heard = (e.transcript or "").strip().rstrip(".!?")
        cid = getattr(e, "command_id", None)
        if getattr(e, "accepted", False) or not heard or not cid or e.score < NEAR_MISS_MIN:
            continue
        norm = normalize(heard, fillers)
        if not norm or norm in used:
            continue
        misses.setdefault((cid, norm), []).append(i)
        heard_as[(cid, norm)] = heard
        per_cmd[cid] = per_cmd.get(cid, 0) + 1

    def rescued(cid: str, at: list[int]) -> bool:
        """Missed, then the same command ran within the next couple of tries."""
        for i in at:
            for e in entries[i + 1 : i + 1 + RETRY]:
                if getattr(e, "accepted", False) and getattr(e, "command_id", None) == cid:
                    return True
        return False

    offered = 0
    for (cid, norm), at in sorted(misses.items(), key=lambda kv: -kv[1][-1]):  # newest first
        key = f"near:{cid}:{norm}"
        if key in dismissed or offered >= 2:
            continue
        again = rescued(cid, at)
        if not again and len(at) < 2 and per_cmd.get(cid, 0) < 2:
            continue  # one miss is just a miss
        heard = heard_as[(cid, norm)]
        others = {k: v for k, v in phrases.items() if k != cid}
        if any(c.blocking for c in check_phrases(cid, [heard], others, fillers)):
            continue
        name = label_of(cid)
        if again:
            why = f"“{heard}” didn't run, but {name} did when you said it again."
        else:
            why = f"“{heard}” came close to {name} but didn't run it."
        tips.append(
            Tip(
                f"{why} If that's how you naturally say it, add it as another phrase.",
                ("add_phrase", cid, heard.lower()),
                f"Add “{heard.lower()}” to {name}",
                key,
            )
        )
        offered += 1

    # 2. Two commands that sound alike to the recognizer: close calls, more than once.
    close: dict[frozenset, list] = {}
    for e in entries:
        cid, rid = getattr(e, "command_id", None), getattr(e, "runner_up_id", None)
        if not cid or not rid or cid == rid:
            continue
        if e.score - getattr(e, "runner_up_score", 0.0) > ALIKE_GAP:
            continue
        close.setdefault(frozenset((cid, rid)), []).append(e)
    for pair, hits in close.items():
        key = "alike:" + "|".join(sorted(pair))
        if len(hits) < 2 or key in dismissed:
            continue
        e = hits[-1]
        tips.append(
            Tip(
                f"{label_of(e.command_id)} and {label_of(e.runner_up_id)} keep sounding alike "
                "to the recognizer. Giving one of them a phrase that starts differently will "
                "make both more reliable.",
                key=key,
            )
        )
        break

    # 3. Nothing heard.
    silent = [e for e in entries[-10:] if not (e.transcript or "").strip()]
    if len(silent) >= SILENT_MIN and "silent" not in dismissed:
        tips.append(
            Tip(
                "A few attempts didn't pick up any words. Watch the microphone level while "
                "you speak, and keep holding push-to-talk until you've finished the phrase.",
                key="silent",
            )
        )

    # 4. Slow commands.
    lat = [e.latency_ms for e in entries if getattr(e, "ok", False) and e.latency_ms]
    slow = len(lat) >= SLOW_MIN and statistics.median(lat) > SLOW_MS
    if slow and not light and "slow" not in dismissed:  # (on Light already: nothing to suggest)
        tips.append(
            Tip(
                "Commands are taking a while to reach the game. The Light speech model in "
                "Settings › Voice is quicker, and just as good for short phrases.",
                key="slow",
            )
        )

    # 5. Short single-word phrases, only for commands you've had trouble with.
    trouble = [
        e.command_id
        for e in entries
        if getattr(e, "command_id", None) and not getattr(e, "accepted", False)
    ]
    for cid in dict.fromkeys(reversed(trouble)):
        ps = phrases.get(cid, [])
        short = next(
            (
                p
                for p in ps
                if short_word_warning(p, fillers) and f"short:{cid}:{p}" not in dismissed
            ),
            None,
        )
        if short:
            tips.append(
                Tip(
                    f"“{short}” ({label_of(cid)}) is one short word, which is easy to mishear. "
                    "Two or three words work better.",
                    key=f"short:{cid}:{short}",
                )
            )
            break
    return tips[:MAX_TIPS]
