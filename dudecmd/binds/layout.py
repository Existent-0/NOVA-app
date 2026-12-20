"""Save as Layout File: the player's keybinds, with the new ones, as a layout the game can
import from Options › Keybindings (Controls/Mappings/).

A layout is actionmaps.xml reshaped, as the game's own exports show: the profile's
attributes move to the root with the layout's name, a header lists the devices and the
keybinding categories, then the same device options, options, modifiers, and action maps.
Pure text in, text out; writer.save_layout() is what puts it on disk.
"""

from __future__ import annotations

import copy
import re
import xml.etree.ElementTree as ET

from dudecmd.binds.writer import Change, apply_text

# The keybinding categories the game lists in its own exports (LIVE, November 2026).
CATEGORIES = (
    "@ui_CCSeatGeneral",
    "@ui_CCSpaceFlight",
    "",
    "@ui_CCTurrets",
    "@ui_CGLightControllerDesc",
    "@ui_CCFPS",
    "@ui_CCEVA",
    "@ui_CCEVAZGT",
    "@ui_CCVehicle",
    "@ui_CGEASpectator",
    "@ui_CGUIGeneral",
    "@ui_CGOpticalTracking",
    "@ui_CGInteraction",
    "@ui_CCCamera",
)
_COPIED = ("deviceoptions", "options", "modifiers", "actionmap")


def safe_name(name: str) -> str:
    """A layout name the game and the file system both accept."""
    cleaned = re.sub(r"[^A-Za-z0-9 _-]+", "", name).strip()
    return re.sub(r"\s+", "_", cleaned)[:40] or "nova"


def layout_text(actionmaps: str, changes: list[Change], name: str) -> str:
    """The layout file for the player's keybinds with `changes` made."""
    text = actionmaps
    for c in changes:
        text = apply_text(text, c)
    root = ET.fromstring(text)
    profile = root.find("ActionProfiles")
    if profile is None:
        profile = root
    name = safe_name(name)
    attrs = {k: profile.get(k, v) for k, v in
             (("version", "1"), ("optionsVersion", "2"), ("rebindVersion", "2"))}  # fmt: skip
    out = ET.Element("ActionMaps", {**attrs, "profileName": name})
    header = ET.SubElement(
        out, "CustomisationUIHeader", {"label": name, "description": "", "image": ""}
    )
    devices = ET.SubElement(header, "devices")
    seen = []
    for kind in ("keyboard", "mouse"):
        seen.append((kind, "1"))
    for opt in profile.findall("options"):
        key = (opt.get("type", ""), opt.get("instance", "1"))
        if opt.get("Product") and key not in seen:
            seen.append(key)
    for kind, instance in seen:
        ET.SubElement(devices, kind, {"instance": instance})
    cats = ET.SubElement(header, "categories")
    for c in CATEGORIES:
        ET.SubElement(cats, "category", {"label": c})
    for child in profile:
        if child.tag not in _COPIED:
            continue
        if child.tag == "options" and not child.get("Product") and not len(child):
            continue  # an empty device slot, which exports leave out
        out.append(copy.deepcopy(child))
    ET.indent(out, " ")
    return ET.tostring(out, encoding="unicode").replace(" />", "/>") + "\n"
