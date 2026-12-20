"""Parse defaultProfile.xml: every action, its action map, default binds and modes."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from dudecmd.importer.model import (
    GAMEPAD,
    JOYSTICK,
    KEYBOARD,
    MOUSE,
    ActivationMode,
    Bind,
    classify_token,
    is_empty_input,
    split_input,
)

DEVICES = (KEYBOARD, MOUSE, JOYSTICK, GAMEPAD)
_INLINE_MODE_ATTRS = ("onPress", "onHold", "onRelease")


@dataclass
class ProfileAction:
    action_map: str
    name: str
    label_key: str
    description_key: str
    activation_mode: str | None
    binds: list[Bind] = field(default_factory=list)
    # Bind activation mode per device slot when set on a child element, e.g.
    # <keyboard activationMode="double_tap" input="q"/>.
    device_modes: dict[str, str] = field(default_factory=dict)
    option_group: str = ""


@dataclass
class ProfileActionMap:
    name: str
    label_key: str
    category_key: str
    actions: list[ProfileAction] = field(default_factory=list)


@dataclass
class Profile:
    action_maps: list[ProfileActionMap]
    activation_modes: dict[str, ActivationMode]


def _flag(el: ET.Element, attr: str, default: bool = False) -> bool:
    v = el.get(attr)
    if v is None:
        return default
    return v.strip() not in ("0", "", "false")


def _float(el: ET.Element, attr: str, default: float) -> float:
    try:
        return float(el.get(attr, default))
    except (TypeError, ValueError):
        return default


def _int(el: ET.Element, attr: str, default: int) -> int:
    try:
        return int(float(el.get(attr, default)))
    except (TypeError, ValueError):
        return default


def parse_activation_mode(el: ET.Element, name: str | None = None) -> ActivationMode:
    return ActivationMode(
        name=name or el.get("name", ""),
        on_press=_flag(el, "onPress"),
        on_hold=_flag(el, "onHold"),
        on_release=_flag(el, "onRelease"),
        multi_tap=_int(el, "multiTap", 1),
        multi_tap_block=_flag(el, "multiTapBlock", True),
        press_trigger_threshold=_float(el, "pressTriggerThreshold", -1.0),
        release_trigger_threshold=_float(el, "releaseTriggerThreshold", -1.0),
        release_trigger_delay=_float(el, "releaseTriggerDelay", 0.0),
        retriggerable=_flag(el, "retriggerable"),
        hold_trigger_delay=_float(el, "holdTriggerDelay", -1.0),
        hold_repeat_delay=_float(el, "holdRepeatDelay", -1.0),
    )


def _inline_mode_name(el: ET.Element, owner: str) -> str | None:
    """Actions without activationMode may carry onPress/onHold/onRelease directly.

    Those get a synthetic mode name, registered in the mode table by the caller.
    """
    if any(el.get(a) is not None for a in _INLINE_MODE_ATTRS):
        return f"inline:{owner}"
    return None


def _bind_from_text(device: str, text: str, mode: str | None) -> Bind | None:
    if is_empty_input(text):
        return None
    mods, key = split_input(text)
    if not key:
        return None
    dev = classify_token(device, key)
    if device == JOYSTICK and key.startswith("js"):
        # Rare: a joystick default that names its instance, e.g. "js2_button3".
        _prefix, _, key = key.partition("_")
    return Bind(
        device=dev, instance=1, input=key, modifiers=mods, activation_mode=mode, slot=device
    )


def parse_profile(root: ET.Element) -> Profile:
    modes: dict[str, ActivationMode] = {}
    am_el = root.find("ActivationModes")
    if am_el is not None:
        for m in am_el.findall("ActivationMode"):
            mode = parse_activation_mode(m)
            modes[mode.name] = mode

    maps: list[ProfileActionMap] = []
    for amap in root.findall("actionmap"):
        pmap = ProfileActionMap(
            name=amap.get("name", ""),
            label_key=amap.get("UILabel", "") or amap.get("UILable", ""),
            category_key=amap.get("UICategory", ""),
        )
        for a in amap.findall("action"):
            name = a.get("name", "")
            action_id = f"{pmap.name}/{name}"
            mode = a.get("activationMode")
            if mode is None:
                mode = _inline_mode_name(a, action_id)
                if mode:
                    modes[mode] = parse_activation_mode(a, mode)
            pa = ProfileAction(
                action_map=pmap.name,
                name=name,
                label_key=a.get("UILabel", ""),
                description_key=a.get("UIDescription", ""),
                activation_mode=mode,
                option_group=a.get("optionGroup", ""),
            )
            for device in DEVICES:
                # Form 1: attribute, keyboard="lalt+n"
                text = a.get(device)
                if text is not None:
                    b = _bind_from_text(device, text, None)
                    if b:
                        pa.binds.append(b)
                # Form 2: child element, <keyboard activationMode="tap" input="q"/>
                # or with nested <inputdata input="..."/> entries.
                for child in a.findall(device):
                    child_mode = child.get("activationMode")
                    if child_mode is None:
                        child_mode = _inline_mode_name(child, f"{action_id}#{device}")
                        if child_mode:
                            modes[child_mode] = parse_activation_mode(child, child_mode)
                    if child_mode:
                        pa.device_modes[device] = child_mode
                    inputs = [child.get("input")] if child.get("input") is not None else []
                    inputs += [d.get("input") for d in child.findall("inputdata")]
                    for text in inputs:
                        b = _bind_from_text(device, text or "", child_mode)
                        if b:
                            pa.binds.append(b)
            pmap.actions.append(pa)
        maps.append(pmap)
    return Profile(action_maps=maps, activation_modes=modes)
