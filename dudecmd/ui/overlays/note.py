"""A note over the game (spec Epic E): rich text the player edits, and that stays up.

Two states (spec 3.3):
* editing: takes the mouse and keyboard, shows the toolbar and a 1 px accent edge.
  Opened by the player only (Overlay Focus, a phrase, the tray, Settings), ready to type
  in. Esc or the key again closes it, and focus goes back to the window that was in front
  (the game). It never closes by itself.
* closed: click-through, never focused, read-only. A pinned note stays on screen; one
  that isn't pinned goes away when editing ends. ✕ (Close) puts any note away until it's
  shown again ("show notes", a macro pad button, Settings). Over the game only, like
  every overlay that stays up.

Formatting is Qt's own rich text. Each change saves a second later.
"""

from __future__ import annotations

import re

from PySide6.QtCore import QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QShortcut,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextListFormat,
)
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QTextEdit,
    QVBoxLayout,
)

from dudecmd.store.notes import Note, save_note
from dudecmd.ui.overlays.panel import GRIP, PanelOverlay
from dudecmd.ui.widgets.common import PALETTE

SAVE_MS = 1000  # changes save this long after the last one
MIN_W, MIN_H = 340, 150  # room for both toolbar rows, and a line or two of text
SIZES = (("Small", 9), ("Normal", 11), ("Large", 14), ("Huge", 18))
OWN_FONTS = ("Lato", "Saira Semi Condensed")  # NOVA's own
# Fonts the system already has, listed only when installed. Never bundled for notes.
SYSTEM_FONTS = ("Segoe UI", "Consolas", "Georgia", "Cascadia Mono", "Sans Serif", "Serif",
                "Monospace", "DejaVu Sans", "DejaVu Serif", "DejaVu Sans Mono")  # fmt: skip


def note_fonts() -> list[str]:
    from PySide6.QtGui import QFontDatabase

    have = set(QFontDatabase.families())
    return [*OWN_FONTS, *(f for f in SYSTEM_FONTS if f in have)]  # ours ship with the app


CHECKED = QTextBlockFormat.MarkerType.Checked
UNCHECKED = QTextBlockFormat.MarkerType.Unchecked
NO_MARKER = QTextBlockFormat.MarkerType.NoMarker
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
# Plain text that is really Markdown: a list, a check box, or a heading at a line start.
_MARKDOWN_LINE = re.compile(r"^\s*(?:[-*+] (?:\[[ xX]\] )?|\d+[.)] |#{1,6} )\S", re.MULTILINE)
_HTML_IMAGE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)


def clean_markdown(md: str) -> str:
    """Markdown with its pictures taken out (notes hold text only)."""
    return _HTML_IMAGE.sub("", _IMAGE.sub("", md))


def plain_text(md: str) -> str:
    """A note as plain text: list marks and check boxes kept, emphasis and # dropped."""
    out = []
    for line in md.splitlines():
        line = re.sub(r"^#{1,6}\s+", "", line)
        line = re.sub(r"(\*\*|__)(.+?)\1", r"\2", line)
        line = re.sub(r"(?<![\w*])[*_](?!\s)(.+?)(?<!\s)[*_](?![\w*])", r"\1", line)
        out.append(line)
    return "\n".join(out).strip() + "\n"


def trash_icon(color: str) -> QIcon:
    """A bin with a lid, for Delete."""
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawLine(12, 16, 52, 16)  # the lid
    p.drawLine(25, 16, 27, 9)
    p.drawLine(27, 9, 37, 9)
    p.drawLine(37, 9, 39, 16)
    p.drawLine(17, 22, 20, 56)  # the bin
    p.drawLine(20, 56, 44, 56)
    p.drawLine(44, 56, 47, 22)
    p.drawLine(27, 27, 28, 49)  # its ribs
    p.drawLine(37, 27, 36, 49)
    p.end()
    return QIcon(pm)


