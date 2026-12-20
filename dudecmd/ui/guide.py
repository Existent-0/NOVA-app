"""The User Guide (F1): assets/guide.md shown with a list of sections to jump between."""

from __future__ import annotations

import re
import sys
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QTextBlockFormat, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QListWidget,
    QTextBrowser,
    QVBoxLayout,
)


def guide_path() -> Path:
    base = (
        Path(sys.executable).parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parents[2]
    )
    return base / "assets" / "guide.md"


def privacy_path() -> Path:
    """The privacy policy: bundled in assets/ by tools/release.py, docs/ from source."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / "assets" / "PRIVACY_POLICY.md"
    return Path(__file__).resolve().parents[2] / "docs" / "PRIVACY_POLICY.md"


def sections(text: str) -> list[str]:
    """The guide's top-level section headings, in order."""
    return re.findall(r"^## (.+)$", text, flags=re.MULTILINE)


# Space above and below each heading level, and the heading text size (pt).
HEADING_SPACE = {1: (0, 10, 20), 2: (34, 10, 15), 3: (22, 6, 12), 4: (16, 4, 11)}
PARAGRAPH_AFTER = 10
LIST_AFTER = 4
LINE_HEIGHT = 140  # percent


def style_guide(doc, *, title_font: str = "", accent: str = "", muted: str = "") -> None:
    """Give the rendered Markdown room to breathe: clear space above each section,
    headings in the title font and accent color, and looser paragraphs and lists."""
    cursor = QTextCursor(doc)
    block = doc.begin()
    while block.isValid():
        fmt = QTextBlockFormat()
        level = block.blockFormat().headingLevel()
        cursor.setPosition(block.position())
        if level:
            top, bottom, size = HEADING_SPACE.get(level, HEADING_SPACE[3])
            if block == doc.begin():
                top = 0
            fmt.setTopMargin(top)
            fmt.setBottomMargin(bottom)
            cursor.mergeBlockFormat(fmt)
            ch = QTextCharFormat()
            ch.setFontPointSize(size)
            ch.setFontWeight(QFont.Weight.DemiBold)
            if title_font:
                ch.setFontFamilies([title_font])
            color = accent if level == 2 else ("" if level == 1 else muted)
            if color:
                ch.setForeground(QColor(color))
            end = block.position() + block.length() - 1
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            cursor.mergeCharFormat(ch)
        else:
            fmt.setLineHeight(LINE_HEIGHT, 1)  # 1 = ProportionalHeight
            fmt.setBottomMargin(LIST_AFTER if block.textList() else PARAGRAPH_AFTER)
            fmt.setTopMargin(0)
            cursor.mergeBlockFormat(fmt)
        block = block.next()


class GuideDialog(QDialog):
    """A Markdown document with its sections listed on the left: the User Guide, or the
    privacy policy."""

    def __init__(self, parent=None, *, path: Path | None = None, title: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle(title or "NOVA User Guide")
        self.resize(980, 720)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 12)
        lay.setSpacing(12)
        body = QHBoxLayout()
        body.setSpacing(12)
        self.nav = QListWidget()
        self.nav.setObjectName("settingsNav")
        self.nav.setFixedWidth(220)
        self.view = QTextBrowser()
        self.view.setObjectName("guide")
        self.view.setOpenExternalLinks(True)
        try:
            text = (path or guide_path()).read_text(encoding="utf-8")
        except OSError:
            name = title or "User Guide"
            text = f"# {name}\n\nThis file is missing from this install."
        self.view.setMarkdown(text)
        self.view.document().setDocumentMargin(22)
        from dudecmd.ui.widgets.common import PALETTE

        theme = getattr(parent, "theme", None)
        style_guide(
            self.view.document(),
            title_font=getattr(theme, "title_font", "") or "",
            accent=PALETTE.get("accent_light", ""),
            muted=PALETTE.get("text", ""),
        )
        self.nav.addItem("Introduction")
        for title in sections(text):
            self.nav.addItem(title)
        self.nav.currentRowChanged.connect(self._jump)
        body.addWidget(self.nav)
        body.addWidget(self.view, 1)
        lay.addLayout(body, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def _jump(self, row: int) -> None:
        if row <= 0:
            self.view.verticalScrollBar().setValue(0)
            return
        title = self.nav.item(row).text()
        doc = self.view.document()
        block = doc.begin()
        while block.isValid():
            if block.text().strip() == title and block.blockFormat().headingLevel() == 2:
                cursor = self.view.textCursor()
                cursor.setPosition(block.position())
                self.view.setTextCursor(cursor)
                bar = self.view.verticalScrollBar()
                bar.setValue(bar.maximum())  # then back, so the heading lands at the top
                self.view.ensureCursorVisible()
                return
            block = block.next()
