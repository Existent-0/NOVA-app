"""Which star system a location key from the game log is in (spec F6).

The log names a location whenever the player opens an inventory or terminal there:
`<RequestLocationInventory> ... Location[RR_P2_L4]`. The key carries the system:

- `RR_P2_L4`: a Pyro rest stop (P for Pyro, then the planet).
- `RR_HUR_LEO`, `RR_CRU_...`, `RR_ARC_...`, `RR_MIC_...`: Stanton's rest stops, by planet.
- `RR_JP_PyroStanton`: a jump point station, in the first system named. The game's own
  names agree: `pyro_stanton_jpstation` is Stanton Gateway, which is in Pyro.
- `Stanton4_NewBabbage`, `Pyro5a_Outpost_...`, `Nyx_Levski`, `Outpost_OLP_Stanton2b_...`,
  `AsteroidClusterBase_Nyx_...`: the system's name is in the key.

Checked against 576 real sessions (counts only): 471 named a location at least once.
"""

from __future__ import annotations

import re

SYSTEMS = ("Stanton", "Pyro", "Nyx", "Castra", "Magnus", "Terra")
_STANTON_PLANETS = re.compile(r"^RR_(HUR|CRU|ARC|MIC)(_|$)")
_PYRO_REST = re.compile(r"^RR_P\d")
_JUMP = re.compile(r"^RR_JP_([A-Z][a-z]+)")
_NAMED = re.compile(r"(?:^|_)(" + "|".join(SYSTEMS) + r")(?=[\d_]|[a-z]?\d|$)", re.IGNORECASE)
_STANTON_PLACES = ("GrimHEX",)


def system_of(key: str) -> str:
    """ "RR_P2_L4" -> "Pyro"; "" when the key doesn't say."""
    key = key.strip()
    if not key or key.upper().startswith("INVALID"):
        return ""
    m = _JUMP.match(key)
    if m:
        name = m.group(1).capitalize()
        return name if name in SYSTEMS else ""
    if _PYRO_REST.match(key):
        return "Pyro"
    if _STANTON_PLANETS.match(key) or key.startswith(_STANTON_PLACES):
        return "Stanton"
    m = _NAMED.search(key)
    return m.group(1).capitalize() if m else ""