def show_pin_state(button: QPushButton, on: bool, ink: str) -> None:
    """A pin button that reads at a glance: pinned is a solid accent tile with a light
    thumbtack, not pinned an empty outlined tile with an outline one."""
    if on:
        button.setIcon(pin_icon(True, PALETTE["text"]))
        button.setStyleSheet(
            f"QPushButton {{ background: {PALETTE['accent']}; border: 1px solid"
            f" {PALETTE['accent_light']}; border-radius: 5px; }}"
            f"QPushButton:hover {{ background: {PALETTE['accent_light']}; }}"
        )
    else:
        line = QColor(ink)
        line.setAlpha(110)
        hover = QColor(ink)
        hover.setAlpha(40)
        button.setIcon(pin_icon(False, ink))
        button.setStyleSheet(
            f"QPushButton {{ background: transparent; border: 1px solid"
            f" {line.name(QColor.NameFormat.HexArgb)}; border-radius: 5px; }}"
            f"QPushButton:hover {{ background: {hover.name(QColor.NameFormat.HexArgb)}; }}"
        )


def pin_icon(filled: bool, color: str) -> QIcon:
    """A thumbtack, leaning like it was just pushed in. Its state shows by shape: solid
    when pinned, an outline when not (not only by color)."""
    from PySide6.QtGui import QPainterPath

    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(32, 32)
    p.rotate(40)
    p.translate(-32, -32)
    c = QColor(color)
    body = QPainterPath()
    body.addRoundedRect(QRectF(22, 4, 20, 7), 3, 3)  # the cap you press
    body.moveTo(26, 11)  # the waist, narrowing then flaring into the collar
    body.lineTo(38, 11)
    body.lineTo(36, 26)
    body.lineTo(43, 33)
    body.lineTo(21, 33)
    body.lineTo(28, 26)
    body.closeSubpath()
    p.setPen(
        QPen(c, 3.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    )
    p.setBrush(c if filled else Qt.BrushStyle.NoBrush)
    p.drawPath(body.simplified())
    p.setPen(QPen(c, 3.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(32, 34, 32, 58)  # the needle
    p.end()
    return QIcon(pm)


class TitleLabel(QLabel):
    """The note's name. A long one ends in "…" instead of being cut mid-letter."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.setMinimumWidth(24)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.set_full(text)

    def set_full(self, text: str) -> None:
        self.full = text
        self.setToolTip(f"{text}\nDrag to move the note")
        self._fit()

    def _fit(self) -> None:
        self.setText(
            self.fontMetrics().elidedText(self.full, Qt.TextElideMode.ElideRight, self.width())
        )

    def resizeEvent(self, e) -> None:  # noqa: N802
        super().resizeEvent(e)
        self._fit()


class NoteText(QTextEdit):
    """The text: list typing, check boxes that toggle, and paste that keeps only what a
    note can show."""

    activity = Signal()
    wants_keys = Signal()  # clicked into to type: the note needs the keyboard

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("noteText")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAcceptRichText(True)
        self.setTabChangesFocus(True)  # Tab moves to the toolbar and back
        self.viewport().setAutoFillBackground(False)
        self.setStyleSheet("QTextEdit#noteText { background: transparent; border: none; }")

    # -- check boxes --
    def toggle_check(self, cursor: QTextCursor | None = None) -> bool:
        c = cursor or self.textCursor()
        fmt = c.blockFormat()
        if fmt.marker() == NO_MARKER:
            return False
        fmt.setMarker(UNCHECKED if fmt.marker() == CHECKED else CHECKED)
        c.setBlockFormat(fmt)
        return True

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override
        """A click on a check box's mark (left of the line's text) ticks it."""
        if not self.isReadOnly() and event.button() == Qt.MouseButton.LeftButton:
            c = self.cursorForPosition(event.position().toPoint())
            if c.blockFormat().marker() != NO_MARKER:
                line = self.cursorRect(QTextCursor(c.block()))
                if event.position().x() < line.left():
                    self.toggle_check(QTextCursor(c.block()))
                    self.activity.emit()
                    return  # ticking a box doesn't take the keyboard from the game
        if not self.isReadOnly():
            self.wants_keys.emit()
        super().mousePressEvent(event)

    # -- list typing: "- ", "1. ", "[ ] " start a list --
    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
        from PySide6.QtGui import QKeySequence

        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy_selection()
            return
        if event.matches(QKeySequence.StandardKey.Cut):
            self.copy_selection(cut=True)
            return
        self.activity.emit()
        mods = event.modifiers()
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and mods & (
            Qt.KeyboardModifier.ControlModifier
        ):
            self.toggle_check()
            return
        super().keyPressEvent(event)
        if event.text() == " ":
            self._list_typing()

    def _list_typing(self) -> None:
        c = self.textCursor()
        block = c.block()
        if block.textList() is not None:
            return
        before = block.text()[: c.positionInBlock()]
        style = {
            "- ": QTextListFormat.Style.ListDisc,
            "* ": QTextListFormat.Style.ListDisc,
            "1. ": QTextListFormat.Style.ListDecimal,
            "[ ] ": QTextListFormat.Style.ListDisc,
            "[] ": QTextListFormat.Style.ListDisc,
        }.get(before)
        if style is None:
            return
        c.beginEditBlock()
        c.movePosition(QTextCursor.MoveOperation.StartOfBlock)
        c.movePosition(
            QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, len(before)
        )
        c.removeSelectedText()
        lst = QTextListFormat()
        lst.setStyle(style)
        c.createList(lst)
        if before.startswith("["):
            fmt = c.blockFormat()
            fmt.setMarker(UNCHECKED)
            c.setBlockFormat(fmt)
        c.endEditBlock()

    # -- paste --
    def insertFromMimeData(self, source) -> None:  # noqa: N802 - Qt override
        """Keep bold, italics, headings and lists; drop colors, fonts, and pictures."""
        if source.hasHtml():
            doc = QTextDocument()
            doc.setHtml(source.html())
            md = clean_markdown(doc.toMarkdown())
            self.textCursor().insertMarkdown(md)
        elif source.hasText():
            text = source.text()
            if _MARKDOWN_LINE.search(text):  # a checklist from Discord, a list from a file
                self.textCursor().insertMarkdown(clean_markdown(text))
            else:
                self.textCursor().insertText(text)

    # -- copy --
    def selection_data(self):
        """The selection for the clipboard: formatting for apps that take it, and Markdown
        as the plain text, so lists and check boxes survive a paste into Discord or a text
        editor. None when nothing is selected."""
        from PySide6.QtCore import QMimeData
        from PySide6.QtGui import QTextDocumentFragment

        c = self.textCursor()
        if not c.hasSelection():
            return None
        frag = QTextDocumentFragment(c)
        data = QMimeData()
        data.setHtml(frag.toHtml())
        data.setText((frag.toMarkdown().strip() or frag.toPlainText()) + "\n")
        return data

    def copy_selection(self, *, cut: bool = False) -> None:
        from PySide6.QtWidgets import QApplication

        data = self.selection_data()
        if data is None:
            return
        QApplication.clipboard().setMimeData(data)
        if cut and not self.isReadOnly():
            self.textCursor().removeSelectedText()

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt override
        menu = self.createStandardContextMenu(event.pos())
        for a in menu.actions():
            name = a.objectName()
            if name in ("edit-copy", "edit-cut"):
                a.triggered.disconnect()
                a.triggered.connect(
                    lambda _=False, c=name == "edit-cut": self.copy_selection(cut=c)
                )
        menu.exec(event.globalPos())
        menu.deleteLater()


class NoteOverlay(PanelOverlay):
    """One note. Works with the overlay manager like the other overlays (geometry in
    `cfg`, arrange mode, Hide All), and is interactive while editing."""

    changed = Signal()  # saved; the notes list may show a new name
    switch_to = Signal(str)  # the player picked another note (its id) from the list
    new_requested = Signal()  # the + New button
    delete_requested = Signal()  # Delete Note, confirmed
    say = Signal(str)  # a short message over the game: pinned, closed

    MIN_W, MIN_H = MIN_W, MIN_H
    DEFAULT = QRect(80, 160, 400, 240)

    def __init__(self, service, note: Note, folder=None, parent=None) -> None:
        self.note = note
        super().__init__(service, f"note:{note.id}", note.name, parent)
        self.folder = folder  # None: the app's notes folder
        self.setAccessibleName(f"Note: {note.name}")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(GRIP, GRIP, GRIP, GRIP)
        lay.setSpacing(4)
        self.bar = QFrame()
        self.bar.setObjectName("noteBar")
        rows = QVBoxLayout(self.bar)
        rows.setContentsMargins(6, 2, 2, 2)
        rows.setSpacing(2)
        top, bl = QHBoxLayout(), QHBoxLayout()
        top.setSpacing(2)
        bl.setSpacing(2)
        rows.addLayout(top)
        rows.addLayout(bl)
        # Top row: which note, a new one, Pin and Close. Its empty space moves the note.
        self.switch = QComboBox()
        self.switch.setObjectName("noteSwitch")
        self.switch.setToolTip("Switch to another note")
        self.switch.setAccessibleName("Note")
        self.switch.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.switch.setMaximumWidth(200)
        self.switch.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.switch.activated.connect(self._switched)
        top.addWidget(self.switch)
        self.new_btn = self._tool("+ New", "New note", self.new_requested.emit, width=56)
        top.addWidget(self.new_btn)
        top.addStretch(1)
        self.pin = self._tool("", "Pin note", lambda: None)
        self.pin.setCheckable(True)
        self.pin.setChecked(note.pin)
        self.pin.toggled.connect(self.set_pin)
        top.addWidget(self.pin)
        self.close_btn = self._tool("✕", "Close note", self.close_note)
        self.close_btn.setToolTip("Close note: it goes away until you show it again")
        top.addWidget(self.close_btn)
        # Second row: formatting, and how solid the note is.
        self.text = NoteText()
        self.buttons: dict[str, QPushButton] = {}
        for key, text, tip, shortcut, fn in (
            ("heading", "H", "Heading", "Ctrl+1", lambda: self.set_heading(1)),
            ("bold", "B", "Bold", "Ctrl+B", self.toggle_bold),
            ("italic", "I", "Italic", "Ctrl+I", self.toggle_italic),
            ("bullets", "•", "Bullets", "Ctrl+Shift+8", lambda: self.make_list("bullets")),
            ("numbers", "1.", "Numbers", "Ctrl+Shift+7", lambda: self.make_list("numbers")),
            ("checks", "☐", "Check boxes", "Ctrl+Shift+9", lambda: self.make_list("checks")),
        ):
            b = self._tool(text, tip, fn)
            b.setToolTip(f"{tip} ({shortcut})")
            bl.addWidget(b)
            self.buttons[key] = b
            QShortcut(QKeySequence(shortcut), self, fn)
        QShortcut(QKeySequence("Ctrl+2"), self, lambda: self.set_heading(2))
        QShortcut(QKeySequence("Ctrl+0"), self, lambda: self.set_heading(0))
        self.style_btn = self._tool("Aa", "Text size and font", self._style_menu, width=30)
        bl.addWidget(self.style_btn)
        self.emoji_btn = self._tool("☺", "Emoji", self.emoji)
        self.emoji_btn.setToolTip("Emoji (Win+.)")
        bl.addWidget(self.emoji_btn)
        self.delete_btn = self._tool("", "Delete note", self.ask_delete)
        bl.addWidget(self.delete_btn)
        bl.addStretch(1)
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setObjectName("noteOpacity")
        self.opacity.setRange(30, 100)
        self.opacity.setFixedSize(70, 26)  # the handle fits inside the row, not cut off
        self.opacity.setToolTip("Opacity")
        self.opacity.setAccessibleName("Opacity")
        self.opacity.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.opacity.valueChanged.connect(self._opacity_slid)
        bl.addWidget(self.opacity)
        lay.addWidget(self.bar)
        lay.addWidget(self.text, 1)

        if note.html:
            self.text.setHtml(note.html)
        self._apply_look()
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(SAVE_MS)
        self.save_timer.timeout.connect(self.save)
        self.text.textChanged.connect(self.save_timer.start)
        self.text.activity.connect(self._active)
        self.text.wants_keys.connect(self.take_keys)
        self.drag_by(self.bar)
        self._show_pin()
        self._set_interactive(False)
        self.setGeometry(self.saved_geometry())

    # -- the overlay manager's side --
    @property
    def cfg(self) -> dict:
        return self.note.cfg

    @property
    def status(self) -> str:
        """Hide All brings back a note that was showing."""
        return "showing" if self.note.shown and not self.editing else "idle"

    @property
    def LABEL_FONT(self) -> str:  # noqa: N802 - the base class reads it like a constant
        return self.note.look.get("font") or "Lato"

    # -- the panel's hooks --
    def arranging_changed(self) -> None:
        self.text.setReadOnly(self.arranging or not self.editing)

    def show_when_closed(self) -> None:
        self._show_or_hide()

    def opened(self) -> None:
        if not self.note.shown:  # opened to type in: it's in use, so it stays up after
            self.note.shown = True
            self.save()
        self.text.setReadOnly(False)
        if self.has_keys:  # no cursor while the game has the keyboard: it would mislead
            self.text.setFocus()

    def closing(self) -> None:
        self.text.setReadOnly(True)
        if not self.note.pin:  # not pinned: done with it, so it goes
            self.note.shown = False
        if not self.text.toPlainText().strip():  # nothing in it: nothing to keep up
            self.note.shown = False
        self.save()

    # -- the bar --
    def _tool(self, text: str, name: str, fn, width: int = 28) -> QPushButton:
        b = QPushButton(text)
        b.setObjectName("noteTool")
        b.setToolTip(name)
        b.setAccessibleName(name)
        b.setFixedSize(width, 26)
        b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        b.clicked.connect(lambda _c=False: fn())
        return b

    def set_note_list(self, notes: list[tuple[str, str]]) -> None:
        """Every note, (id, name), for the switcher; this one picked."""
        self.switch.blockSignals(True)
        self.switch.clear()
        for nid, name in notes:
            self.switch.addItem(name, nid)
        i = self.switch.findData(self.note.id)
        self.switch.setCurrentIndex(max(0, i))
        self.switch.blockSignals(False)

    def _switched(self, index: int) -> None:
        nid = self.switch.itemData(index)
        if nid and nid != self.note.id:
            self.switch_to.emit(nid)

    def set_pin(self, on: bool, announce: bool = True) -> None:
        """Pinned: stays on screen when editing ends. Not pinned: goes with it."""
        changed = bool(on) != self.note.pin
        self.note.pin = bool(on)
        self._show_pin()
        if changed:
            self.save()
            if announce:
                self.say.emit(
                    "Note pinned. It stays on screen while you play."
                    if on
                    else "Note unpinned. It goes away when you press Esc."
                )

    def _show_pin(self) -> None:
        on = self.note.pin
        self.pin.blockSignals(True)
        self.pin.setChecked(on)
        self.pin.blockSignals(False)
        show_pin_state(self.pin, on, getattr(self, "ink", PALETTE["text"]))
        self.pin.setToolTip(
            "Pinned: stays on screen while you play. Click to unpin."
            if on
            else "Not pinned: goes away when you press Esc. Click to pin."
        )

    def close_note(self) -> None:
        """✕: put the note away, pinned or not, until it's shown again."""
        self.set_shown(False)
        self.say.emit("Note closed. Say “show notes” to bring it back.")

    def _opacity_slid(self, value: int) -> None:
        self.note.look["opacity"] = value / 100
        self.update()
        self.save_timer.start()

    def geometry_kept(self) -> None:
        self.save_timer.start()

    def settings_changed(self) -> None:
        self._apply_look()
        self.update()

    # -- showing and hiding --
    def set_shown(self, on: bool) -> None:
        """Show the note, or hide it until it's shown again. Kept with the note."""
        self.note.shown = on
        if not on and self.editing:
            self.stop_editing()
        self.save()
        self._show_or_hide()
        self.changed.emit()

    # -- dictation (spec 7A.6, E5) --
    def write_at_cursor(self, words: str) -> None:
        """What was said, typed where the cursor is, with a space before it if needed."""
        c = self.text.textCursor()
        before = c.block().text()[: c.positionInBlock()]
        if before and not before[-1].isspace():
            words = " " + words
        c.insertText(words)
        self.text.setTextCursor(c)
        self.save_timer.start()
        self._active()

    def add_line(self, words: str) -> None:
        """A new line at the end. In a list it's the next item (a new check box in a
        checklist); after a heading it's ordinary text."""
        doc = self.text.document()
        c = QTextCursor(doc)
        c.movePosition(QTextCursor.MoveOperation.End)
        last = c.block()
        if last.text().strip():
            fmt = QTextBlockFormat(last.blockFormat())
            if fmt.headingLevel():
                fmt = QTextBlockFormat()
            if fmt.marker() == CHECKED:
                fmt.setMarker(UNCHECKED)
            c.insertBlock(fmt, QTextCharFormat())
            if last.textList() is not None and c.block().textList() is None:
                last.textList().add(c.block())
        if words.endswith(".") and c.block().textList() is not None:
            words = words[:-1]  # list items read better without the full stop
        c.insertText(words)
        self.save()
        self.peek()

    def peek(self, seconds: float = 5.0) -> None:
        """Show a hidden note for a moment, so the player sees the words landed."""
        if self.isVisible() or self.suppressed:
            return
        self.setGeometry(self.saved_geometry())
        self.show()
        QTimer.singleShot(int(seconds * 1000), self, self._peek_done)

    def _peek_done(self) -> None:
        if not self.editing:
            self._show_or_hide()

    def _show_or_hide(self) -> None:
        if self.editing or self.arranging:
            return
        if self.note.shown and not self.suppressed:
            self.show()
        else:
            self.hide()

    def show_pinned(self) -> None:
        """At start, after Hide All, and when the game is in front again: a note that
        isn't hidden comes back on its own."""
        self._show_or_hide()

    # -- formatting --
    def _merge(self, fmt: QTextCharFormat) -> None:
        c = self.text.textCursor()
        if not c.hasSelection():
            c.select(QTextCursor.SelectionType.WordUnderCursor)
        c.mergeCharFormat(fmt)
        self.text.mergeCurrentCharFormat(fmt)
        self._active()

    def toggle_bold(self) -> None:
        fmt = QTextCharFormat()
        bold = self.text.fontWeight() < QFont.Weight.Bold
        fmt.setFontWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
        self._merge(fmt)

    def toggle_italic(self) -> None:
        fmt = QTextCharFormat()
        fmt.setFontItalic(not self.text.fontItalic())
        self._merge(fmt)

    def set_heading(self, level: int) -> None:
        """1 and 2: headings; 0: body text."""
        c = self.text.textCursor()
        c.beginEditBlock()
        bf = c.blockFormat()
        bf.setHeadingLevel(level)
        c.setBlockFormat(bf)
        c.select(QTextCursor.SelectionType.BlockUnderCursor)
        cf = QTextCharFormat()
        base = float(self.note.look.get("size", 11))
        cf.setFontPointSize({1: base * 1.6, 2: base * 1.3}.get(level, base))
        cf.setFontWeight(QFont.Weight.Bold if level else QFont.Weight.Normal)
        c.mergeCharFormat(cf)
        c.endEditBlock()
        self._active()

    def make_list(self, kind: str) -> None:
        """bullets, numbers, or checks. The same kind again takes the list away."""
        c = self.text.textCursor()
        c.beginEditBlock()
        current = c.currentList()
        bf = c.blockFormat()
        is_checks = bf.marker() != NO_MARKER
        same = current is not None and (
            (kind == "checks" and is_checks)
            or (
                kind == "numbers"
                and not is_checks
                and current.format().style() == QTextListFormat.Style.ListDecimal
            )
            or (
                kind == "bullets"
                and not is_checks
                and current.format().style() == QTextListFormat.Style.ListDisc
            )
        )
        if same:
            current.remove(c.block())
            bf = c.blockFormat()
            bf.setMarker(NO_MARKER)
            bf.setIndent(0)
            c.setBlockFormat(bf)
        else:
            lst = QTextListFormat()
            lst.setStyle(
                QTextListFormat.Style.ListDecimal
                if kind == "numbers"
                else QTextListFormat.Style.ListDisc
            )
            if current is not None:
                current.setFormat(lst)
            else:
                c.createList(lst)
            bf = c.blockFormat()
            bf.setMarker(UNCHECKED if kind == "checks" else NO_MARKER)
            c.setBlockFormat(bf)
        c.endEditBlock()
        self._active()

    def _style_menu(self) -> None:
        from PySide6.QtWidgets import QMenu

        m = QMenu(self)
        size = int(self.text.fontPointSize() or self.note.look.get("size", 11))
        for name, pt in SIZES:
            a = m.addAction(name)
            a.setCheckable(True)
            a.setChecked(pt == size)
            a.triggered.connect(lambda _=False, p=pt: self.set_size(p))
        m.addSeparator()
        current = self.text.currentFont().family()
        for fam in note_fonts():
            a = m.addAction(fam)
            a.setCheckable(True)
            a.setChecked(fam == current)
            a.setFont(QFont(fam))
            a.triggered.connect(lambda _=False, f=fam: self.set_font(f))
        m.addSeparator()
        m.addAction("Note Look").triggered.connect(self.edit_look)
        m.addAction("Copy Note").triggered.connect(self.copy_all)
        m.exec(self.style_btn.mapToGlobal(self.style_btn.rect().bottomLeft()))
        m.deleteLater()  # made on every open: don't keep them all
        self._active()

    def ask_delete(self) -> None:
        self.ask(
            f"Delete {self.note.name}? It can't be brought back.",
            "Delete",
            self.delete_requested.emit,
        )

    def copy_all(self) -> None:
        """The whole note to the clipboard: formatted, with Markdown as the plain text."""
        from PySide6.QtCore import QMimeData
        from PySide6.QtWidgets import QApplication

        self.save()
        data = QMimeData()
        data.setHtml(self.note.html)
        data.setText(self.note.markdown.strip() + "\n")
        QApplication.clipboard().setMimeData(data)

    def edit_look(self, parent=None) -> None:
        """Background, opacity and font for the whole note."""
        from dudecmd.ui.overlays.note_look import NoteLookDialog

        dlg = NoteLookDialog(self, parent)
        if parent is None:  # opened from the note, over the game: keep it in front of both
            dlg.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        dlg.exec()
        dlg.deleteLater()
        self._active()

    def set_size(self, pt: int) -> None:
        """The selection's size, or the whole note's when nothing is selected."""
        if self.text.textCursor().hasSelection():
            fmt = QTextCharFormat()
            fmt.setFontPointSize(pt)
            self._merge(fmt)
        else:
            self.note.look["size"] = pt
            self._apply_look()
            self.save_timer.start()

    def set_font(self, family: str) -> None:
        if self.text.textCursor().hasSelection():
            fmt = QTextCharFormat()
            fmt.setFontFamilies([family])
            self._merge(fmt)
        else:
            self.note.look["font"] = family
            self._apply_look()
            self.save_timer.start()

    def emoji(self) -> None:
        """The system's own emoji picker, into this note."""
        from PySide6.QtWidgets import QToolTip

        from dudecmd import system

        self.start_editing(keys=True)
        self.text.setFocus()
        if not system.open_emoji_picker():
            QToolTip.showText(
                self.emoji_btn.mapToGlobal(self.emoji_btn.rect().bottomLeft()),
                "Your desktop has no emoji picker NOVA can open. Paste emoji instead.",
                self.emoji_btn,
            )
        self._active()

    # -- look and saving --
    def _apply_look(self) -> None:
        from dudecmd.ui.access import TEXT_SIZES, access, high_contrast

        look = self.note.look
        f = QFont(look.get("font") or "Lato")
        # Settings › Accessibility › Text size, on top of the note's own size.
        scale = TEXT_SIZES.get(access(self.service.config).get("text_size", "normal"), 1.0)
        f.setPointSizeF(float(look.get("size", 11)) * scale)
        self.text.document().setDefaultFont(f)
        self._hc = high_contrast(self.service.config)
        color = PALETTE["text"] if self._hc else (look.get("text") or PALETTE["text"])
        self.text.setStyleSheet(
            f"QTextEdit#noteText {{ background: transparent; border: none; color: {color}; }}"
        )
        # The toolbar follows the text color, so it reads on a light note too.
        self.ink = color
        hover = QColor(color)
        hover.setAlpha(40)
        line = QColor(color)
        line.setAlpha(60)
        self.bar.setStyleSheet(
            f"QFrame#noteBar {{ border-bottom: 1px solid {line.name(QColor.NameFormat.HexArgb)}; }}"
            f"QLabel#noteTitle, QPushButton#noteTool {{ color: {color}; }}"
            f"QPushButton#noteTool:hover {{ background: {hover.name(QColor.NameFormat.HexArgb)}; }}"
            f"QPushButton#noteTool:checked {{ background: {hover.name(QColor.NameFormat.HexArgb)};"
            f" border: 1px solid {PALETTE['accent_light']}; border-radius: 4px; }}"
            f"QComboBox#noteSwitch {{ color: {color}; background: transparent;"
            f" border: 1px solid {line.name(QColor.NameFormat.HexArgb)}; border-radius: 4px;"
            " padding: 1px 6px; }"
            # Its own small handle, drawn inside the 26 px row.
            f"QSlider#noteOpacity::groove:horizontal {{ height: 4px; border-radius: 2px;"
            f" background: {line.name(QColor.NameFormat.HexArgb)}; }}"
            f"QSlider#noteOpacity::sub-page:horizontal {{ border-radius: 2px;"
            f" background: {PALETTE['accent_light']}; }}"
            f"QSlider#noteOpacity::handle:horizontal {{ width: 14px; height: 14px;"
            f" margin: -5px 0; border-radius: 7px; background: {PALETTE['accent_light']}; }}"
        )
        if hasattr(self, "pin"):
            self._show_pin()
        if hasattr(self, "delete_btn"):
            self.delete_btn.setIcon(trash_icon(color))
        if hasattr(self, "opacity"):
            self.opacity.blockSignals(True)
            self.opacity.setValue(round(float(look.get("opacity", 0.85)) * 100))
            self.opacity.blockSignals(False)

    def _background(self) -> QColor:
        if getattr(self, "_hc", False):  # High Contrast wins over the note's own look
            c = QColor(PALETTE["background"])
            c.setAlphaF(1.0)
            return c
        c = QColor(self.note.look.get("background") or "#14121C")
        c.setAlphaF(max(0.0, min(1.0, float(self.note.look.get("opacity", 0.85)))))
        return c

    def rename(self, name: str) -> None:
        name = " ".join(name.split()) or "Note"
        self.note.name = self.overlay_name = name
        self.setAccessibleName(f"Note: {name}")
        self.save()

    def save(self) -> None:
        self.save_timer.stop()
        doc = self.text.document()
        self.note.html = doc.toHtml()
        self.note.markdown = doc.toMarkdown()
        if self.isVisible():
            self._keep_geometry()
        save_note(self.note, self.folder)
        self.changed.emit()

    # -- events --
