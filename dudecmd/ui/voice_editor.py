"""Make or edit a voice of your own: name it, then add lines for each moment it speaks.

Each moment (Command Recognized, Didn't Catch That...) is a card with its lines. A line is
a sound file and the words it says, which show in captions and in the Command Editor's
Reply list. Add Sounds takes as many files as you like at once, and files can be dropped
on a card too. Saving writes an ordinary voice folder (see feedback/custom.py).
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from dudecmd.feedback.custom import (
    AUDIO_TYPES,
    NAME_MAX,
    RATE,
    SLOTS,
    Slot,
    VoiceError,
    decode,
    delete_voice,
    save_voice,
    words_from_file,
)
from dudecmd.feedback.packs import VoicePack
from dudecmd.ui.widgets.common import PALETTE, label
from dudecmd.ui.widgets.confirm import confirm
from dudecmd.ui.widgets.rows import SMALL_ICON_SIZE, set_icon

FILTER = f"Audio files ({' '.join(AUDIO_TYPES)})"
SUFFIXES = {t.lstrip("*") for t in AUDIO_TYPES}
FILE_W = 150  # the file name column of a line


def play_file(path: Path, parent: QWidget | None = None) -> None:
    try:
        samples = decode(path)
    except VoiceError as exc:
        QMessageBox.warning(parent, "Play", str(exc))
        return
    try:
        import sounddevice as sd

        sd.play(samples.astype("float32") / 32768.0, RATE)
    except Exception:  # no output device: nothing to hear, nothing to break
        pass


def _audio_paths(mime) -> list[Path]:
    if not mime.hasUrls():
        return []
    paths = [Path(u.toLocalFile()) for u in mime.urls() if u.isLocalFile()]
    return [p for p in paths if p.suffix.lower() in SUFFIXES and p.is_file()]


class LineRow(QFrame):
    """One line: play it, what it says, the file it comes from, remove it."""

    removed = Signal(object)

    def __init__(self, path: Path, words: str, parent=None) -> None:
        super().__init__(parent)
        self.path = path
        self.setObjectName("voiceLine")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        play = QToolButton(self)
        play.setObjectName("replyPlay")
        set_icon(play, "play", SMALL_ICON_SIZE)
        play.setFixedSize(26, 26)
        play.setToolTip("Play this line")
        play.setAccessibleName("Play this line")
        play.clicked.connect(lambda: play_file(self.path, self))
        lay.addWidget(play)
        self.words = QLineEdit(words, self)
        self.words.setPlaceholderText("What it says (optional)")
        self.words.setToolTip("Shows in captions and in the Command Editor's Reply list")
        self.words.setAccessibleName(f"What {path.name} says")
        lay.addWidget(self.words, 1)
        name = QLabel(self)
        name.setObjectName("muted")
        name.setFixedWidth(FILE_W)
        name.setText(
            QFontMetrics(name.font()).elidedText(path.name, Qt.TextElideMode.ElideMiddle, FILE_W)
        )
        name.setToolTip(str(path))
        lay.addWidget(name)
        rm = QToolButton(self)
        rm.setObjectName("lineRemove")
        set_icon(rm, "trash")
        rm.setFixedSize(26, 26)
        rm.setToolTip("Remove this line")
        rm.setAccessibleName(f"Remove {path.name}")
        rm.clicked.connect(lambda: self.removed.emit(self))
        lay.addWidget(rm)


class SlotBox(QFrame):
    """One moment the voice speaks: what it's for, and its lines."""

    changed = Signal()

    def __init__(self, slot: Slot, lines: list[tuple[Path, str]], parent=None) -> None:
        super().__init__(parent)
        self.slot = slot
        self.setObjectName("card")
        self.setAcceptDrops(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(8)
        self.heading = label(slot.title, "cardTitle")
        lay.addWidget(self.heading)
        lay.addWidget(label(slot.text, "muted", wrap=True))
        self.rows_box = QVBoxLayout()
        self.rows_box.setSpacing(6)
        lay.addLayout(self.rows_box)
        self.rows: list[LineRow] = []
        foot = QHBoxLayout()
        foot.setSpacing(10)
        add = QPushButton("Add Sounds", self)
        set_icon(add, "plus")
        add.setToolTip("Pick one sound or many at once")
        add.clicked.connect(self.pick)
        foot.addWidget(add)
        self.count = label("", "muted")
        foot.addWidget(self.count, 1)
        lay.addLayout(foot)
        for path, words in lines:
            self._row(path, words)
        self._count()

    def _row(self, path: Path, words: str) -> None:
        row = LineRow(path, words, self)
        row.removed.connect(self._remove)
        row.words.textChanged.connect(lambda _t: self.changed.emit())
        self.rows.append(row)
        self.rows_box.addWidget(row)

    def _count(self) -> None:
        n = len(self.rows)
        if not n:
            self.count.setText("No sounds yet. Add some, or drop files here.")
        elif n == 1:
            self.count.setText("1 line")
        else:
            self.count.setText(f"{n} lines, a different one each time")

    def add_files(self, paths: list[Path]) -> None:
        have = {r.path.resolve() for r in self.rows}
        for p in paths:
            p = Path(p)
            if p.resolve() not in have:
                have.add(p.resolve())
                self._row(p, words_from_file(p))
        self._count()
        self.changed.emit()

    def lines(self) -> list[tuple[Path, str]]:
        return [(r.path, " ".join(r.words.text().split())) for r in self.rows]

    def pick(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, f"Sounds for “{self.slot.title}”", str(Path.home()), FILTER
        )
        if paths:
            self.add_files([Path(p) for p in paths])

    def _remove(self, row: LineRow) -> None:
        self.rows.remove(row)
        row.hide()
        row.deleteLater()
        self._count()
        self.changed.emit()

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if _audio_paths(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = _audio_paths(event.mimeData())
        if paths:
            event.acceptProposedAction()
            self.add_files(paths)


class VoiceEditor(QDialog):
    """Name a voice and give it lines. `pack` edits one you made before."""

    def __init__(self, parent=None, pack: VoicePack | None = None) -> None:
        super().__init__(parent)
        self.pack = pack
        self.saved_name: str | None = None
        self.deleted = False
        title = "Edit Your Voice" if pack else "Make Your Own Voice"
        self.setWindowTitle(title)
        self.resize(700, 760)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 14)
        lay.setSpacing(10)
        lay.addWidget(label(title, "title"))
        lay.addWidget(
            label(
                "Record yourself, a friend, or anything you like, and NOVA answers "
                "you with it. Add sounds to any of the moments below, as many as you like. "
                "A moment you leave empty stays silent. Short clips of a second or two work "
                "best, and WAV, MP3, OGG, and FLAC all work.",
                "subtitle",
                wrap=True,
            )
        )
        self.name = QLineEdit(pack.name if pack else "")
        self.name.setMaxLength(NAME_MAX)
        self.name.setPlaceholderText("Name your voice, like “Wingman” or “Ship AI”")
        self.name.setAccessibleName("Voice name")
        self.name.textChanged.connect(self._ready)
        lay.addWidget(self.name)

        inner = QWidget()
        il = QVBoxLayout(inner)
        il.setContentsMargins(0, 0, 6, 0)
        il.setSpacing(10)
        self.slots: list[SlotBox] = []
        for s in SLOTS:
            files = (pack.clips.get(s.key) or []) if pack else []
            lines = [(f, pack.captions.get(f.name.lower(), "")) for f in files] if pack else []
            box = SlotBox(s, lines)
            box.changed.connect(self._ready)
            self.slots.append(box)
            il.addWidget(box)
        il.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setObjectName("voiceViewport")
        inner.setObjectName("voicePage")
        scroll.setStyleSheet("QScrollArea, #voiceViewport, #voicePage { background: transparent; }")
        scroll.setWidget(inner)
        lay.addWidget(scroll, 1)

        self.error = label("", wrap=True)
        self.error.setStyleSheet(f"color: {PALETTE['error']};")
        self.error.setVisible(False)
        lay.addWidget(self.error)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        if pack is not None:
            remove = QPushButton("Delete Voice")
            remove.setObjectName("danger")
            remove.clicked.connect(self._delete)
            buttons.addWidget(remove)
        buttons.addStretch(1)
        self.save = QPushButton("Save Voice")
        self.save.setObjectName("primary")
        self.save.setDefault(True)
        self.save.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(self.save)
        buttons.addWidget(cancel)
        lay.addLayout(buttons)
        self._ready()

    def _ready(self, *_args) -> None:
        """Save is on once there's a name and at least one sound."""
        self.save.setEnabled(bool(self.name.text().strip()) and any(b.rows for b in self.slots))

    def sounds(self) -> dict[str, list[Path]]:
        return {box.slot.key: [p for p, _w in box.lines()] for box in self.slots}

    def captions(self) -> dict[str, list[str]]:
        return {box.slot.key: [w for _p, w in box.lines()] for box in self.slots}

    def accept(self) -> None:
        try:
            self.setCursor(Qt.CursorShape.WaitCursor)
            save_voice(self.name.text(), self.sounds(), replace=self.pack, captions=self.captions())
        except (VoiceError, OSError) as exc:
            self.error.setText(str(exc))
            self.error.setVisible(True)
            return
        finally:
            self.unsetCursor()
        self.saved_name = " ".join(self.name.text().split())
        super().accept()

    def _delete(self) -> None:
        if not confirm(
            self,
            "Delete Voice",
            f"Delete the “{self.pack.name}” voice? Its sounds are removed for good, and "
            "commands set to use it go back to your main voice.",
            "Delete",
            danger=True,
        ):
            return
        try:
            delete_voice(self.pack)
        except (VoiceError, OSError) as exc:
            QMessageBox.warning(self, "Delete Voice", str(exc))
            return
        self.deleted = True
        super().accept()
