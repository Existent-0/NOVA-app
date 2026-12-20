"""What the game's own text says about hauling (spec 7.3, D3), built from global.ini.

- Objective templates ("Deliver ~mission(amount)/~mission(total) SCU of ~mission(item) to
  ~mission(Destination|ListAll)") become match patterns, so a patch that rewords them is
  picked up without a release, and other languages work where the game uses them.
- Places come from the game's mission location labels (with the system from the key),
  cargo from its commodity and mission item labels. A read is matched against these,
  never trusted as read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz, process

# Templates worth reading: hauling and delivery objectives that name cargo or a place.
_TEMPLATE_KEYS = re.compile(
    r"^(haulcargo_obj_|hauling_\w*objective|delivery_pickup_objective|localdelivery_\w*_obj)"
)
_PLACEHOLDER = re.compile(r"~mission\((\w+)(?:\|[^)]*)?\)")
_PLACE_KEY = re.compile(r"^mission_location_([a-z]+)_?\d+[a-z]?$")
_GATEWAY_KEY = re.compile(r"^([a-z]+)_[a-z]+_jpstation$", re.IGNORECASE)  # Pyro_Nyx_JPStation
_RED_WIND_TITLE = re.compile(r"^RedWind_HaulCargo\w*_title\w*$", re.IGNORECASE)
_TOKEN = re.compile(r"~mission\([^)]*\)")
_ITEM_KEYS = re.compile(r"^(items_commodities_(?!type_)\w+|mission_item_\d+)$")
SURE, GUESS = 90.0, 75.0  # fuzzy scores: at or above SURE is sure, above GUESS a guess


@dataclass(frozen=True)
class ObjectivePattern:
    key: str
    kind: str  # deliver | pickup
    regex: re.Pattern[str]


@dataclass
class Objective:
    """One objective line, read through a game template."""

    kind: str  # deliver | pickup
    item: str = ""
    place: str = ""
    amount: int | None = None  # SCU done so far ("0" in "0/24")
    total: int | None = None  # SCU in all ("24")


def _kind(template: str) -> str | None:
    t = template.lower()
    if t.startswith(("collect", "pick up")):
        return "pickup"
    if t.startswith("deliver") or " delivered to " in t:
        return "deliver"
    return None


def objective_patterns(ini: dict[str, str]) -> list[ObjectivePattern]:
    """Match patterns from the game's objective templates. Longest first, so the most
    specific template wins."""
    out = []
    for key, text in ini.items():
        if not _TEMPLATE_KEYS.match(key) or "~mission(" not in text:
            continue
        kind = _kind(text)
        if kind is None:
            continue
        parts, seen, last = [], set(), 0
        for m in _PLACEHOLDER.finditer(text):
            parts.append(re.escape(text[last : m.start()]))
            name = m.group(1).lower()
            if name in seen:  # the same value twice: match it, don't capture it again
                parts.append(f"(?P={name})")
            else:
                seen.add(name)
                number = name in ("amount", "total")
                parts.append(rf"(?P<{name}>\d+)" if number else rf"(?P<{name}>.+?)")
            last = m.end()
        parts.append(re.escape(text[last:].rstrip(". ")))
        regex = re.compile(r"^\s*" + "".join(parts) + r"[\s.:]*$", re.IGNORECASE)
        out.append(ObjectivePattern(key, kind, regex))
    out.sort(key=lambda p: len(p.regex.pattern), reverse=True)
    return out


def read_objective(text: str, patterns: list[ObjectivePattern]) -> Objective | None:
    for p in patterns:
        m = p.regex.match(text)
        if m is None:
            continue
        g = m.groupdict()
        # A delivery's place is where it goes; a pickup's is where it's collected.
        order = ("destination", "location") if p.kind == "deliver" else ("location", "destination")
        place = next((g[k] for k in order if g.get(k)), "")
        return Objective(
            p.kind,
            item=(g.get("item") or "").strip(),
            place=place.strip(),
            amount=int(g["amount"]) if g.get("amount") else None,
            total=int(g["total"]) if g.get("total") else None,
        )
    return None


def places(ini: dict[str, str]) -> dict[str, str]:
    """Place name -> system ("Port Tressler" -> "stanton")."""
    out: dict[str, str] = {}
    for key, name in ini.items():
        m = _PLACE_KEY.match(key)
        if m and name and not name.startswith(("a ", "an ")):
            out.setdefault(name, m.group(1))
    for key, name in ini.items():  # jump point stations aren't mission locations
        m = _GATEWAY_KEY.match(key)
        if m and name:
            out.setdefault(name, m.group(1).lower())
    return out


def red_wind_titles(ini: dict[str, str]) -> list[re.Pattern[str]]:
    """Red Wind's hauling titles. Some name Red Wind, others are "Hauler Needed for ...
    Shipment" templates; a "~mission(...)" token matches any words."""
    out = []
    for key, text in ini.items():
        if _RED_WIND_TITLE.match(key) and text:
            parts = [re.escape(" ".join(p.split())) for p in _TOKEN.split(text)]
            out.append(re.compile("^" + r".+?".join(parts) + "$", re.IGNORECASE))
    return out


def commodities(ini: dict[str, str]) -> set[str]:
    return {
        v
        for k, v in ini.items()
        if _ITEM_KEYS.match(k) and v and len(v) <= 40 and not k.endswith("desc")
    }


@dataclass(frozen=True)
class Found:
    name: str  # the game's own spelling, or what was read when nothing fits
    sure: str  # sure | guess | unknown


def find(read: str, names) -> Found:
    """The known name closest to what was read."""
    read = " ".join(read.split())
    if not read:
        return Found("", "unknown")
    best = process.extractOne(read, list(names), scorer=fuzz.WRatio, processor=str.lower)
    if best is None:
        return Found(read, "unknown")
    name, score, _ = best
    if score >= SURE:
        return Found(name, "sure")
    if score >= GUESS:
        return Found(name, "guess")
    return Found(read, "unknown")


@dataclass
class GameData:
    patterns: list[ObjectivePattern]
    places: dict[str, str]
    cargo: set[str]
    red_wind: list[re.Pattern[str]] = field(default_factory=list)

    @classmethod
    def from_ini(cls, ini: dict[str, str]) -> GameData:
        return cls(objective_patterns(ini), places(ini), commodities(ini), red_wind_titles(ini))

    def is_red_wind(self, title: str) -> bool:
        return "red wind" in title.lower() or any(p.match(title) for p in self.red_wind)

    @classmethod
    def empty(cls) -> GameData:
        return cls([], {}, set())
