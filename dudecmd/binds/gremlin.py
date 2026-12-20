"""Joystick Gremlin starter profiles (spec B10). No Qt.

Writes a Gremlin profile (`<profile version="14">`, which R16 still writes) for the
player's own devices, following the structure of a real profile (read locally;
nothing of it is kept here but the shape):

- Two modes: Base, and Modifier (parent Base). One button, held, switches to Modifier
  (a Temporary change-mode).
- Each stick goes to its own vJoy device. Axes keep their number. A button sends its own
  number in Base and its number plus the offset (30) in Modifier, so button 11 becomes
  41. Hat 1 sends vJoy hat 1, or vJoy hat 2 with Modifier held.
- Pedals (or any device with axes only) put their axes on a vJoy device after its own.

Gremlin names devices by its own id, which SDL doesn't report. Gremlin's log
(`system.log`) lists every device it has seen ("Added: name=... guid=..."), so the
profile is filled from there. Nothing here writes anywhere: the caller saves the text
where the player chooses.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from xml.sax.saxutils import escape

OFFSET = 30
VJOY_AXES = 8
_ADDED = re.compile(r"(Added|Removed): name=(.*?)\s+guid=(\{?[0-9A-Fa-f-]{36}\}?)")


@dataclass(frozen=True)
class GremlinDevice:
    guid: str
    name: str


def devices_from_log(text: str) -> list[GremlinDevice]:
    """The devices Gremlin had at the end of its log, real ones only (no vJoy)."""
    now: dict[str, GremlinDevice] = {}
    for m in _ADDED.finditer(text):
        kind, name, guid = m.group(1), m.group(2).strip(), m.group(3).strip("{}").lower()
        if kind == "Added":
            now[guid] = GremlinDevice(guid, name)
        else:
            now.pop(guid, None)
    return [d for d in now.values() if "vjoy" not in d.name.lower()]


_DEVICE = re.compile(
    r"<device>\s*<device-id>\s*\{?([0-9A-Fa-f-]{36})\}?\s*</device-id>\s*"
    r"<device-name>(.*?)</device-name>",
    re.S,
)


def profile_devices(text: str) -> list[GremlinDevice]:
    """The real devices a profile has binds for, from its <devices> list (no vJoy)."""
    out = {}
    for m in _DEVICE.finditer(text):
        guid, name = m.group(1).lower(), m.group(2)
        if "vjoy" not in name.lower():
            out[guid] = GremlinDevice(guid, " ".join(name.split()))
    return list(out.values())


def last_profile(settings: str) -> str:
    """The profile Gremlin opened last, from its configuration.json text, or ""."""
    import json

    try:
        v = json.loads(settings)["global"]["internal"]["last-profile"]["value"]
    except (ValueError, KeyError, TypeError):
        return ""
    return v if isinstance(v, str) else ""


def unmatched(
    profile: list[GremlinDevice], connected: list[GremlinDevice]
) -> list[tuple[GremlinDevice, GremlinDevice | None]]:
    """Profile devices Gremlin can't find, each with the plugged-in device to swap it to
    (Tools › Swap Devices): the one with the same name, or None when there isn't one."""
    here = {d.guid for d in connected}
    free = [d for d in connected if d.guid not in {p.guid for p in profile}]
    out = []
    for d in profile:
        if d.guid in here:
            continue
        to = next((c for c in free if same_name(c.name, d.name)), None)
        if to is not None:
            free.remove(to)
        out.append((d, to))
    return out


def same_name(a: str, b: str) -> bool:
    """Gremlin pads names with spaces (" VKBsim Gladiator EVO  L  "); SDL doesn't."""
    return " ".join(a.split()).lower() == " ".join(b.split()).lower()


@dataclass(frozen=True)
class Plan:
    """One real device in the profile."""

    device: GremlinDevice
    vjoy: int  # the vJoy device it sends to, from 1
    buttons: int = 0
    axes: int = 0
    hats: int = 0
    axis_start: int = 1  # its first axis lands on this vJoy axis
    first_axis: int = 1  # which of the device's axes this plan starts at (pedals split)


def place_axes(device: GremlinDevice, axes: int, used: dict[int, int]) -> list[Plan]:
    """An axis-only device (pedals): its axes on the vJoy devices' free axes, first vJoy
    first. `used` is vJoy device -> axes taken, and is updated."""
    out, k = [], 0
    for vjoy in sorted(used):
        free = VJOY_AXES - used[vjoy]
        if free <= 0 or k >= axes:
            continue
        n = min(free, axes - k)
        out.append(Plan(device, vjoy, 0, n, 0, axis_start=used[vjoy] + 1, first_axis=k + 1))
        used[vjoy] += n
        k += n
    return out


def mapped_buttons(p: Plan) -> int:
    """Buttons 1 to 30 go in the profile. Many sticks report more buttons than they have
    (VKB's report 128), and button 31 would clash with 1 + Modifier; the player adds any
    past 30 in Gremlin."""
    return min(p.buttons, OFFSET)


