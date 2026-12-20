"""Write the Stream Deck plug-in's pictures into assets/streamdeck/<plug-in>/imgs.

    plugin/icon.png, icon@2x.png   the app icon at 256 and 512 px (Stream Deck wants PNG)
    plugin/category.svg            the list heading icon: white lines, 28 px
    actions/*/icon.svg             each action in the list: white lines, 20 px
    actions/*/key*.svg             the key itself, 72 px: "named" with a name under the glyph,
                                   "off" while NOVA can't run it

Run with:  python tools/make_streamdeck_images.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dudecmd.streamdeck import PLUGIN_UUID  # noqa: E402
from dudecmd.ui.icon import icon_pixmap  # noqa: E402

IMGS = ROOT / "assets" / "streamdeck" / f"{PLUGIN_UUID}.sdPlugin" / "imgs"
PALETTE = json.loads((ROOT / "themes" / "nova" / "theme.json").read_text("utf-8"))["palette"]

# The same line drawings as the app's icons (themes/nova/images/icons), on a 24 px grid.
GLYPHS = {
    "keybind": '<rect x="2" y="6" width="20" height="12" rx="2"/>'
    '<path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/>',
    "sequence": '<path d="M12 3 3 8l9 5 9-5-9-5z"/><path d="m3 13 9 5 9-5"/>',
    "app": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M8 13h8M8 16h5"/>',
    # Two windows, one over the other: a box over the game.
    "overlay": '<rect x="2" y="7" width="15" height="12" rx="2"/>'
    '<path d="M7 7V5a2 2 0 0 1 2-2h11a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-3"/>',
}
# The app icon, drawn in lines: the hole with its disk.
MARK = (
    '<circle cx="14" cy="14" r="5"/>'
    '<ellipse cx="14" cy="14" rx="9.5" ry="2.6" transform="rotate(-15 14 14)"/>'
)


def lines(body: str, size: int, view: int, stroke: str = "#FFFFFF", width: float = 2) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
        f'viewBox="0 0 {view} {view}" fill="none" stroke="{stroke}" stroke-width="{width}" '
        f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>\n'
    )


def key(glyph: str, on: bool, named: bool = False) -> str:
    """72 px: NOVA's dark background with a purple glow and the glyph. With a name on
    the key, the glyph is smaller and sits at the top, so up to three lines fit under it."""
    p = PALETTE
    color = p["accent_light"] if on else "#665F77"  # off: the app's field_border shade
    glow = p["accent"] if on else p["border"]
    cy, place = (
        (14, "translate(25.2 3) scale(0.9)") if named else (27, "translate(16.8 7.5) scale(1.6)")
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="72" height="72" viewBox="0 0 72 72">'
        "<defs>"
        f'<radialGradient id="g" cx="36" cy="{cy}" r="34" gradientUnits="userSpaceOnUse">'
        f'<stop offset="0" stop-color="{glow}" stop-opacity="{0.55 if on else 0.35}"/>'
        f'<stop offset="1" stop-color="{p["background"]}" stop-opacity="0"/>'
        "</radialGradient></defs>"
        f'<rect width="72" height="72" fill="{p["background"]}"/>'
        '<rect width="72" height="72" fill="url(#g)"/>'
        f'<g transform="{place}" fill="none" stroke="{color}" '
        f'stroke-width="{2 if named else 1.6}" stroke-linecap="round" stroke-linejoin="round">'
        f"{GLYPHS[glyph]}</g></svg>\n"
    )


def main() -> None:
    QApplication.instance() or QApplication([])
    (IMGS / "plugin").mkdir(parents=True, exist_ok=True)
    icon_pixmap(256).save(str(IMGS / "plugin" / "icon.png"), "PNG")
    icon_pixmap(512).save(str(IMGS / "plugin" / "icon@2x.png"), "PNG")
    (IMGS / "plugin" / "category.svg").write_text(lines(MARK, 28, 28, width=1.8), "utf-8")
    for name in GLYPHS:
        folder = IMGS / "actions" / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "icon.svg").write_text(lines(GLYPHS[name], 20, 24), "utf-8")
        for named in (False, True):
            stem = "key-named" if named else "key"
            (folder / f"{stem}.svg").write_text(key(name, True, named), "utf-8")
            (folder / f"{stem}-off.svg").write_text(key(name, False, named), "utf-8")
    print(f"Wrote {IMGS}")


if __name__ == "__main__":
    main()
