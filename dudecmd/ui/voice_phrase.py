"""Say a Command: add a voice command by saying it instead of typing it.

Hold the button and say the command. After three tries the one heard most is suggested;
keep going as long as you like, and the suggestion follows the most common. From the
fifth try a tip explains why some words come out oddly. The suggestion is editable
before it's added, and goes through the editor's usual checks.

The window keeps one size the whole time: the tries scroll in a box of their own and the
status line has room for two lines, so nothing jumps while you talk.
"""

from __future__ import annotations

from collections import Counter

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from dudecmd.matching.normalize import normalize
from dudecmd.ui.widgets.common import label
from dudecmd.ui.widgets.rows import set_icon

TRIES = 3  # before anything is suggested
TIP_AT = 5  # tries before the tip about odd spellings shows
TIP = (
    "Some words or phrases may transcribe poorly due to a small context window or an "
    "uncommon word choice (e.g., Pyro, Orbituary, etc.). If the transcribed result is "
    "consistent, consider adding it as a command to increase the likelihood of triggering."
)


def pick(heard: list[str]) -> tuple[str, bool]:
    """The most common thing heard, and whether every try agrees on it."""
    said = [h for h in heard if h]
    if not said:
        return "", False
    best, n = Counter(said).most_common(1)[0]
    return best, n == len(heard)


class SayCommandDialog(QDialog):
    def __init__(self, service, bridge, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        self.bridge = bridge
        self.heard: list[str] = []
        self._listening = False
        self.setWindowTitle("Say a Command")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        lay.addWidget(label("Say a Command", "title"))
        lay.addWidget(
            label(
                f"Hold the button and say the command. Do it at least {TRIES} times so "
                "it's spelled the way NOVA hears you.",
                "subtitle",
                wrap=True,
            )
        )
        self.talk = QPushButton("Hold to Speak")
        set_icon(self.talk, "mic")
        self.talk.setObjectName("primary")
        self.talk.setMinimumHeight(40)
        self.talk.pressed.connect(self._down)
        self.talk.released.connect(self._up)
        lay.addWidget(self.talk)
        self.status = label("", "muted", wrap=True)
        self.status.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.status.setFixedHeight(self.status.fontMetrics().lineSpacing() * 2 + 2)
        lay.addWidget(self.status)
        # Each try on a line of its own; long ones are cut short, never wrapped, and the
        # box scrolls once it's full.
        self.tries = QListWidget()
        self.tries.setObjectName("sayTries")
        self.tries.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.tries.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.tries.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tries.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tries.setAccessibleName("What was heard")
        row_h = self.tries.fontMetrics().height() + 8
        self.tries.setMinimumHeight(row_h * 3 + 6)
        lay.addWidget(self.tries, 1)
        self.tip = label(TIP, "rowHint", wrap=True)
        self.tip.setVisible(False)
        lay.addWidget(self.tip)
        lay.addWidget(label("Command", "section"))
        self.phrase = QLineEdit()
        self.phrase.setPlaceholderText("What you said shows here")
        self.phrase.setAccessibleName("Command")
        self.phrase.textChanged.connect(self._can_add)
        self.phrase.textEdited.connect(self._typed)
        self.phrase.returnPressed.connect(self._add)
        lay.addWidget(self.phrase)
        buttons = QHBoxLayout()
        self.again = QPushButton("Start Over")
        self.again.clicked.connect(self._reset)
        buttons.addWidget(self.again)
        buttons.addStretch(1)
        self.add = QPushButton("Add Command")
        self.add.setObjectName("primary")
        self.add.clicked.connect(self._add)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(self.add)
        buttons.addWidget(cancel)
        lay.addLayout(buttons)
        # One size from the start, with room for the tip: before it shows, the tries box
        # has that room.
        self.setFixedWidth(max(520, self.sizeHint().width()))
        self.tip.setVisible(True)
        self.setFixedHeight(lay.sizeHint().height() + row_h * 2)
        self.tip.setVisible(False)
        self._reset()

    def result_text(self) -> str:
        return " ".join(self.phrase.text().split())

    # -- talking --
    def _down(self) -> None:
        if not self.service.try_start():
            self.status.setText("The speech model is still loading. Try again in a moment.")
            return
        self._listening = True
        self.status.setText("Listening… let go when you're done.")

    def _up(self) -> None:
        if not self._listening:
            return
        self._listening = False
        self.status.setText("Recognizing…")
        if not self.service.try_stop(lambda t, _m: self.bridge.later(lambda: self._heard(t))):
            self.status.setText("That was too short. Keep holding while you speak.")

    def _heard(self, transcript) -> None:
        if not self.isVisible():
            return
        fillers = tuple(self.service.config["recognition"]["fillers"])
        self.heard.append(normalize(transcript.text or "", fillers))
        self._show()

    # -- showing --
    def _show(self) -> None:
        n = len(self.heard)
        if n > self.tries.count():
            h = self.heard[-1]
            item = QListWidgetItem(f"{n}.  {h}" if h else f"{n}.  (nothing heard)")
            if not h:
                item.setForeground(Qt.GlobalColor.gray)
            item.setToolTip(h)
            self.tries.addItem(item)
            self.tries.scrollToBottom()
        best, settled = pick(self.heard)
        if n >= TRIES and best and not self._edited:
            self._set_phrase(best)
        if n < TRIES:
            left = TRIES - n
            self.status.setText(f"Say it {left} more time{'s' if left > 1 else ''}.")
        elif settled:
            self.status.setText(
                "Got it. Change the spelling if you like, then add it, or say it again."
            )
        else:
            self.status.setText(
                "Heard a few ways. The one heard most is filled in below. Keep going, or "
                "fix it and add it."
            )
        self.tip.setVisible(n >= TIP_AT)
        self.talk.setText(f"Hold to Speak (try {n + 1})")
        self._can_add()

    def _set_phrase(self, text: str) -> None:
        self.phrase.setText(text)

    def _typed(self, _text: str) -> None:
        self._edited = True  # yours now: more tries leave it alone

    def _reset(self) -> None:
        self.heard = []
        self._edited = False
        self._set_phrase("")
        self.tries.clear()
        self.tip.setVisible(False)
        self.talk.setEnabled(True)
        self.talk.setText("Hold to Speak (try 1)")
        self.status.setText("")
        self._can_add()

    def _can_add(self) -> None:
        self.add.setEnabled(bool(self.result_text()))

    def _add(self) -> None:
        if self.result_text():
            self.accept()


def say_row(field: QLineEdit, on_say) -> QHBoxLayout:
    """The "Add a command…" box with a small mic button beside it."""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(6)
    row.addWidget(field)
    mic = QPushButton()
    set_icon(mic, "mic")
    mic.setToolTip("Say the command instead of typing it")
    mic.setAccessibleName("Say a Command")
    mic.clicked.connect(on_say)
    row.addWidget(mic)
    row.addStretch(1)
    field.say_button = mic  # type: ignore[attr-defined]
    return row


def ask_by_voice(service, bridge, parent) -> str:
    """Open Say a Command; the command to add, or "" if canceled."""
    if bridge is None:
        return ""
    d = SayCommandDialog(service, bridge, parent)
    return d.result_text() if d.exec() == QDialog.DialogCode.Accepted else ""
