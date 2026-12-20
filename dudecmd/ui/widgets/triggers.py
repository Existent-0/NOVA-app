"""Picking keys and buttons: the capture dialog, the push-to-talk list and a hotkey field.

Stored values stay as trigger text ("capslock", "lalt+v", "mouse4", "joy:..."); the widgets
show readable labels ("[vJoy Device #2] Button 12").
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from dudecmd.triggers.joystick import trigger_label
from dudecmd.ui.widgets.common import PALETTE, QtCall, empty_hint, label, row

RAW = Qt.ItemDataRole.UserRole


class TriggerDialog(QDialog):
    """ "Press the button or key you want to use" - captures one trigger."""

    def __init__(
        self,
        parent=None,
        title: str = "Add Push-to-Talk",
        what: str = "",
        keys_only: bool = False,
    ) -> None:
        """keys_only: for a key to press, like a Sequence's Key Press step. Joysticks
        aren't listened to (they can't be pressed), and Esc is a key like any other:
        Cancel cancels."""
        super().__init__(parent)
        self.setWindowTitle(title)
        self.result_text: str | None = None
        lay = QVBoxLayout(self)
        lay.addWidget(
            label(
                what or "Press the key or button you want to hold while talking.",
                "title",
                wrap=True,
            )
        )
        lay.addWidget(
            label(
                "Keyboard keys (with modifiers, like holding Left Alt and pressing V), mouse "
                "buttons 3–5, and joystick or HOTAS buttons all work. Press Esc to cancel."
                if not keys_only
                else "Any key works, with modifiers too, like holding Left Shift and pressing "
                "F2. So do mouse buttons 3–5.",
                "subtitle",
                wrap=True,
            )
        )
        self.status = label("Waiting…", "section")
        lay.addWidget(self.status)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        lay.addLayout(row(None, cancel, stretch_end=False))
        self.resize(480, 190)
        self._capture = None
        from dudecmd import system
        from dudecmd.triggers.capture import TriggerCapture

        self._qt = QtCall()
        self.keys_only = keys_only
        capture = TriggerCapture(
            lambda v: self._qt.call(lambda: self._done(v)),
            joystick=not keys_only,
            escape_cancels=not keys_only,
        )
        self._capture = capture
        try:
            capture.start()
        except (system.SystemProblem, OSError) as exc:
            self.status.setText(str(exc))
            self.status.setWordWrap(True)
        if not keys_only:
            status = label(self._joystick_status(), "muted", wrap=True)
            lay.insertWidget(lay.count() - 1, status)

    def _joystick_status(self) -> str:
        """Which joysticks are being listened to, so a silent stick is easy to diagnose."""
        hub = self._capture.hub if self._capture else None
        if hub is None:
            return ""
        if hub.error:
            return hub.error
        devices = hub.table.connected()
        if not devices:
            return (
                "No joysticks found. If you use Joystick Gremlin or vJoy, make sure "
                "it's running, then reopen this window."
            )
        names = [name + (f" #{occ}" if occ > 1 else "") for _guid, occ, name in devices]
        return "Joysticks: " + ", ".join(names)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self.keys_only and event.key() == Qt.Key.Key_Escape:
            event.accept()  # Esc is being captured as the key, not closing this
            return
        super().keyPressEvent(event)

    def _done(self, value: str | None) -> None:
        self._stop()
        if value is None:
            self.reject()
            return
        self.result_text = value
        self.accept()

    def _stop(self) -> None:
        if self._capture:
            self._capture.stop()
            self._capture = None

    def reject(self) -> None:
        self._stop()
        super().reject()


def conflict_text(text: str, index) -> str:
    from dudecmd.service import trigger_conflicts

    hits = trigger_conflicts(text, index)
    if not hits:
        return ""
    more = f" (and {len(hits) - 1} more)" if len(hits) > 1 else ""
    may = "may also do" if text.startswith("joy:") else "also does"
    return f"⚠ {trigger_label(text)} {may} “{hits[0]}” in Star Citizen{more}. Both will happen."


SIDE_BUTTON_WIDTH = 112


class TriggerList(QWidget):
    """Push-to-talk triggers: list, Add…, Remove, and the in-game conflict warning."""

    changed = Signal()

    def __init__(
        self,
        service,
        texts: list[str],
        height: int = 160,
        parent=None,
        add_text: str = "Add",
        compact: bool = False,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.compact = compact
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.list = QListWidget()
        self.list.setObjectName("keyList")
        self.list.setFixedHeight(height)
        word = "+" if compact else add_text.rstrip("…")
        self.empty = empty_hint(self.list, f"Click {word} to pick a key or button.")
        for t in texts:
            self._add_item(t)
        self.list.currentRowChanged.connect(lambda _r: self._warn())
        self.add_btn = QPushButton(add_text)
        self.add_btn.clicked.connect(self.add)
        rm = QPushButton("Remove")
        rm.clicked.connect(self.remove)
        h = QHBoxLayout()
        h.setSpacing(10)
        h.addWidget(self.list, 1)
        if compact:  # small icons side by side, so a short list stays short
            from dudecmd.ui.widgets.rows import set_icon

            side = QHBoxLayout()
            side.setSpacing(6)
            for b, icon, name in ((self.add_btn, "plus", add_text), (rm, "trash", "Remove")):
                b.setText("")
                set_icon(b, icon)
                b.setToolTip(name)
                b.setAccessibleName(name)
                side.addWidget(b, 0, Qt.AlignmentFlag.AlignTop)
            # The box is as tall as its keys, a button's height at least, so the icons
            # line up with the first key instead of floating in a taller box.
            for sig in (self.list.model().rowsInserted, self.list.model().rowsRemoved):
                sig.connect(lambda *_a: self._fit())
        else:
            side = QVBoxLayout()
            side.setSpacing(6)
            for b in (self.add_btn, rm):
                b.setFixedWidth(SIDE_BUTTON_WIDTH)
                side.addWidget(b)
            side.addStretch(1)
        h.addLayout(side)
        lay.addLayout(h)
        self.warn = label("", wrap=True)
        self.warn.setStyleSheet(f"color: {PALETTE['warning']};")
        lay.addWidget(self.warn)
        self.warn.setVisible(False)
        if self.list.count():
            self.list.setCurrentRow(0)
        self._warn()
        if compact:
            self._fit()

    MAX_ROWS = 4  # past this, the box scrolls

    def _fit(self) -> None:
        button = self.add_btn.sizeHint().height()
        frame = 2 * self.list.frameWidth()
        row = self.list.sizeHintForRow(0) if self.list.count() else button - frame
        rows = min(max(1, self.list.count()), self.MAX_ROWS)
        height = max(button, rows * row + frame)
        self.list.setFixedHeight(height)
        inside = height - frame
        self.empty.move(self.empty.x(), max(0, (inside - self.empty.sizeHint().height()) // 2))

    def _add_item(self, text: str) -> None:
        it = QListWidgetItem(trigger_label(text))
        it.setData(RAW, text)
        it.setToolTip(text)
        self.list.addItem(it)

    def texts(self) -> list[str]:
        return [self.list.item(i).data(RAW) for i in range(self.list.count())]

    def set_texts(self, texts: list[str]) -> None:
        """Replace every entry (keeping another list in step with this one)."""
        self.list.clear()
        for text in texts:
            self._add_item(text)
        if self.list.count():
            self.list.setCurrentRow(0)
        self._warn()
        self.changed.emit()

    def add_text(self, text: str) -> None:
        if text not in self.texts():
            self._add_item(text)
        self.list.setCurrentRow(self.texts().index(text))
        self._warn()
        self.changed.emit()

    def add(self) -> None:
        dlg = TriggerDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.result_text:
            self.add_text(dlg.result_text)

    def remove(self) -> None:
        for it in self.list.selectedItems():
            self.list.takeItem(self.list.row(it))
        self._warn()
        self.changed.emit()

    def _warn(self) -> None:
        notes = [conflict_text(t, self.service.index) for t in self.texts()]
        self.set_warning("\n".join(n for n in notes if n))

    def set_warning(self, text: str) -> None:
        self.warn.setText(text)
        self.warn.setVisible(bool(text))


class HotkeyField(QWidget):
    """One optional key or button (abort, mute): its label, Set… and Clear."""

    changed = Signal()

    def __init__(self, service, value: str | None, what: str, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        self.what = what
        self._value = value or None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        h = QHBoxLayout()
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(10)
        self.text = label("", "keyBox")
        self.set_btn = QPushButton("Set")
        self.set_btn.clicked.connect(self.pick)
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.clicked.connect(lambda: self.set_value(None))
        # One line: the key, then Set… and Clear beside it, all the same height.
        h.addWidget(self.text, 1)
        for b in (self.set_btn, self.clear_btn):
            b.setFixedWidth(SIDE_BUTTON_WIDTH // 2 + 20)
            h.addWidget(b)
        self.text.setFixedHeight(self.set_btn.sizeHint().height())
        lay.addLayout(h)
        from dudecmd.ui.widgets.common import note

        self.warn = note(None)
        self.warn.setStyleSheet(f"color: {PALETTE['warning']};")
        lay.addWidget(self.warn)
        self._show()

    def value(self) -> str | None:
        return self._value

    def set_value(self, v: str | None) -> None:
        self._value = v or None
        self._show()
        self.changed.emit()

    def pick(self) -> None:
        dlg = TriggerDialog(self, title="Set Hotkey", what=self.what)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.result_text:
            self.set_value(dlg.result_text)

    def _show(self) -> None:
        if self._value:
            self.text.setText(trigger_label(self._value))
            self.text.setStyleSheet("")
            self.warn.setText(conflict_text(self._value, self.service.index))
        else:
            self.text.setText("Not set")
            self.text.setStyleSheet(f"color: {PALETTE['muted']};")
            self.warn.setText("")
        self.warn.setVisible(bool(self.warn.text()))
        self.clear_btn.setEnabled(bool(self._value))
