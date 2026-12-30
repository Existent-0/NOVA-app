"""Quick Search (Ctrl+K): type a few letters to jump to any action, phrase, sequence or
settings page."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout

from dudecmd.ui.widgets.common import label

SETTINGS_PAGES = {
    "General": "tray, start with Windows, start when I log in, updates, what's new, game "
    "folder, LIVE, PTU, refresh binds, keybinds, hotkeys, abort key, mute keys, files, "
    "folders, logs, system tray, automatic updates",
    "Voice": "push-to-talk, open mic, voice activated, voice activation, hands free, "
    "wake phrase, hotword, skip key, skip the wake phrase, always listening, discord, "
    "push to mute, toggle to talk, press to talk, press once, stop on silence, "
    "speech model, light, standard, accurate, match strictness, sensitivity, loose, "
    "strict, filler words, ignore words, speed test, voice abort, abort phrases",
    "Sound": "microphone, mic, input level, headset, audio output, speakers, play through, "
    "audio device, reply voice, volume, miss volume, samples, when to speak, recognized, "
    "aborted, not understood, no keybind, custom voices, your own voices, make a voice",
    "Commands": "only execute commands while game is in focus, focus, tap length, "
    "concurrent commands, overlapping commands, chain commands, joining word, "
    "risky commands, confirm, confirmation phrase, self destruct, default timings, hold "
    "time, wait, pause",
    "Overlays": "on-screen overlay, transcription, text size, color, background, display "
    "time, position, arrange, large and clear, command overlay, "
    "custom messages, message overlay",
    "Accessibility": "accessibility, "
    "patient listening, stutter, repeated words, voice control, repeat that, release, "
    "let go, scale, zoom, text size, high contrast, bigger buttons, "
    "focus outline, symbols, color blind, reduce motion, animation, visual only, deaf, "
    "captions, subtitles, simple mode, tooltips, screen reader, narrator, keyboard",
    "Head Tracking": "webcam, camera, head tracking, look around, trackir, opentrack, "
    "aitrack, recenter, still zone, sensitivity, roll, low-light boost, setup, face",
}
LIMIT = 60


@dataclass(frozen=True)
class Hit:
    kind: str  # action | sequence | settings
    target: str  # action id, sequence id or settings page
    title: str
    detail: str
    score: int


def search(service, text: str) -> list[Hit]:
    """Everything that matches all the typed words, best first."""
    words = text.lower().split()
    if not words:
        return []
    cs = service.commands
    by_action = {c.action_id: c for c in cs.commands}
    hits: list[Hit] = []

    def score(title: str, hay: str) -> int | None:
        if not all(w in hay for w in words):
            return None
        t = title.lower()
        s = 0
        if t.startswith(words[0]):
            s += 30
        if all(w in t for w in words):
            s += 20
        return s - len(t) // 10

    for seq in cs.sequences:
        hay = f"{seq.name} {' '.join(seq.phrases)} sequence".lower()
        s = score(seq.name, hay)
        if s is not None:
            said = ", ".join(f"“{p}”" for p in seq.phrases) or "no phrases yet"
            hits.append(Hit("sequence", seq.id, seq.name, f"Sequence · {said}", s + 15))
    for a in service.index.actions:
        cmd = by_action.get(a.id)
        phrases = cmd.phrases if cmd else []
        hay = f"{a.label} {a.category} {' '.join(phrases)}".lower()
        s = score(a.label, hay)
        if s is None:
            continue
        if phrases:
            s += 10
            detail = f"{a.category} · " + ", ".join(f"“{p}”" for p in phrases)
        else:
            detail = a.category
        hits.append(Hit("action", a.id, a.label, detail, s))
    for page, about in SETTINGS_PAGES.items():
        s = score(page, f"{page} {about} settings".lower())
        if s is not None:
            hits.append(Hit("settings", page, f"Settings › {page}", about.capitalize(), s + 5))
    hits.sort(key=lambda h: (-h.score, h.title.lower()))
    return hits[:LIMIT]


class QuickSearch(QDialog):
    def __init__(self, service, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        self.chosen: Hit | None = None
        self.setWindowTitle("Quick Search")
        self.resize(640, 460)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)
        self.box = QLineEdit()
        self.box.setPlaceholderText("Search actions, phrases, sequences, and settings…")
        self.box.setClearButtonEnabled(True)
        self.box.textChanged.connect(self._fill)
        self.box.returnPressed.connect(self._accept_current)
        lay.addWidget(self.box)
        self.list = QListWidget()
        self.list.setObjectName("searchList")
        self.list.itemActivated.connect(lambda _it: self._accept_current())
        lay.addWidget(self.list, 1)
        self.hint = label("Use ↑ and ↓ to move, Enter to open, Esc to close.", "muted")
        lay.addWidget(self.hint)
        self.box.installEventFilter(self)
        self._fill()

    def eventFilter(self, obj, event):  # noqa: N802 - Qt override
        from PySide6.QtCore import QEvent

        if obj is self.box and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                row = self.list.currentRow() + (1 if key == Qt.Key.Key_Down else -1)
                self.list.setCurrentRow(max(0, min(self.list.count() - 1, row)))
                return True
        return super().eventFilter(obj, event)

    def _fill(self) -> None:
        self.list.clear()
        hits = search(self.service, self.box.text())
        for h in hits:
            it = QListWidgetItem(f"{h.title}\n{h.detail}")
            it.setData(Qt.ItemDataRole.UserRole, h)
            self.list.addItem(it)
        if hits:
            self.list.setCurrentRow(0)
        if not self.box.text().strip():
            self.hint.setText("Start typing to search. Enter opens the highlighted result.")
        elif not hits:
            self.hint.setText("Nothing matches that.")
        else:
            self.hint.setText("Use ↑ and ↓ to move, Enter to open, Esc to close.")

    def _accept_current(self) -> None:
        it = self.list.currentItem()
        if it is None:
            return
        self.chosen = it.data(Qt.ItemDataRole.UserRole)
        self.accept()