def problems(plans: list[Plan], modifier: tuple[str, int] | None) -> list[str]:
    out = []
    for p in plans:
        if p.axes and p.axis_start + p.axes - 1 > VJOY_AXES:
            out.append(f"vJoy {p.vjoy} runs out of axes for {p.device.name}.")
    if modifier is not None:
        guid, button = modifier
        p = next((p for p in plans if p.device.guid == guid), None)
        if p is None or not 1 <= button <= mapped_buttons(p):
            out.append("The Modifier button isn't on one of these devices.")
    return out


class _Writer:
    def __init__(self) -> None:
        self.inputs: list[str] = []
        self.library: list[str] = []

    @staticmethod
    def _prop(kind: str, name: str, value: str) -> str:
        return (
            f'<property type="{kind}"><name>{name}</name><value>{escape(value)}</value></property>'
        )

    def _common(self, label: str = "") -> str:
        return self._prop("string", "action-label", label) + self._prop(
            "activation-mode", "activation-mode", "both"
        )

    def vjoy(self, device: int, kind: str, number: int) -> str:
        aid = str(uuid.uuid4())
        props = [
            self._prop("int", "vjoy-device-id", str(device)),
            self._prop("int", "vjoy-input-id", str(number)),
            self._prop("input_type", "vjoy-input-type", kind),
        ]
        if kind == "axis":
            props += [
                self._prop("axis_mode", "axis-mode", "absolute"),
                self._prop("float", "axis-scaling", "1.0"),
            ]
        elif kind == "button":
            props.append(self._prop("bool", "button-inverted", "False"))
        self.library.append(
            f'<action id="{aid}" type="map-to-vjoy">{"".join(props)}{self._common()}</action>'
        )
        return aid

    def change_mode(self, mode: str) -> str:
        aid = str(uuid.uuid4())
        self.library.append(
            f'<action id="{aid}" type="change-mode">'
            + self._prop("string", "change-type", "Temporary")
            + "<target-mode>"
            + self._prop("string", "name", mode)
            + "</target-mode>"
            + self._common()
            + "</action>"
        )
        return aid

    def input(self, guid: str, kind: str, mode: str, number: int, actions: list[str]) -> None:
        root = str(uuid.uuid4())
        ids = "".join(f"<action-id>{a}</action-id>" for a in actions)
        self.library.append(
            f'<action id="{root}" type="root"><actions>{ids}</actions>'
            + self._prop("string", "action-label", "")
            + self._prop("activation-mode", "activation-mode", "disallowed")
            + "</action>"
        )
        self.inputs.append(
            f"<input><device-id>{guid}</device-id><input-type>{kind}</input-type>"
            f"<mode>{mode}</mode><input-id>{number}</input-id><action-configuration>"
            f"<root-action>{root}</root-action><behavior>{kind}</behavior>"
            "</action-configuration></input>"
        )


def starter_profile(plans: list[Plan], modifier: tuple[str, int] | None) -> str:
    """The profile's XML. `modifier` is (device guid, button) or None for Base only."""
    w = _Writer()
    for p in plans:
        g = p.device.guid
        for k in range(p.axes):
            a = p.first_axis + k
            w.input(g, "axis", "Base", a, [w.vjoy(p.vjoy, "axis", p.axis_start + k)])
        for b in range(1, mapped_buttons(p) + 1):
            if modifier == (g, b):
                w.input(g, "button", "Base", b, [w.change_mode("Modifier")])
                continue
            w.input(g, "button", "Base", b, [w.vjoy(p.vjoy, "button", b)])
            if modifier is not None:
                w.input(g, "button", "Modifier", b, [w.vjoy(p.vjoy, "button", b + OFFSET)])
        for h in range(1, p.hats + 1):
            w.input(g, "hat", "Base", h, [w.vjoy(p.vjoy, "hat", h)])
            if modifier is not None and h == 1:
                w.input(g, "hat", "Modifier", h, [w.vjoy(p.vjoy, "hat", 2)])
    devices = "".join(
        f"<device><device-id>{p.device.guid}</device-id>"
        f"<device-name>{escape(p.device.name)}</device-name></device>"
        for p in plans
    )
    modes = "<mode>Base</mode>" + ('<mode parent="Base">Modifier</mode>' if modifier else "")
    return (
        '<?xml version="1.0" ?>\n<profile version="14">'
        f"<inputs>{''.join(w.inputs)}</inputs>"
        "<settings><startup-mode>Base</startup-mode>"
        "<macro-default-delay>0.05</macro-default-delay></settings>"
        "<logical-device/>"
        f"<library>{''.join(w.library)}</library>"
        f"<modes>{modes}</modes><scripts/>"
        f"<devices>{devices}</devices></profile>\n"
    )
