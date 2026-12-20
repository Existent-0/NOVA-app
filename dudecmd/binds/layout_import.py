"""Import a layout file, one situation at a time (spec Epic B, B5). No Qt here.

A layout file (`layout_*_exported.xml` in Controls/Mappings) lists the binds that differ
from the game's defaults, with cleared slots written as empty. Taking a situation from it
makes every action in that situation match the file, for the kinds of device the file
binds: what the file lists is copied, and anything else goes back to the game's default.

Stick numbers (js1, js2) can differ between PCs. Sticks are matched by product name; when
names don't line up the player picks (Answers.devices, file instance -> mine, 0 skips).

Not taken yet: stick axes and the <options> curves and inversion (gate before B4).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from dudecmd.binds.builder import FROM_FILE, Answers, Planned, bind_text
from dudecmd.binds.combo import Combo
from dudecmd.binds.session import BindSession
from dudecmd.binds.situations import Situations
from dudecmd.importer.actionmaps import UserActionMaps, parse_actionmaps
from dudecmd.importer.model import JOYSTICK, Action, Bind, Device

AXES = frozenset("x y z rotx roty rotz slider1 slider2 maxis_x maxis_y maxis_z".split())


class LayoutError(Exception):
    """The file can't be used. The message says why, for the player."""


def read_layout(path: Path) -> UserActionMaps:
    try:
        root = ET.fromstring(Path(path).read_bytes())
    except (OSError, ET.ParseError) as exc:
        raise LayoutError(f"{Path(path).name} couldn't be read.") from exc
    if root.tag != "ActionMaps":
        raise LayoutError(f"{Path(path).name} isn't a Star Citizen layout file.")
    return parse_actionmaps(root)


def layout_files(mappings: Path) -> list[Path]:
    """Layout files in Controls/Mappings, newest first."""
    try:
        files = [p for p in Path(mappings).glob("*.xml") if p.is_file()]
    except OSError:
        return []
    return sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)


def layout_name(path: Path) -> str:
    """ "layout_jakob_master_exported.xml" -> "jakob master"."""
    stem = Path(path).stem
    if stem.startswith("layout_"):
        stem = stem[7:]
    if stem.endswith("_exported"):
        stem = stem[:-9]
    return stem.replace("_", " ").strip() or Path(path).stem


def my_devices(session: BindSession) -> list[Device]:
    try:
        return parse_actionmaps(ET.fromstring(session.actionmaps.read_bytes())).devices
    except (OSError, ET.ParseError):
        return []


def _sticks(devices: list[Device]) -> dict[int, str]:
    return {d.instance: d.product for d in devices if d.device == JOYSTICK}


def match_sticks(theirs: list[Device], mine: list[Device]) -> tuple[dict[int, int], list[int]]:
    """(file stick -> my stick by product name, file sticks with no match)."""
    t, m = _sticks(theirs), _sticks(mine)
    out: dict[int, int] = {}
    free = dict(m)
    for inst, product in sorted(t.items()):
        hit = next((i for i, p in sorted(free.items()) if p == product), None)
        if hit is not None:
            out[inst] = hit
            free.pop(hit)
    return out, [i for i in sorted(t) if i not in out]


@dataclass
class Incoming:
    """What a layout would do, before the player picks situations."""

    by_situation: dict[str, list[Planned]] = field(default_factory=dict)
    skipped: Counter = field(default_factory=Counter)  # reason -> how many slots

    def count(self, sid: str) -> int:
        return len(self.by_situation.get(sid, []))


def _slot_binds(a: Action | None, device: str, instance: int) -> list[Bind]:
    if a is None:
        return []
    return [b for b in a.binds if b.slot == device and b.instance == instance]


def slot_text(b: Bind | None, device: str, instance: int) -> str:
    """ "Stick 2: Button 12"; keyboard and mouse binds as they are."""
    if b is None:
        return ""
    if device == JOYSTICK:
        return f"Stick {instance}: {bind_text(b)}"
    if device == "gamepad":
        return f"Gamepad: {bind_text(b)}"
    return bind_text(b)


def _text(binds: list[Bind]) -> str:
    return ", ".join(slot_text(b, b.slot, b.instance) for b in binds)


