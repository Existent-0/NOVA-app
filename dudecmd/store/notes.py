"""Notes (spec 7A.4): one JSON file per note in <app data>/notes, with a Markdown copy
beside it so a note can be read outside NOVA. Never sent anywhere."""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from dudecmd.store.files import data_root

LOOK = {"background": "#14121C", "text": "#ECE8F4", "opacity": 0.85, "font": "Lato", "size": 11}
MIN_CONTRAST = 4.5
LIGHT_TEXT, DARK_TEXT = "#ECE8F4", "#16141C"
# Background presets, each with a text color it passes 4.5:1 with (a test checks).
PRESETS = (
    ("Void", "#14121C", LIGHT_TEXT),
    ("Slate", "#1E2733", LIGHT_TEXT),
    ("Moss", "#16261D", LIGHT_TEXT),
    ("Wine", "#2B1420", LIGHT_TEXT),
    ("Paper", "#F1EDE3", DARK_TEXT),
    ("Sticky", "#F6E58D", DARK_TEXT),
)


def contrast(fg: str, bg: str) -> float:
    """WCAG contrast ratio between two #RRGGBB colors."""

    def lum(c: str) -> float:
        rgb = [int(c[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        lin = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in rgb]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    a, b = sorted((lum(fg), lum(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def text_for(background: str) -> str:
    """The light or dark text color that reads better on this background."""
    light, dark = contrast(LIGHT_TEXT, background), contrast(DARK_TEXT, background)
    return LIGHT_TEXT if light >= dark else DARK_TEXT


def nearest_passing(background: str, text: str) -> str:
    """The background closest to this one (same hue, lightness moved away from the text)
    that passes 4.5:1 with the text."""
    import colorsys

    if contrast(text, background) >= MIN_CONTRAST:
        return background
    r, g, b = (int(background[i : i + 2], 16) / 255 for i in (1, 3, 5))
    h, lightness, s = colorsys.rgb_to_hls(r, g, b)
    # Light text: darken the background. Dark text: lighten it.
    step = -0.01 if contrast(text, "#000000") > contrast(text, "#FFFFFF") else 0.01
    while 0.0 <= lightness <= 1.0:
        lightness += step
        rr, gg, bb = colorsys.hls_to_rgb(h, min(1.0, max(0.0, lightness)), s)
        c = "#{:02X}{:02X}{:02X}".format(*(round(v * 255) for v in (rr, gg, bb)))
        if contrast(text, c) >= MIN_CONTRAST:
            return c
    return "#000000" if step < 0 else "#FFFFFF"


def notes_dir() -> Path:
    d = data_root() / "notes"
    d.mkdir(parents=True, exist_ok=True)
    return d


@dataclass
class Note:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    name: str = "Note"
    # A note shows over the game until the player hides it (Hide Note, "hide notes").
    shown: bool = True
    # Pinned: stays on screen when editing ends. Not pinned: goes away with it.
    pin: bool = True
    # The overlay system reads and writes "geometry" here, like the other overlays' config.
    cfg: dict = field(default_factory=dict)
    look: dict = field(default_factory=lambda: dict(LOOK))
    html: str = ""
    markdown: str = ""

    @classmethod
    def from_json(cls, d: dict) -> Note:
        # "pinned" (before 0.15.3) is left behind: every note starts pinned again.
        keys = ("id", "name", "shown", "pin", "cfg", "html", "markdown")
        known = {k: d[k] for k in keys if k in d}
        note = cls(**known)
        note.look = {**LOOK, **(d.get("look") or {})}
        return note


def load_notes(folder: Path | None = None) -> list[Note]:
    folder = Path(folder) if folder else notes_dir()
    out = []
    for p in sorted(folder.glob("*.json")):
        try:
            out.append(Note.from_json(json.loads(p.read_text(encoding="utf-8"))))
        except (OSError, ValueError, TypeError):
            continue  # a broken file never stops the others from loading
    return out


def save_note(note: Note, folder: Path | None = None) -> Path:
    """Atomic: a crash mid-save leaves the last good copy."""
    folder = Path(folder) if folder else notes_dir()
    path = folder / f"{note.id}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(note), indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)
    (folder / f"{note.id}.md").write_text(note.markdown, encoding="utf-8")
    return path


def delete_note(note_id: str, folder: Path | None = None) -> None:
    folder = Path(folder) if folder else notes_dir()
    for ext in (".json", ".md"):
        (folder / f"{note_id}{ext}").unlink(missing_ok=True)
