"""Timing boxes shared by the sequence editor and Record Steps, and "Set All Timings":
change the hold, the pause after, and Wait steps for every step at once."""

from __future__ import annotations

import re
from dataclasses import dataclass

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QValidator
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QGridLayout,
    QHBoxLayout,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from dudecmd.store.commands import MAX_HOLD_MS, MAX_RUNTIME_MS
from dudecmd.ui.widgets.common import label

MAX_PAUSE_MS = 10_000  # "then wait" after an action step
TAP_TEXT = "Quick tap"


HOLD_LIMIT_TEXT = f"Up to {MAX_HOLD_MS // 1000} s ({MAX_HOLD_MS:,} ms)."
_TYPED = re.compile(r"^\s*(\d+(?:[.,]\d*)?|[.,]\d+)\s*(ms|s)?\s*$", re.IGNORECASE)


class _HoldSpin(QDoubleSpinBox):
    """The number part of HoldTime. Also takes a typed unit: "2s" or "2500 ms"."""

    typed_unit = Signal(str)

    def validate(self, text, pos):
        bare = text.strip()
        if self.specialValueText() and bare == self.specialValueText():
            return QValidator.State.Acceptable, text, pos
        if re.fullmatch(r"\s*[\d.,]*\s*(m|ms|s)?\s*", bare, re.IGNORECASE):
            m = _TYPED.match(bare)
            if m is None:
                return QValidator.State.Intermediate, text, pos
            return super().validate(m.group(1).replace(",", "."), pos)[0], text, pos
        return QValidator.State.Invalid, text, pos

    def textFromValue(self, value):  # noqa: N802
        if self.decimals():  # 1.5, not 1.50
            return f"{value:.{self.decimals()}f}".rstrip("0").rstrip(".")
        return f"{value:.0f}"

    def valueFromText(self, text):  # noqa: N802
        m = _TYPED.match(text)
        if m is None:
            return self.minimum()
        number = float(m.group(1).replace(",", "."))
        unit = (m.group(2) or "").lower()
        if unit:
            self.typed_unit.emit(unit)
            scale = 1000 if unit == "s" else 1
            mine = 1000 if self.decimals() else 1
            number = number * scale / mine
        return number


class HoldTime(QWidget):
    """How long to hold a key, in ms or seconds: the user picks the unit next to the number.
    Works in ms whatever is shown: value() and valueChanged are always milliseconds."""

    valueChanged = Signal(int)  # noqa: N815

    def __init__(self, value: int | None = None, parent=None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.spin = _HoldSpin()
        self.unit = QPushButton("ms")
        self.unit.setObjectName("unitToggle")
        self.unit.setToolTip("Click to switch between milliseconds and seconds (1 s = 1,000 ms)")
        self.unit.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Ignored)
        self.unit.setCursor(Qt.CursorShape.PointingHandCursor)
        lay.addWidget(self.spin, 1)
        lay.addWidget(self.unit)
        self._min, self._max, self._ms = 0, MAX_HOLD_MS, 0
        self._chosen = False  # the user picked the unit; leave it alone from then on
        self.unit.clicked.connect(self._flip)
        self.setToolTip(HOLD_LIMIT_TEXT)
        self.spin.valueChanged.connect(self._spun)
        self.spin.typed_unit.connect(self._typed_unit)
        self._show()
        self.setValue(value or 0)

    # -- the QSpinBox calls the editors use, all in ms --
    def value(self) -> int:
        return self._ms

    def setValue(self, ms: int) -> None:  # noqa: N802
        ms = max(self._min, min(self._max, int(ms or 0)))
        # What you're typing stays as you typed it: no switching units under the cursor.
        typing = self.spin.hasFocus()
        if not self._chosen and not typing:  # whole tenths of a second show as seconds
            self.set_unit("s" if ms >= 1000 and ms % 100 == 0 else "ms")
        changed = ms != self._ms
        self._ms = ms
        if changed or not typing:
            self._put()
        if changed:
            self.valueChanged.emit(ms)

    def minimum(self) -> int:
        return self._min

    def maximum(self) -> int:
        return self._max

    def setMinimum(self, ms: int) -> None:  # noqa: N802
        self._min = ms
        self._show()
        if self._ms < ms:
            self.setValue(ms)

    def setMaximum(self, ms: int) -> None:  # noqa: N802
        self._max = ms
        self._show()

    def setRange(self, lo: int, hi: int) -> None:  # noqa: N802
        self._min, self._max = lo, hi
        self._show()
        self.setValue(self._ms)

    def specialValueText(self) -> str:  # noqa: N802
        return self.spin.specialValueText()

    def setSpecialValueText(self, text: str) -> None:  # noqa: N802
        self.spin.setSpecialValueText(text)

    def seconds(self) -> bool:
        return self.unit.text() == "s"

    def set_unit(self, unit: str) -> None:
        """Show the time in "ms" or "s". The time itself stays the same."""
        if unit != self.unit.text():
            self.unit.setText(unit)
            self._show()

    def _flip(self) -> None:
        self._chosen = True
        self.set_unit("ms" if self.seconds() else "s")

    # -- inside --
    def _show(self) -> None:
        """Set the number box up for the unit picked, keeping the time the same."""
        sec = self.seconds()
        self.spin.blockSignals(True)
        self.spin.setDecimals(2 if sec else 0)
        self.spin.setSingleStep(0.1 if sec else 50)
        self.spin.setRange(
            self._min / 1000 if sec else self._min, self._max / 1000 if sec else self._max
        )
        self.spin.blockSignals(False)
        self._put()

    def _put(self) -> None:
        self.spin.blockSignals(True)
        self.spin.setValue(self._ms / 1000 if self.seconds() else self._ms)
        self.spin.blockSignals(False)

    def _spun(self, number: float) -> None:
        ms = round(number * 1000) if self.seconds() else round(number)
        ms = max(self._min, min(self._max, ms))
        if ms != self._ms:
            self._ms = ms
            self.valueChanged.emit(ms)

    def _typed_unit(self, unit: str) -> None:
        # "2s" typed while showing ms (or the other way): switch the unit to match.
        self._chosen = True
        QTimer.singleShot(0, lambda: self.set_unit(unit))


