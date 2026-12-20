"""Undo and Redo for everything in the command set: commands, sequences, their groups, and the
mapping mode.

Every edit in the app ends in VoiceService.commands_changed(), so the history listens there
and keeps a copy of the set as it was before each change. Use counts (how often a phrase
was heard) aren't part of an edit: they're left out when comparing and kept as they are
when going back. Opening or making another command set starts a fresh history.
"""

from __future__ import annotations

import copy
import time

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QAbstractSpinBox, QApplication

UNDO_LIMIT = 100  # changes kept, per session
MERGE_MS = 800  # quick edits to one number box (typing, holding an arrow) undo as one


def _copy(items: list) -> list:
    out = copy.deepcopy(items)
    for it in out:
        it.uses = 0
    return out


class Snapshot:
    def __init__(self, cs) -> None:
        self.commands = _copy(cs.commands)
        self.sequences = _copy(cs.sequences)
        self.groups = list(cs.sequence_groups)
        self.layout = list(cs.top_level())
        self.mode = cs.mode

    def __eq__(self, other) -> bool:
        return (
            isinstance(other, Snapshot)
            and self.mode == other.mode
            and self.commands == other.commands
            and self.sequences == other.sequences
            and self.groups == other.groups
            and self.layout == other.layout
        )


class History(QObject):
    changed = Signal()  # what can be undone or redone changed
    restored = Signal(object, object)  # (before, after) snapshots, after an undo or redo

    def __init__(self, service, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        self._undo: list[Snapshot] = []
        self._redo: list[Snapshot] = []
        self._restoring = False
        self._start()
        service.change_hooks.append(self.record)

    def _start(self) -> None:
        self._owner = self.service.commands
        self._last = Snapshot(self._owner)
        self._last_at = 0.0

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def record(self) -> None:
        """After a change: keep the set as it was before it."""
        if self._restoring:
            return
        if self.service.commands is not self._owner:  # another command set
            self._undo.clear()
            self._redo.clear()
            self._start()
            self.changed.emit()
            return
        now_state = Snapshot(self._owner)
        if now_state == self._last:
            return
        now = time.monotonic()
        typing = isinstance(QApplication.focusWidget(), QAbstractSpinBox)
        if not (typing and self._undo and now - self._last_at < MERGE_MS / 1000):
            self._undo.append(self._last)
            del self._undo[:-UNDO_LIMIT]
        self._redo.clear()
        self._last, self._last_at = now_state, now
        self.changed.emit()

    def undo(self) -> None:
        self.record()  # notices if another command set was opened
        if self._undo:
            self._redo.append(self._last)
            self._restore(self._undo.pop())

    def redo(self) -> None:
        self.record()
        if self._redo:
            self._undo.append(self._last)
            self._restore(self._redo.pop())

    def _restore(self, snap: Snapshot) -> None:
        cs = self.service.commands
        uses = {c.id: c.uses for c in (*cs.commands, *cs.sequences)}
        before = self._last
        cs.commands = copy.deepcopy(snap.commands)
        cs.sequences = copy.deepcopy(snap.sequences)
        cs.sequence_groups = list(snap.groups)
        cs.set_layout(snap.layout)
        cs.mode = snap.mode
        for c in (*cs.commands, *cs.sequences):
            c.uses = uses.get(c.id, 0)
        self._last, self._last_at = snap, 0.0
        self._restoring = True
        try:
            self.service.commands_changed()
        finally:
            self._restoring = False
        self.changed.emit()
        self.restored.emit(before, snap)
