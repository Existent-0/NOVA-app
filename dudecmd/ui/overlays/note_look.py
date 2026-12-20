"""A note's look (spec 7A.2, 7A.7): background, opacity, font.

Changes show on the note straight away; Cancel puts the old look back. Presets all pass
4.5:1 with their text. A custom background picks the light or dark text that reads
better, and if even that fails, says so and offers the nearest background that passes.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHBoxLayout,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from dudecmd.store.notes import (
    MIN_CONTRAST,
    PRESETS,
    contrast,
    nearest_passing,
    text_for,
)
from dudecmd.ui.widgets.common import PALETTE, label


class Swatch(QPushButton):
    """A background preset. The chosen one shows a tick, so it doesn't rely on color."""

    def __init__(self, name: str, background: str, text: str) -> None:
        super().__init__(name)
        self.background, self.fg = background, text
        self.setCheckable(True)
        self.setObjectName("noteSwatch")
        self.setAccessibleName(f"{name} background")
        self.setMinimumSize(92, 34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggled.connect(self._mark)
        self._mark(False)

    def _mark(self, on: bool) -> None:
        name = self.text().removeprefix("✓ ")
        self.setText(f"✓ {name}" if on else name)
        edge = PALETTE["accent_light"] if on else PALETTE["border"]
        self.setStyleSheet(
            f"QPushButton#noteSwatch {{ background: {self.background}; color: {self.fg}; "
            f"border: 2px solid {edge}; border-radius: 6px; padding: 0 8px; }}"
            f"QPushButton#noteSwatch:hover {{ border-color: {PALETTE['accent_light']}; }}"
        )


class NoteLookDialog(QDialog):
    def __init__(self, box, parent=None) -> None:
        from dudecmd.ui.overlays.note import note_fonts

        super().__init__(parent)
        self.box = box
        self.before = dict(box.note.look)
        self.setWindowTitle(f"Look of {box.note.name}")
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 14)
        lay.setSpacing(10)
        lay.addWidget(label("Note Look", "title"))
        lay.addWidget(label("Changes show on the note as you make them.", "subtitle", wrap=True))

        lay.addWidget(label("Background", "section"))
        grid = QGridLayout()
        grid.setSpacing(8)
        self.swatches: list[Swatch] = []
        for i, (name, bg, fg) in enumerate(PRESETS):
            s = Swatch(name, bg, fg)
            s.clicked.connect(lambda _=False, b=bg, f=fg: self.set_background(b, f))
            self.swatches.append(s)
            grid.addWidget(s, i // 3, i % 3)
        lay.addLayout(grid)
        row = QHBoxLayout()
        self.custom = QPushButton("Custom Color")
        self.custom.clicked.connect(self._pick)
        row.addWidget(self.custom)
        row.addStretch(1)
        lay.addLayout(row)
        self.warn = label("", "warnText", wrap=True)
        self.fix = QPushButton()
        self.fix.clicked.connect(self._use_nearest)
        warn_row = QWidget()
        wl = QHBoxLayout(warn_row)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.addWidget(self.warn, 1)
        wl.addWidget(self.fix)
        self.warn_row = warn_row
        lay.addWidget(warn_row)

        lay.addWidget(label("Background opacity", "section"))
        orow = QHBoxLayout()
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(30, 100)
        self.opacity.setAccessibleName("Background opacity")
        self.opacity.setValue(round(float(box.note.look.get("opacity", 0.85)) * 100))
        self.opacity_text = label("", "muted")
        self.opacity_text.setMinimumWidth(44)
        self.opacity.valueChanged.connect(self._opacity)
        orow.addWidget(self.opacity, 1)
        orow.addWidget(self.opacity_text)
        lay.addLayout(orow)
        lay.addWidget(label("Text stays fully opaque.", "muted"))

        lay.addWidget(label("Font", "section"))
        self.font = QComboBox()
        self.font.setAccessibleName("Font")
        self.font.addItems(note_fonts())
        cur = box.note.look.get("font") or "Lato"
        if self.font.findText(cur) < 0:
            self.font.addItem(cur)
        self.font.setCurrentText(cur)
        self.font.currentTextChanged.connect(self._font)
        lay.addWidget(self.font)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Done")
        buttons.button(QDialogButtonBox.StandardButton.Ok).setObjectName("primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._opacity(self.opacity.value())
        self._refresh()

    # -- changes --
    def _look(self) -> dict:
        return self.box.note.look

    def _changed(self) -> None:
        self.box._apply_look()
        self.box.update()
        self.box.save_timer.start()
        self._refresh()

    def set_background(self, background: str, text: str | None = None) -> None:
        background = QColor(background).name().upper()
        self._look()["background"] = background
        self._look()["text"] = text or text_for(background)
        self._changed()

    def _pick(self) -> None:
        c = QColorDialog.getColor(
            QColor(self._look().get("background") or "#14121C"), self, "Note Background"
        )
        if c.isValid():
            self.set_background(c.name())

    def _use_nearest(self) -> None:
        look = self._look()
        self.set_background(nearest_passing(look["background"], look["text"]), look["text"])

    def _opacity(self, v: int) -> None:
        self.opacity_text.setText(f"{v}%")
        if round(float(self._look().get("opacity", 0.85)) * 100) != v:
            self._look()["opacity"] = v / 100
            self._changed()

    def _font(self, family: str) -> None:
        if family:
            self._look()["font"] = family
            self._changed()

    def _refresh(self) -> None:
        look = self._look()
        bg, fg = look.get("background", ""), look.get("text", "")
        for s in self.swatches:
            s.blockSignals(True)
            s.setChecked(s.background.upper() == bg.upper())
            s.blockSignals(False)
            s._mark(s.isChecked())
        ok = contrast(fg, bg) >= MIN_CONTRAST
        self.warn_row.setVisible(not ok)
        if not ok:
            near = nearest_passing(bg, fg)
            self.warn.setText(
                f"Text is hard to read on this background ({contrast(fg, bg):.1f}:1; "
                f"{MIN_CONTRAST:g}:1 reads well)."
            )
            self.fix.setText(f"Use {near}")

    def reject(self) -> None:
        self.box.note.look = dict(self.before)
        self.box._apply_look()
        self.box.update()
        self.box.save_timer.start()
        super().reject()