def _combo(b: Bind | None) -> Combo | None:
    """The bind as the writer takes it: modifiers and the raw input token."""
    if b is None:
        return None
    return Combo(frozenset(m.lower() for m in b.modifiers), b.input.lower())


def incoming(
    session: BindSession,
    data: Situations,
    parsed: UserActionMaps,
    sticks: dict[int, int],
) -> Incoming:
    """Every slot the file would change, by situation. `sticks`: file js -> my js."""
    out = Incoming()
    kinds = {(r.device) for rbs in parsed.rebinds.values() for r in rbs}
    listed: set[tuple[str, str, int]] = set()  # (action id, device, my instance)
    for (amap, name), rebinds in parsed.rebinds.items():
        aid = f"{amap}/{name}"
        a = session.action(aid)
        sit = data.of_map(amap)
        for r in rebinds:
            inst = r.instance
            if r.device == JOYSTICK:
                inst = sticks.get(r.instance, 0)
                if not inst:
                    out.skipped["stick"] += 1
                    continue
            if sit is None:  # camera, debug and the like: no situation covers them
                out.skipped["other"] += 1
                continue
            if a is None:
                out.skipped["gone"] += 1
                continue
            if r.bind is not None and r.device == JOYSTICK and r.bind.input in AXES:
                out.skipped["axis"] += 1
                continue
            listed.add((aid, r.device, inst))
            now = _slot_binds(a, r.device, inst)
            new = _combo(r.bind)
            if [_combo(b) for b in now] == ([new] if new else []):
                continue
            out.by_situation.setdefault(sit.id, []).append(
                Planned(
                    sit.id,
                    a,
                    _text(now),
                    new,
                    FROM_FILE,
                    r.device,
                    inst,
                    slot_text(r.bind, r.device, inst),
                )
            )
    # Not in the file: back to the game's default, for the kinds of device the file binds.
    for a in session.actions:
        sit = data.of_map(a.action_map)
        if sit is None:
            continue
        for b in a.binds:
            if b.source != "user" or b.slot not in kinds:
                continue
            if (a.id, b.slot, b.instance) in listed:
                continue
            if b.slot == JOYSTICK and b.instance not in sticks.values():
                continue
            listed.add((a.id, b.slot, b.instance))
            default = _slot_binds(session.default(a.id), b.slot, b.instance)
            if [_combo(x) for x in _slot_binds(a, b.slot, b.instance)] == [
                _combo(x) for x in default
            ]:
                continue
            d = default[0] if default else None
            if d is not None and b.slot == JOYSTICK and d.input in AXES:
                continue
            out.by_situation.setdefault(sit.id, []).append(
                Planned(
                    sit.id,
                    a,
                    _text(_slot_binds(a, b.slot, b.instance)),
                    _combo(d),
                    "Default",
                    b.slot,
                    b.instance,
                    slot_text(d, b.slot, b.instance),
                )
            )
    return out


def sticks_for(session: BindSession, parsed: UserActionMaps, answers: Answers) -> dict[int, int]:
    matched, _left = match_sticks(parsed.devices, my_devices(session))
    for k, v in answers.devices.items():
        matched[int(k)] = int(v)
    return {k: v for k, v in matched.items() if v}


def plan_import(session: BindSession, data: Situations, answers: Answers) -> list[Planned]:
    if not answers.layout:
        return []
    try:
        parsed = read_layout(Path(answers.layout))
    except LayoutError:
        return []
    inc = incoming(session, data, parsed, sticks_for(session, parsed, answers))
    out: list[Planned] = []
    for s in data.situations:
        if s.id in answers.take:
            out.extend(inc.by_situation.get(s.id, []))
    return out


def base_session(session: BindSession, data: Situations, answers: Answers) -> BindSession:
    """Your Keybinds: a copy of the player's session with the whole layout file loaded, as
    if it were their keybinds (no file: their own, as they are). The builder adds to it
    from there."""
    from dataclasses import replace

    from dudecmd.binds.builder import loaded_session

    origin = getattr(session, "origin", None) or session
    loaded: list[Planned] = []
    if answers.layout:
        every = replace(answers, take=[s.id for s in data.situations])
        loaded = plan_import(origin, data, every)
    from dudecmd.binds.builder import run_devices

    devices = run_devices(answers)  # a keyboard run loads the file's keys, a stick run its sticks
    return loaded_session(origin, [p for p in loaded if p.device in devices])
