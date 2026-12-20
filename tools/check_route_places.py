"""After a game patch: do the route planner's places still match UEX?

    python tools/check_route_places.py            # what's in the market cache
    python tools/check_route_places.py --fetch    # also ask UEX for lists it's missing

Reads the game's place names from the importer's cached global.ini (for the game folder in
your settings) and matches each to UEX's places (dudecmd/routes/places.py). Prints how
many matched by name, how many only got a spot in the place tree ("on Hurston"), and the
ones with neither, which the planner can only place by system. Read-only apart from
--fetch, which fills the market cache the same way the app does.
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> None:
    sys.stdout.reconfigure(errors="replace")
    from dudecmd.contracts.live import game_data_for
    from dudecmd.market.api import UexClient
    from dudecmd.market.cache import Cache
    from dudecmd.routes import places
    from dudecmd.store.config import load_config

    folder = load_config().get("active_channel")
    game = game_data_for(folder)
    if not game.places:
        sys.exit("No place names: choose your game folder in NOVA first.")
    cache = Cache(UexClient())
    calls = len(places.RESOURCES) if "--fetch" in sys.argv else 0
    index = places.load_index(cache, game.places, calls=calls)
    if not index.places:
        sys.exit("No UEX places in the cache yet. Run again with --fetch.")
    how: Counter[str] = Counter()
    lost: list[tuple[str, str]] = []
    for name, system in sorted(game.places.items()):
        spot = index.match(name, system)
        how[spot.how] += 1
        if spot.how == "none":
            lost.append((system, places.core(name)))
    total = sum(how.values())
    print(f"{total} place names in global.ini")
    for kind in ("exact", "alias", "fuzzy", "tree", "none"):
        print(f"  {kind:6} {how[kind]:5}  ({how[kind] / total:.0%})")
    print("\nPlaced by system only (as the game names them, once each):")
    for system, name in sorted(set(lost)):
        print(f"  {system:8} {name}")


if __name__ == "__main__":
    main()
