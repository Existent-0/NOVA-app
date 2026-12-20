"""Add Text: the pop-up for a sequence's Click Text, Wait for Text, or Type Text step.

Asks for the text (and, for the two that look for it, how long to look) before the step
is added. The same settings stay editable in the sequence editor under the step list.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
)

from dudecmd.store.commands import (
    CLICK_TEXT_STEP,
    MAX_TEXT_LEN,
    MAX_TEXT_WAIT_MS,
    MAX_TYPE_LEN,
    TEXT_WAIT_MS,
    TYPE_STEP,
    WAIT_TEXT_STEP,
    SequenceStep,
)
from dudecmd.ui.widgets.common import PALETTE, label

TITLES = {
    CLICK_TEXT_STEP: "Click Text",
    WAIT_TEXT_STEP: "Wait for Text",
    TYPE_STEP: "Type Text",
}
ABOUT = {
    CLICK_TEXT_STEP: (
        "Finds this text in the game window and clicks the middle of it, wherever it is. "
        "Type it the way it shows on screen. The whole text has to match."
    ),
    WAIT_TEXT_STEP: (
        "Waits until this text shows in the game window, like a menu that takes a moment "
        "to open, then carries on."
    ),
    TYPE_STEP: (
        "Types this into whatever has the keyboard, like a box clicked just before. To "
        "send it, add a Key Press step for Enter after."
    ),
}
EXAMPLES = {
    CLICK_TEXT_STEP: "For example: Accept Contract",
    WAIT_TEXT_STEP: "For example: Contracts",
    TYPE_STEP: "For example: o7",
}


class TextStepDialog(QDialog):
    def __init__(self, kind: str, parent=None, *, ocr_on: bool = True) -> None:
        super().__init__(parent)
        self.kind = kind
        self.setWindowTitle(TITLES[kind])
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 14)
        lay.setSpacing(10)
        lay.addWidget(label(self.windowTitle(), "title"))
        lay.addWidget(label(ABOUT[kind], "subtitle", wrap=True))
        looks = kind != TYPE_STEP
        lay.addWidget(label("Text to Find" if looks else "Text to Type", "section"))
        self.text = QLineEdit()
        self.text.setMaxLength(MAX_TEXT_LEN if looks else MAX_TYPE_LEN)
        self.text.setPlaceholderText(EXAMPLES[kind])
        self.text.textChanged.connect(self._changed)
        lay.addWidget(self.text)
        self.wait = QSpinBox()
        self.wait.setRange(1, MAX_TEXT_WAIT_MS // 1000)
        self.wait.setValue(TEXT_WAIT_MS // 1000)
        self.wait.setSuffix(" s")
        self.wait.setAccessibleName("Look for")
        if looks:
            row = QHBoxLayout()
            row.addWidget(label("Look for"))
            row.addWidget(self.wait)
            row.addStretch(1)
            lay.addLayout(row)
            lay.addWidget(label("If it doesn't show up in time, the sequence stops here.", "muted"))
        self.problem = label("", wrap=True)
        self.problem.setTextFormat(Qt.TextFormat.PlainText)
        self.problem.setStyleSheet(f"color: {PALETTE['error']};")
        self.problem.setVisible(False)
        lay.addWidget(self.problem)
        if looks and not ocr_on:
            off = label(
                "Requires Optical Character Recognition to be enabled. You can add the step "
                "now and turn it on in Settings later.",
                wrap=True,
            )
            off.setStyleSheet(f"color: {PALETTE['error']};")
            lay.addWidget(off)
        buttons = QDialogButtonBox()
        self.ok = buttons.addButton("Add", QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok.setObjectName("primary")
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addStretch(1)
        lay.addWidget(buttons)
        self.text.setFocus(Qt.FocusReason.OtherFocusReason)
        self._changed()

    def _value(self) -> str:
        raw = self.text.text()
        return raw if self.kind == TYPE_STEP else " ".join(raw.split())

    def _changed(self) -> None:
        text = self._value()
        bad: list[str] = []
        if self.kind == TYPE_STEP and text:
            from dudecmd.sequences.type_text import untypable

            bad = untypable(text)
        self.problem.setText(f"Can't type {' '.join(bad)} with your keyboard." if bad else "")
        self.problem.setVisible(bool(bad))
        self.ok.setEnabled(bool(text.strip()) and not bad)

    def step(self) -> SequenceStep:
        if self.kind == TYPE_STEP:
            return SequenceStep(TYPE_STEP, text=self._value())
        return SequenceStep(self.kind, text=self._value(), wait_ms=self.wait.value() * 1000)
