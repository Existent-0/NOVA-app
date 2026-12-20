"""Read CHANGELOG.md: the release notes the app shows in What's New, and the release page
uses. The layout is described in docs/WHATS_NEW.md:

    ## 0.12.0 · January 10, 2027
    One-line summary.
    ### Highlights / ### Improvements / ### Fixes
    - **Title.** Text.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

FILE_NAME = "CHANGELOG.md"
MAX_HIGHLIGHTS = 5
SECTIONS = ("Highlights", "Improvements", "Fixes")

_VERSION = re.compile(r"^## +(\d+(?:\.\d+)*)\b\s*(?:[·\-–—]\s*(.*))?$")
_SECTION = re.compile(r"^### +(.+?)\s*$")


@dataclass
class Release:
    version: str
    date: str = ""
    summary: str = ""
    sections: dict[str, list[str]] = field(default_factory=dict)
    text: str = ""  # the version's Markdown, without its "## " heading line

    @property
    def highlights(self) -> list[str]:
        return self.sections.get("Highlights", [])


def version_key(version: str) -> tuple[int, ...]:
    """'0.10.0' -> (0, 10, 0), so 0.10 sorts after 0.9."""
    try:
        return tuple(int(p) for p in version.strip().lstrip("v").split("."))
    except ValueError:
        return ()


def parse(text: str) -> list[Release]:
    """Every version in the changelog, in file order (newest first)."""
    releases: list[Release] = []
    cur: Release | None = None
    section = ""
    body: list[str] = []
    item: list[str] | None = None

    def close() -> None:
        if cur is not None:
            cur.text = "\n".join(body).strip()

    for line in text.splitlines():
        m = _VERSION.match(line)
        if m:
            close()
            cur = Release(m.group(1), (m.group(2) or "").strip())
            releases.append(cur)
            section, body, item = "", [], None
            continue
        if cur is None:
            continue
        body.append(line)
        s = _SECTION.match(line)
        if s:
            section, item = s.group(1), None
            cur.sections.setdefault(section, [])
            continue
        stripped = line.strip()
        if section and stripped.startswith(("- ", "* ")):
            item = [stripped[2:].strip()]
            cur.sections[section].append(item[0])
        elif section and stripped and item is not None:  # a wrapped bullet
            item.append(stripped)
            cur.sections[section][-1] = " ".join(item)
        elif not section and stripped and not cur.summary:
            cur.summary = stripped
        elif not stripped:
            item = None
    close()
    return releases


def find(releases: list[Release], version: str) -> Release | None:
    want = version_key(version)
    return next((r for r in releases if version_key(r.version) == want), None)


def newer_than(releases: list[Release], seen: str | None, current: str) -> list[Release]:
    """The releases after the one last seen, up to the running version, newest first. With
    nothing seen yet (an update from before What's New existed): just the running one."""
    top = version_key(current)
    if not seen:
        r = find(releases, current)
        return [r] if r else []
    low = version_key(seen)
    picked = [r for r in releases if low < version_key(r.version) <= top]
    return sorted(picked, key=lambda r: version_key(r.version), reverse=True)


def path() -> Path:
    """The bundled copy (assets/, next to the user guide), or the repository's own file
    when running from source."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / "assets" / FILE_NAME
    return Path(__file__).resolve().parents[1] / FILE_NAME


def load() -> list[Release]:
    try:
        return parse(path().read_text(encoding="utf-8"))
    except OSError:
        return []
