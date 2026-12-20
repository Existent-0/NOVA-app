"""global.ini label lookup and user.cfg language detection."""

from __future__ import annotations

import re
from pathlib import Path

DEFAULT_LANGUAGE = "english"


def parse_global_ini(data: bytes) -> dict[str, str]:
    """Parse "key=value" lines. Keys are stored lower-case; a ",P" suffix is dropped."""
    text = data.decode("utf-8-sig", "replace")
    labels: dict[str, str] = {}
    for line in text.splitlines():
        if not line or line[0] in ";#" or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if "," in key:
            key = key.split(",", 1)[0]
        # Labels carry literal "\n" line breaks for the game's two-line buttons.
        labels[key.lower()] = " ".join(value.replace("\\n", " ").split())
    return labels


class Labels:
    def __init__(self, table: dict[str, str] | None = None) -> None:
        self.table = table or {}

    def get(self, key: str | None, fallback: str = "") -> str:
        if not key:
            return fallback
        k = key.strip()
        if k.startswith("@"):
            k = k[1:]
        if not k:
            return fallback
        return self.table.get(k.lower(), fallback)


def read_language(channel: Path) -> str:
    cfg = channel / "user.cfg"
    try:
        text = cfg.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return DEFAULT_LANGUAGE
    m = re.search(r"^\s*g_language\s*=\s*(\S+)", text, re.MULTILINE | re.IGNORECASE)
    return m.group(1).strip().lower() if m else DEFAULT_LANGUAGE


def humanize(name: str) -> str:
    """Fallback label from an action name: "v_toggle_landing_system" -> "Toggle Landing System"."""
    n = re.sub(r"^(v_|ui_|pc_)", "", name)
    return " ".join(w.capitalize() for w in n.replace("-", "_").split("_") if w)
