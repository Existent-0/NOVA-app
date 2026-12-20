"""After a game patch: do the Game.log patterns in dudecmd/gamelog/patterns.json still match?

    python tools/check_gamelog.py              # Game.log and logbackups/ from your settings
    python tools/check_gamelog.py "D:/Games/StarCitizen/LIVE"
    python tools/check_gamelog.py some.log other.log

Read-only: logs are opened for reading and nothing is written or sent anywhere. Prints how
many lines each pattern matched, then the contracts it pieced together. A pattern with no
matches across a session that took contracts has probably changed.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _logs(args: list[str]) -> list[Path]:
    if not args:
        from dudecmd.store.config import load_config

        folder = load_config().get("active_channel")
        if not folder:
            sys.exit("No game folder in your settings. Pass it: check_gamelog.py <folder>")
        args = [folder]
    found: list[Path] = []
    for a in args:
        p = Path(a)
        if p.is_dir():
            found += sorted((p / "logbackups").glob("*.log")) + [p / "Game.log"]
        else:
            found.append(p)
    return [p for p in found if p.is_file()]


def main() -> None:
    sys.stdout.reconfigure(errors="replace")  # titles can hold characters the console lacks
    from dudecmd.gamelog import ContractTracker, Parser, load_patterns

    patterns, header = load_patterns()
    logs = _logs(sys.argv[1:])
    if not logs:
        sys.exit("No logs found.")
    totals = {p.name: 0 for p in patterns}
    for log in logs:
        parser, tracker = Parser(patterns), ContractTracker()
        with open(log, encoding="utf-8", errors="replace") as f:
            tracker.feed_all(parser.feed_all(f))
        for name, n in parser.seen.items():
            totals[name] += n
        held = len(tracker.contracts)
        print(f"{log.name}: {parser.line_no:,} lines, {held} contracts")
        for c in tracker.contracts.values():
            extra = " (shared)" if c.shared else ""
            n = len(c.objectives)
            objectives = f"{n} objective" + ("" if n == 1 else "s")
            print(f"    {c.title}{extra}: {c.outcome or 'open'}, {objectives}")
        for name in parser.missing():
            print(f"    expected but never seen: {name}")
    print(f"\nPatterns (version {header.get('version')}, verified: {header.get('verified')}):")
    for name, n in totals.items():
        print(f"  {name:20} {n:>6,}  {'' if n else 'NO MATCHES'}")
    if not all(totals.values()):
        sys.exit(1)


if __name__ == "__main__":
    main()
