"""What NOVA says back when one command or sequence is recognized.

First the voice: your main voice, another voice just for this one, no reply, or a sound
file of your own. Then, for a voice, the line: Random (any of its lines, a different
one each time) or one line in particular. The play button plays whatever is picked.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from dudecmd.feedback.player import PACK, SILENT, pack_reply, split_pack_reply
from dudecmd.ui.widgets.rows import SMALL_ICON_SIZE, set_icon

DEFAULT, NONE, CUSTOM = "default", "none", "custom"
ANY = ""  # the line list's first entry: any line, picked at random
OWN_SOUND = "A sound of your own…"
SOUND_FILTER = "Sounds (*.wav *.mp3 *.ogg *.flac)"


def voice_names() -> list[str]:
    """Every voice that can answer: bundled ones, then the ones you made."""
    return list(_packs())


def _packs() -> dict:
    from dudecmd.feedback.packs import discover_packs

    try:
        return {p.name: p for p in discover_packs()}
    except OSError:
        return {}


def main_voice_name(service) -> str | None:
    """The voice picked in Settings › Sound (the one actually playing)."""
    fb = getattr(service, "feedback", None)
    pack = getattr(getattr(fb, "settings", None), "pack", None)
    if pack is not None:
        return pack.name
    cfg = getattr(service, "config", None) or {}
    return cfg.get("feedback", {}).get("pack")


def line_label(pack, path: Path, n: int) -> str:
    """How a line shows in the list: its words, or "Sound 3" for tones."""
    words = pack.captions.get(path.name.lower())
    return f"“{words}”" if words else f"Sound {n}"


class ReplyPicker(QWidget):
    """The voice, then the line, and a play button to hear the choice."""

    changed = Signal(object)  # str | None, as stored in Command.reply / Sequence.reply

    def __init__(
        self,
        parent=None,
        voices: Callable[[], list[str]] = voice_names,
        main_voice: Callable[[], str | None] = lambda: None,
        player: Callable[[], object] | None = None,
    ) -> None:
        super().__init__(parent)
        self._voices = voices
        self._main = main_voice
        self._player = player
        self._own_player = None
        self._packs: dict = {}
        self._value: str | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.combo = QComboBox()
        self.combo.setToolTip(
            "Who answers when this is recognized: your main voice from Settings › Sound, "
            "a different voice just for this one, nothing, or a sound file."
        )
        self.combo.activated.connect(self._picked)
        # Long names ("Current Main Voice (Vanguard)") don't widen the editor: the box
        # shares the room it's given, and the list opens as wide as it needs.
        self.combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.combo.setMinimumContentsLength(14)
        top.addWidget(self.combo, 1)
        self.hear = QToolButton()
        self.hear.setObjectName("replyPlay")
        set_icon(self.hear, "play", SMALL_ICON_SIZE)
        self.hear.setFixedSize(26, 26)
        self.hear.setToolTip("Hear this reply")
        self.hear.setAccessibleName("Hear this reply")
        self.hear.clicked.connect(self._play)
        top.addWidget(self.hear)
        lay.addLayout(top)
        self.lines = QComboBox()
        self.lines.setToolTip(
            "Random plays a different line each time. Pick a line to always hear that one."
        )
        self.lines.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.lines.setMinimumContentsLength(16)  # long lines don't stretch the editor
        self.lines.activated.connect(self._line_picked)
        lay.addWidget(self.lines)
        self._fill()

    # -- the lists --
    def _fill(self) -> None:
        """Rebuild the voice list (a voice may have been added since), keeping the choice."""
        self._packs = _packs()
        self.combo.blockSignals(True)
        self.combo.clear()
        main = self._main()
        self.combo.addItem(f"Current Main Voice ({main})" if main else "Your main voice", DEFAULT)
        self.combo.addItem("No reply", NONE)
        names = self._voices()
        if names:
            self.combo.insertSeparator(self.combo.count())
            for n in names:
                self.combo.addItem(f"{n} voice", pack_reply(n))
        self.combo.insertSeparator(self.combo.count())
        self.combo.addItem(OWN_SOUND, CUSTOM)
        self.combo.blockSignals(False)
        self._show(self._value)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._fill()
        super().showEvent(event)

    def _voice_pack(self):
        """The voice whose lines the line list shows, or None (no reply, a sound file)."""
        v = self._value
        if v is None:
            return self._packs.get(self._main() or "")
        if v.startswith(PACK):
            return self._packs.get(split_pack_reply(v)[0])
        return None

    def _fill_lines(self) -> None:
        pack = self._voice_pack()
        self.lines.blockSignals(True)
        self.lines.clear()
        files = pack.clips.get("confirmed", []) if pack is not None else []
        self.lines.setVisible(bool(files))
        if files:
            self.lines.addItem("Random", ANY)
            for n, path in enumerate(files, 1):
                self.lines.addItem(line_label(pack, path, n), path.name)
            line = split_pack_reply(self._value)[1] if self._value else None
            i = self.lines.findData(line) if line else 0
            if i < 0:  # that line is gone from the voice: any line plays instead
                self.lines.addItem("A line that's no longer there (Random plays instead)", line)
                i = self.lines.count() - 1
            self.lines.setCurrentIndex(i)
        self.lines.blockSignals(False)

    # -- the value --
    def value(self) -> str | None:
        return self._value

    def set_value(self, value: str | None) -> None:
        self._value = value or None
        self._show(self._value)

    def _show(self, value: str | None) -> None:
        self.combo.blockSignals(True)
        own = self.combo.findData(CUSTOM)
        self.combo.setItemText(own, OWN_SOUND)
        if value is None:
            self.combo.setCurrentIndex(self.combo.findData(DEFAULT))
        elif value == SILENT:
            self.combo.setCurrentIndex(self.combo.findData(NONE))
        elif value.startswith(PACK):
            name = split_pack_reply(value)[0]
            i = self.combo.findData(pack_reply(name))
            if i < 0:  # that voice was deleted: say so rather than pretend
                self.combo.addItem(f"{name} voice (missing)", pack_reply(name))
                i = self.combo.count() - 1
            self.combo.setCurrentIndex(i)
        else:
            self.combo.setItemText(own, f"Your sound: {Path(value).name}")
            self.combo.setCurrentIndex(own)
        self.combo.blockSignals(False)
        self._fill_lines()
        self.hear.setEnabled(value != SILENT)

    def _set(self, new: str | None) -> None:
        if new != self._value:
            self.set_value(new)
            self.changed.emit(new)

    def _picked(self, _i: int) -> None:
        kind = self.combo.currentData()
        if kind == DEFAULT:
            self._set(None)
        elif kind == NONE:
            self._set(SILENT)
        elif isinstance(kind, str) and kind.startswith(PACK):
            self._set(kind)  # a new voice starts on any line
        else:
            path, _ = QFileDialog.getOpenFileName(
                self, "Pick a Sound", str(Path.home()), SOUND_FILTER
            )
            if not path:
                self._show(self._value)  # canceled: show the old choice again
                return
            self._set(str(Path(path)))

    def _line_picked(self, _i: int) -> None:
        pack = self._voice_pack()
        if pack is None:
            return
        line = self.lines.currentData() or None
        if line is None and self._value is None:
            return  # the main voice, any line: nothing to change
        if line is None and self._value and self._value.startswith(PACK):
            self._set(pack_reply(split_pack_reply(self._value)[0]))
        else:
            # One line in particular belongs to that voice, even if it's your main voice
            # now: it stays the same line if you change your main voice later.
            self._set(pack_reply(pack.name, line))

    # -- hearing it --
    def _play(self) -> None:
        v = self._value
        if v == SILENT:
            return
        path = None
        pack = self._voice_pack()
        if pack is not None:
            line = split_pack_reply(v)[1] if v else None
            path = pack.line("confirmed", line)
        elif v and not v.startswith(PACK):
            path = Path(v)
        if path is None or not path.is_file():
            return
        player = self._player() if self._player else None
        if player is None:
            from dudecmd.feedback.player import FeedbackPlayer, FeedbackSettings

            if self._own_player is None:
                self._own_player = FeedbackPlayer(FeedbackSettings(None))
            player = self._own_player
        player.play_file(path)
