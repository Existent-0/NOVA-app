"""Known Game.log lines to typed events. The patterns live in patterns.json."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

PATTERNS_FILE = Path(__file__).with_name("patterns.json")

# Lines start with the time in angle brackets: <2026-12-01T20:15:03.123Z>
_TIME = re.compile(r"^<(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?)Z?>")
ZERO_ID = re.compile(r"^[0-]+$")


@dataclass(frozen=True)
class Pattern:
    name: str
    regex: re.Pattern[str]
    expect_within_min: float | None = None
    # Only expected once a line like this shows up: mission activity proves the session
    # reached the game, so a missing pattern then means the format moved.
    expect_if: re.Pattern[str] | None = None


@dataclass(frozen=True)
class Event:
    kind: str
    time: datetime | None
    fields: dict[str, str] = field(default_factory=dict)
    line_no: int = 0

    @property
    def mission_id(self) -> str | None:
        """None when the line has no id, or the all-zero id shares are reported with."""
        mid = self.fields.get("mission_id")
        return None if not mid or ZERO_ID.match(mid) else mid.lower()


def load_patterns(path: Path = PATTERNS_FILE) -> tuple[list[Pattern], dict]:
    """The patterns and the file's header (version, verified)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    patterns = [
        Pattern(
            p["name"],
            re.compile(p["regex"]),
            p.get("expect_within_min"),
            re.compile(p["expect_if"]) if p.get("expect_if") else None,
        )
        for p in data["patterns"]
    ]
    header = {k: v for k, v in data.items() if k != "patterns"}
    return patterns, header


def line_time(line: str) -> datetime | None:
    m = _TIME.match(line)
    if not m:
        return None
    try:
        return datetime.fromisoformat(m.group(1)).replace(tzinfo=UTC)
    except ValueError:
        return None


class Parser:
    """Each line is tried against every pattern; the most specific (first listed after the
    catch-all) wins, and the catch-all counts as seen either way."""

    def __init__(self, patterns: list[Pattern] | None = None) -> None:
        self.patterns = patterns if patterns is not None else load_patterns()[0]
        self.seen: dict[str, int] = {p.name: 0 for p in self.patterns}
        self.triggered: set[str] = set()
        self.first_time: datetime | None = None
        self.last_time: datetime | None = None
        self.line_no = 0

    def reset(self) -> None:
        """A new session (the game recreated the log)."""
        self.seen = dict.fromkeys(self.seen, 0)
        self.triggered = set()
        self.first_time = self.last_time = None
        self.line_no = 0

    def feed(self, line: str) -> Event | None:
        self.line_no += 1
        line = line.rstrip("\r\n")
        when = line_time(line)
        if when:
            self.first_time = self.first_time or when
            self.last_time = when
        best: Event | None = None
        for p in self.patterns:
            if p.expect_if is not None and p.name not in self.triggered:
                if p.expect_if.search(line):
                    self.triggered.add(p.name)
            m = p.regex.search(line)
            if not m:
                continue
            self.seen[p.name] += 1
            fields = {k: v.strip() for k, v in m.groupdict().items() if v}
            event = Event(p.name, when, fields, self.line_no)
            if best is None or len(event.fields) > len(best.fields) or best.kind == "notification":
                best = event
        return best

    def feed_all(self, lines) -> list[Event]:
        return [e for line in lines if (e := self.feed(line)) is not None]

    def missing(self) -> list[str]:
        """Patterns expected by now that haven't matched: quiet warnings for Diagnostics."""
        if self.first_time is None or self.last_time is None:
            return []
        minutes = (self.last_time - self.first_time).total_seconds() / 60
        return [
            p.name
            for p in self.patterns
            if p.expect_within_min is not None
            and minutes >= p.expect_within_min
            and (p.expect_if is None or p.name in self.triggered)
            and not self.seen[p.name]
        ]
