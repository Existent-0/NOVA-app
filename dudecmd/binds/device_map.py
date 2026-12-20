"""Device maps (spec B6): friendly names for a stick's buttons, hats and axes, from
`binds/device_maps/*.json` (format in its README). No Qt.

The builder works without a map; with one, "Stick 2: Button 1" reads "Stick 2: Trigger".
(The spec names the folder `binds/devices/`; `binds/devices.py` already holds the stick
matching, so the maps live in `device_maps/`.)
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).parent / "device_maps"
AXES = ("x", "y", "z", "rotx", "roty", "rotz", "slider1", "slider2")
SIDES = ("left", "right", "either")
_IDS = re.compile(r"^[0-9a-f]{4}:[0-9a-f]{4}$")


@dataclass(frozen=True)
class DeviceMap:
    id: str
    name: str
    match: tuple[str, ...] = ()
    ids: tuple[tuple[int, int], ...] = ()
    side: str = "either"
    axes: dict[str, str] = field(default_factory=dict)
    buttons: dict[int, str] = field(default_factory=dict)
    hats: dict[int, str] = field(default_factory=dict)
    source: str = ""

    def fits(self, product: str, ids: tuple[int, int] | None) -> bool:
        if ids is not None and ids in self.ids:
            return True
        return any(re.search(p, product, re.IGNORECASE) for p in self.match)

    def input_name(self, token: str) -> str | None:
        """ "Trigger", "Top hat up"; None when the map doesn't name it."""
        if token.startswith("button") and token[6:].isdigit():
            return self.buttons.get(int(token[6:]))
        if token.startswith("hat") and "_" in token:
            n, _, way = token[3:].partition("_")
            if n.isdigit() and int(n) in self.hats:
                return f"{self.hats[int(n)]} {way}"
        return self.axes.get(token)


def problems(d: dict, file_id: str = "") -> list[str]:
    """What's wrong with one map file's contents (the test runs this on every file)."""
    out = []
    where = file_id or d.get("name", "?")
    if not isinstance(d.get("name"), str) or not d["name"].strip():
        out.append(f"{where}: needs a name")
    if not d.get("match") and not d.get("ids"):
        out.append(f"{where}: needs match or ids")
    for p in d.get("match", []):
        try:
            re.compile(p)
        except re.error as exc:
            out.append(f"{where}: match {p!r}: {exc}")
    for i in d.get("ids", []):
        if not _IDS.match(str(i).lower()):
            out.append(f"{where}: ids {i!r} isn't vvvv:pppp")
    if d.get("side", "either") not in SIDES:
        out.append(f"{where}: side must be one of {', '.join(SIDES)}")
    for a in d.get("axes", {}):
        if a not in AXES:
            out.append(f"{where}: unknown axis {a!r}")
    for kind in ("buttons", "hats"):
        for k, v in d.get(kind, {}).items():
            if not str(k).isdigit() or int(k) < 1:
                out.append(f"{where}: {kind} {k!r} must be a number from 1")
            if not isinstance(v, str) or not v.strip():
                out.append(f"{where}: {kind} {k} needs a name")
    if not isinstance(d.get("source"), str) or not d["source"].strip():
        out.append(f"{where}: say where the numbers came from (source)")
    known = {"name", "match", "ids", "side", "axes", "buttons", "hats", "source"}
    out += [f"{where}: unknown field {k!r}" for k in d if k not in known]
    return out


def _parse(file_id: str, d: dict) -> DeviceMap:
    def ids(s: str) -> tuple[int, int]:
        v, _, p = s.lower().partition(":")
        return int(v, 16), int(p, 16)

    return DeviceMap(
        file_id,
        d["name"],
        tuple(d.get("match", [])),
        tuple(ids(i) for i in d.get("ids", [])),
        d.get("side", "either"),
        dict(d.get("axes", {})),
        {int(k): v for k, v in d.get("buttons", {}).items()},
        {int(k): v for k, v in d.get("hats", {}).items()},
        d.get("source", ""),
    )


def load_all(folder: Path = HERE) -> list[DeviceMap]:
    """Every valid map; a broken file is skipped (the test catches it before release)."""
    out = []
    for f in sorted(Path(folder).glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and not problems(d, f.stem):
            out.append(_parse(f.stem, d))
    return out


def find(maps: list[DeviceMap], product: str, ids: tuple[int, int] | None) -> DeviceMap | None:
    return next((m for m in maps if m.fits(product, ids)), None)
