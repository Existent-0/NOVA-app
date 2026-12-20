"""What's New: after an update, a slim banner offers the highlights of the new version (and
any skipped ones). File › What's New opens the same window any time.

The notes come from CHANGELOG.md, bundled with the app, so this works offline and on
Linux too. A brand new install doesn't get the banner; the tour covers that.
"""

from __future__ import annotations

import html
import logging
import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
)

from dudecmd import __version__, changelog
from dudecmd.changelog import Release

log = logging.getLogger(__name__)
CHANGELOG_URL = "https://github.com/{repo}/blob/main/CHANGELOG.md"


def _inline(text: str) -> str:
    """The little Markdown the notes use: **bold** and `code`."""
    out = html.escape(text, quote=False)
    out = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", out)
    return re.sub(r"`(.+?)`", r"<code>\1</code>", out)


def _bullet(text: str, colors: dict) -> str:
    """'**Title.** Text' as a bold title line with the text under it; plain text as is."""
    m = re.match(r"\*\*(.+?)\*\*\s*(.*)", text)
    if m:
        title, rest = m.group(1).rstrip("."), m.group(2)
        return (
            f"<p style='margin:0 0 2px 0; font-weight:600; color:{colors['text']}'>"
            f"{_inline(title)}</p>"
            f"<p style='margin:0 0 14px 0; color:{colors['text_dim']}'>{_inline(rest)}</p>"
        )
    return f"<p style='margin:0 0 8px 0; color:{colors['text_dim']}'>• {_inline(text)}</p>"


def render(releases: list[Release], colors: dict, *, full: bool = False) -> str:
    """HTML for the window: each version's summary and highlights (full: every section)."""
    parts = []
    for i, r in enumerate(releases):
        top = 0 if i == 0 else 26
        when = f" · {html.escape(r.date)}" if r.date else ""
        parts.append(
            f"<p style='margin:{top}px 0 2px 0; font-size:15pt; font-weight:600; "
            f"color:{colors['accent_light']}'>Version {html.escape(r.version)}"
            f"<span style='font-size:10pt; font-weight:400; color:{colors['muted']}'>"
            f"{when}</span></p>"
        )
        if r.summary:
            parts.append(
                f"<p style='margin:0 0 12px 0; color:{colors['muted']}'>{_inline(r.summary)}</p>"
            )
        names = changelog.SECTIONS if full else ("Highlights",)
        items = {n: r.sections.get(n, []) for n in names}
        if not full and not items["Highlights"]:  # a small release: show what it has
            items = {n: r.sections.get(n, []) for n in changelog.SECTIONS}
        for name, bullets in items.items():
            if not bullets:
                continue
            if full or name != "Highlights":
                parts.append(
                    f"<p style='margin:10px 0 6px 0; font-size:9pt; font-weight:600; "
                    f"letter-spacing:1px; color:{colors['muted']}'>{name.upper()}</p>"
                )
            parts.extend(_bullet(b, colors) for b in bullets)
    return "".join(parts)


def _colors() -> dict:
    from dudecmd.ui.theme import _mix
    from dudecmd.ui.widgets.common import PALETTE

    text, muted = PALETTE.get("text", "#ECE8F4"), PALETTE.get("muted", "#9D96AE")
    return {
        "text": text,
        "text_dim": _mix(text, muted, 0.35),  # body text: a touch softer than the titles
        "muted": PALETTE.get("muted", "#9D96AE"),
        "accent_light": PALETTE.get("accent_light", "#B497E0"),
    }


class WhatsNewDialog(QDialog):
    def __init__(self, releases: list[Release] | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("What's New in NOVA")
        self.resize(640, 600)
        self.all = changelog.load()
        self.releases = releases if releases else self.all[:1]
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 12)
        lay.setSpacing(12)
        title = QLabel("What's New")
        title.setObjectName("title")
        lay.addWidget(title)
        self.view = QTextBrowser()
        self.view.setObjectName("guide")
        self.view.setOpenExternalLinks(True)
        self.view.document().setDocumentMargin(20)
        lay.addWidget(self.view, 1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.buttons.rejected.connect(self.reject)
        self.full_btn = QPushButton("Full Changelog")
        self.full_btn.setCheckable(True)
        self.full_btn.setToolTip("Every version, with all the smaller changes and fixes")
        self.full_btn.toggled.connect(self._fill)
        foot = QHBoxLayout()
        foot.addWidget(self.full_btn)
        foot.addStretch(1)
        foot.addWidget(self.buttons)
        lay.addLayout(foot)
        self._fill(False)

    def _fill(self, full: bool) -> None:
        self.full_btn.setText("Just the Highlights" if full else "Full Changelog")
        shown = self.all if full else self.releases
        if not shown:
            self.view.setHtml(
                "<p>The release notes are missing from this install. You can read them on "
                f"<a href='{self._url()}'>GitHub</a>.</p>"
            )
            return
        self.view.setHtml(render(shown, _colors(), full=full))
        self.view.verticalScrollBar().setValue(0)

    def _url(self) -> str:
        from dudecmd.update import REPO

        return CHANGELOG_URL.format(repo=REPO)


class WhatsNewBanner(QFrame):
    """ "Updated to 0.12.0" with See What's New and Dismiss. Lives in the window, so it never
    pops up over the game."""

    def __init__(self, window) -> None:
        super().__init__()
        self.window_ = window
        self.releases: list[Release] = []
        self.setObjectName("updateBanner")
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 6, 10, 6)
        h.setSpacing(8)
        self.text = QLabel()
        self.text.setObjectName("updateText")
        h.addWidget(self.text, 1)
        self.see = QPushButton("See What's New")
        self.see.setObjectName("primary")
        self.dismiss = QPushButton("Dismiss")
        self.dismiss.setObjectName("bannerButton")
        for b in (self.see, self.dismiss):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            h.addWidget(b)
        self.see.clicked.connect(self._see)
        self.dismiss.clicked.connect(self.done)
        self.hide()

    def offer(self, releases: list[Release]) -> None:
        self.releases = releases
        self.text.setText(f"Updated to {__version__}.")
        self.show()

    def _see(self) -> None:
        self.done()
        WhatsNewDialog(self.releases, self.window_).exec()

    def done(self) -> None:
        self.hide()
        mark_seen(self.window_.service.config)


def mark_seen(config: dict, version: str | None = None) -> None:
    from dudecmd.store.config import save_config

    version = version or __version__
    if config["ui"].get("last_seen_version") == version:
        return
    config["ui"]["last_seen_version"] = version
    try:
        save_config(config)
    except OSError:
        log.exception("Couldn't save the last seen version")


def check(window, config: dict, *, first_run: bool) -> list[Release]:
    """At start: offer the notes of any versions the player hasn't seen. Returns them."""
    ui = config["ui"]
    if first_run:  # a new install: nothing is "new" yet
        mark_seen(config)
        return []
    unseen = changelog.newer_than(changelog.load(), ui.get("last_seen_version"), __version__)
    if not unseen:
        mark_seen(config)
        return []
    if not ui.get("whats_new", True):
        mark_seen(config)
        return []
    window.whats_new_banner.offer(unseen)
    return unseen
