"""Check the Keybind Builder's situations and essentials against the game (spec B0).

    python tools/check_situations.py "C:/Program Files/Roberts Space Industries/StarCitizen/LIVE"

Reads the game's defaultProfile.xml (from Data.p4k, through the importer's cache) and lists
what the data gets wrong: maps the game added or dropped, and actions it renamed. Run after
each patch. Only reads.
"""

from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dudecmd.binds.session import _game_actions  # noqa: E402
from dudecmd.binds.situations import Situations  # noqa: E402


def main(channel: str) -> int:
    _mine, base = _game_actions(Path(channel))
    known: dict[str, set[str]] = defaultdict(set)
    for a in base:
        known[a.action_map].add(a.name)
    problems = Situations.load().problems(known)
    for p in problems:
        print(p)
    print(f"{len(problems)} problem(s), {len(known)} action maps in the game.")
    return 1 if problems else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
