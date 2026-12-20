"""Parse the user's actionmaps.xml: rebinds, cleared binds and device names."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from dudecmd.importer.model import (
    DEVICE_PREFIX,
    Bind,
    Device,
    classify_token,
    is_empty_input,
    split_input,
)

_PREFIX_RE = re.compile(r"^(kb|mo|js|gp)(\d+)_(.*)$", re.DOTALL)


@dataclass
class Rebind:
    device: str
    instance: int
    bind: Bind | None  # None means the user cleared this device slot


@dataclass
class UserActionMaps:
    # (action_map, action) -> rebinds in file order
    rebinds: dict[tuple[str, str], list[Rebind]] = field(default_factory=dict)
    devices: list[Device] = field(default_factory=list)


def parse_rebind_input(text: str, mode: str | None, multi_tap: int | None) -> Rebind | None:
    m = _PREFIX_RE.match(text)
    if not m:
        return None
    device = DEVICE_PREFIX[m.group(1)]
    instance = int(m.group(2))
    rest = m.group(3)
    if is_empty_input(rest):
        return Rebind(device, instance, None)
    mods, key = split_input(rest)
    dev = classify_token(device, key)
    bind = Bind(
        device=dev,
        instance=instance,
        input=key,
        modifiers=mods,
        activation_mode=mode,
        multi_tap=multi_tap,
        source="user",
        slot=device,
    )
    return Rebind(device, instance, bind)


def clean_product(product: str) -> str:
    """'VKB-Sim Gladiator NXT  {0200231D-...}' -> 'VKB-Sim Gladiator NXT'."""
    return re.sub(r"\s*\{[0-9A-Fa-f-]+\}\s*$", "", product).strip()


def parse_actionmaps(root: ET.Element) -> UserActionMaps:
    result = UserActionMaps()
    profile = root.find("ActionProfiles")
    if profile is None:
        profile = root
    for opt in profile.findall("options"):
        dtype = opt.get("type", "")
        product = opt.get("Product")
        if not product:
            continue
        try:
            instance = int(opt.get("instance", "1"))
        except ValueError:
            continue
        result.devices.append(Device(dtype, instance, clean_product(product)))
    for amap in profile.findall("actionmap"):
        map_name = amap.get("name", "")
        for action in amap.findall("action"):
            key = (map_name, action.get("name", ""))
            for rb in action.findall("rebind"):
                mode = rb.get("activationMode") or None
                mt = rb.get("multiTap")
                rebind = parse_rebind_input(
                    rb.get("input", ""), mode, int(mt) if mt and mt.isdigit() else None
                )
                if rebind:
                    result.rebinds.setdefault(key, []).append(rebind)
    return result
