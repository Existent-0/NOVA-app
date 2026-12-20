"""Themes: themes/<name>/ holds theme.json (palette, fonts), style.qss and images.

The default "nova" theme ships next to the app; user themes go in
%APPDATA%\\NOVA\\themes\\ and win over a bundled theme of the same name.
"""

from __future__ import annotations

import json
import random
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from dudecmd.store.files import data_root

DEFAULT_THEME = "nova"
IMAGE_TYPES = {".png", ".jpg", ".jpeg"}


def resource_root() -> Path:
    """The install folder (frozen build) or the repository root (development)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parents[2]


def theme_dirs(name: str) -> list[Path]:
    return [data_root() / "themes" / name, resource_root() / "themes" / name]


@dataclass
class Theme:
    name: str
    folder: Path | None
    palette: dict[str, str]
    font: str = "Segoe UI"
    title_font: str = "Bahnschrift"  # headings, navigation, buttons (ships with Windows)
    mono_font: str = "Consolas"
    font_size: int = 10
    backdrop_opacity: float = 0.15
    qss: str = ""
    images: dict[str, list[Path]] = field(default_factory=dict)
    # The name beside the logo in the top bar: "" for none, else what's under it
    # ("name" alone, or a tagline). See ui/main_window.py, _wordmark.
    wordmark: str = ""
    wordmark_font: str = ""  # the name's font; the title font if empty
    pill: bool = False  # round pills: the tab tray's picked tab is rounded to match

    def color(self, role: str) -> str:
        return self.palette.get(role, "#FF00FF")

    def image(self, slot: str) -> Path | None:
        """A random image for a slot (splash, backdrop, header), or None."""
        options = self.images.get(slot) or []
        return random.choice(options) if options else None

    def register_fonts(self) -> list[str]:
        """Load the theme's bundled fonts (fonts/*.ttf, *.otf) so the QSS can name them.
        Needs a QApplication. Returns the families that were added."""
        if not self.folder or not (self.folder / "fonts").is_dir():
            return []
        from PySide6.QtGui import QFontDatabase

        families: list[str] = []
        for f in sorted((self.folder / "fonts").iterdir()):
            if f.suffix.lower() in (".ttf", ".otf"):
                fid = QFontDatabase.addApplicationFont(str(f))
                if fid >= 0:
                    families += QFontDatabase.applicationFontFamilies(fid)
        return sorted(set(families))

    def stylesheet(self) -> str:
        values = {
            **self.palette,
            **derived_colors(self.palette),
            "font": self.font,
            "title_font": self.title_font,
            "images": (self.folder / "images").as_posix() if self.folder else "",
            "mono_font": self.mono_font,
            "font_size": str(self.font_size),
        }
        return re.sub(r"\{(\w+)\}", lambda m: values.get(m.group(1), m.group(0)), self.qss)


def _mix(a: str, b: str, t: float) -> str:
    """The color t of the way from a to b (hex)."""
    ca = [int(a[i : i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(ca, cb, strict=True))


def derived_colors(p: dict[str, str]) -> dict[str, str]:
    """Shades the stylesheet uses that follow from the palette, so a palette change
    (or high contrast) carries through."""
    a = p.get("accent", "#7851A9")
    r, g, b = (int(a[i : i + 2], 16) for i in (1, 3, 5))
    return {
        "accent_tint": f"rgba({r}, {g}, {b}, 0.30)",  # a selected row
        "accent_wash": f"rgba({r}, {g}, {b}, 0.12)",  # a picked choice card
        "hairline": _mix(p.get("surface", "#17141F"), p.get("border", "#2F2840"), 0.45),
        "faint": _mix(p.get("muted", "#9D96AE"), p.get("surface", "#17141F"), 0.35),
        # A text box's edge: at least 3:1 against the page, so a box never melts into it.
        "field_border": _mix(p.get("border", "#2F2840"), p.get("muted", "#9D96AE"), 0.5),
        # Red text on a delete button's dark red: comfortably over 4.5:1.
        "danger_text": _mix(p.get("error", "#E05561"), "#FFFFFF", 0.25),
        # A primary button under the mouse: a step toward accent_light.
        "accent_hover": _mix(a, p.get("accent_light", "#B497E0"), 0.3),
        # Behind a warning card: a little warning color in the page background.
        "warning_wash": _mix(p.get("background", "#0E0C14"), p.get("warning", "#E0A23A"), 0.13),
    }


FALLBACK_PALETTE = {
    "background": "#0E0C14",
    "surface": "#17141F",
    "raised": "#221D2E",
    "border": "#2F2840",
    "accent": "#7851A9",
    "accent_deep": "#4B2A73",
    "accent_light": "#B497E0",
    "text": "#ECE8F4",
    "muted": "#9D96AE",
    "success": "#3FB68B",
    "warning": "#E0A23A",
    "error": "#E05561",
    "info": "#6FA8E8",
}


def load_theme(name: str = DEFAULT_THEME) -> Theme:
    for folder in theme_dirs(name) + theme_dirs(DEFAULT_THEME):
        spec = folder / "theme.json"
        if not spec.is_file():
            continue
        try:
            data = json.loads(spec.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        qss_file = folder / "style.qss"
        images = {}
        for slot in ("splash", "backdrop", "header"):
            d = folder / "images" / slot
            images[slot] = (
                sorted(p for p in d.iterdir() if p.suffix.lower() in IMAGE_TYPES)
                if d.is_dir()
                else []
            )
        return Theme(
            name=data.get("name", folder.name),
            folder=folder,
            palette={**FALLBACK_PALETTE, **data.get("palette", {})},
            font=data.get("font", "Segoe UI"),
            title_font=data.get("title_font", data.get("font", "Bahnschrift")),
            mono_font=data.get("mono_font", "Consolas"),
            font_size=int(data.get("font_size", 10)),
            backdrop_opacity=float(data.get("backdrop_opacity", 0.15)),
            qss=qss_file.read_text(encoding="utf-8") if qss_file.is_file() else "",
            images=images,
            wordmark=str(data.get("wordmark", "")),
            pill=bool(data.get("pill", False)),
            wordmark_font=str(data.get("wordmark_font", "")),
        )
    return Theme("built-in", None, dict(FALLBACK_PALETTE))


def contrast_ratio(fg: str, bg: str) -> float:
    """WCAG contrast ratio between two #RRGGBB colors."""

    def lum(c: str) -> float:
        rgb = [int(c[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        lin = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in rgb]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    a, b = sorted((lum(fg), lum(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)