def hold_box(value: int | None = None) -> HoldTime:
    """How long to hold a key: 0 shows as "Quick tap"."""
    box = HoldTime()
    box.setSpecialValueText(TAP_TEXT)
    box.setToolTip(f"{HOLD_LIMIT_TEXT} All the way down is a quick tap.")
    box.setValue(value or 0)
    return box


def pause_box(value: int = 0, maximum: int = MAX_PAUSE_MS) -> QSpinBox:
    box = QSpinBox()
    box.setRange(0, maximum)
    box.setSingleStep(50)
    box.setSuffix(" ms")
    box.setValue(value)
    return box


@dataclass
class Timings:
    """What to change. None: leave that as each step has it."""

    hold_ms: int | None = None  # 0 = a quick tap (or the shortest hold the game accepts)
    delay_after_ms: int | None = None
    wait_ms: int | None = None

    def apply(self, steps) -> int:
        """Change the steps in place (SequenceSteps, or anything with the same fields).
        Returns how many changed."""
        from dudecmd.store.commands import (
            ACTION_STEP,
            MIN_MOUSE_GAP_MS,
            MOUSE_STEPS,
            TEXT_STEPS,
            TYPE_STEP,
            WAIT_STEP,
        )

        n = 0
        for st in steps:
            before = (st.hold_ms, st.delay_after_ms, getattr(st, "wait_ms", 0))
            if getattr(st, "type", ACTION_STEP) == ACTION_STEP:
                if self.hold_ms is not None:
                    st.hold_ms = self.hold_ms or None
                if self.delay_after_ms is not None:
                    st.delay_after_ms = self.delay_after_ms
            elif getattr(st, "type", "") in (*MOUSE_STEPS, *TEXT_STEPS):
                if self.delay_after_ms is not None:
                    st.delay_after_ms = max(MIN_MOUSE_GAP_MS, self.delay_after_ms)
            elif getattr(st, "type", "") == TYPE_STEP:
                if self.delay_after_ms is not None:
                    st.delay_after_ms = self.delay_after_ms
            elif self.wait_ms is not None and getattr(st, "type", "") == WAIT_STEP:
                st.wait_ms = self.wait_ms
            n += before != (st.hold_ms, st.delay_after_ms, getattr(st, "wait_ms", 0))
        return n


class SetAllDialog(QDialog):
    """Tick what to change, set the value, Apply."""

    def __init__(self, parent=None, *, hold: int = 0, pause: int = 100, wait: int | None = None):
        super().__init__(parent)
        self.setWindowTitle("Set All Timings")
        lay = QVBoxLayout(self)
        lay.addWidget(
            label(
                "Tick what you want to change for every step. Anything you leave unticked "
                "stays as it is.",
                wrap=True,
            )
        )
        grid = QGridLayout()
        grid.setColumnStretch(2, 1)
        self.hold_on = QCheckBox("Hold each key for")
        self.hold = hold_box(hold)
        self.pause_on = QCheckBox("Then wait")
        self.pause = pause_box(pause)
        rows = [(self.hold_on, self.hold), (self.pause_on, self.pause)]
        self.wait_on = self.wait = None
        if wait is not None:  # the editor has Wait steps; Record Steps doesn't
            self.wait_on = QCheckBox("Wait steps last")
            self.wait = pause_box(wait, MAX_RUNTIME_MS)
            rows.append((self.wait_on, self.wait))
        for r, (check, box) in enumerate(rows):
            grid.addWidget(check, r, 0)
            grid.addWidget(box, r, 1)
            box.setEnabled(False)
            check.toggled.connect(box.setEnabled)
            check.toggled.connect(self._update)
            box.setMinimumWidth(150)
        lay.addLayout(grid)
        lay.addWidget(
            label(
                "Keys that need holding in Star Citizen are always held long enough for the "
                "game to notice.",
                "muted",
                wrap=True,
            )
        )
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.apply_btn = self.buttons.addButton("Apply", QDialogButtonBox.ButtonRole.AcceptRole)
        self.apply_btn.setObjectName("primary")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self.setMinimumWidth(420)
        self._update()

    def _update(self, *_args) -> None:
        self.apply_btn.setEnabled(self.timings() != Timings())

    def timings(self) -> Timings:
        return Timings(
            self.hold.value() if self.hold_on.isChecked() else None,
            self.pause.value() if self.pause_on.isChecked() else None,
            self.wait.value() if self.wait_on is not None and self.wait_on.isChecked() else None,
        )
