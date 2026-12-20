"""Record steps for a sequence: press the keys as you would in the game, then add them.

Each press becomes a step for the action bound to that key, held as long as you held it,
with the pause before your next press. Where one key does several things in Star Citizen,
pick which one you meant. Timings can be fine-tuned in the editor afterwards.

Left clicks and drags are kept at the spot you made them (Click At and Slide steps), and a
key held while other things happen becomes a Hold Down step and a Let Go step. Any key can
be a Key Press instead: pressed as it is, whatever it's bound to.

With Optical Character Recognition on, each left click in the game takes a picture of the
game window as the button goes down. After Stop, the text under each click is read, and a
click on a button's text becomes a Click Text step for it. Keys typed right after a click
become one Type Text step.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from dudecmd import system
from dudecmd.sequences import recorder
from dudecmd.sequences.mouse import describe
from dudecmd.service import VoiceService
from dudecmd.store.commands import (
    CLICK_STEP,
    HOLD_DOWN,
    LET_GO,
    MAX_TEXT_LEN,
    MIN_MOUSE_GAP_MS,
    TYPE_STEP,
    SequenceStep,
)
from dudecmd.system.events import HookEvent, SystemProblem
from dudecmd.ui.timings import SetAllDialog, pause_box
from dudecmd.ui.widgets.common import PALETTE, keep_scroll, label, row
from dudecmd.ui.widgets.rows import set_icon, style_tree

INTRO = (
    "Click Record, then press your keys like you would in the game. Switch to Star Citizen "
    "if you like (switching windows isn't recorded), then come back and click Stop. A quick "
    "press is a tap. Hold a key for 350 ms or longer and it's held."
)
SPOTS_TIP = (
    "Left clicks become Click At steps and drags become Slide steps, at the spot on screen "
    "where you made them. Off: a left click records as the game action on your left mouse "
    "button, like firing."
)
CLICK_TEXT_TIP = (
    "Click on a button's text and it becomes a Click Text step, which finds the button by "
    "its text even if it moves. Off: clicks stay Click At steps, named after the text "
    "under them."
)
OCR_NEEDED = "Needs Optical Character Recognition, which you can turn on in Settings."
TYPING_TIP = (
    "Click a text box and type, and what you typed becomes one step. Enter or any other "
    "key that isn't a character ends it."
)
LINUX_MOUSE_NOTE = (
    "⚠ On Linux, clicks and drags only keep their spot on an X11 desktop, and this hasn't "
    "had much testing there. It may not work."
)
AFTER = "Tick any you didn't mean to record and delete them."
CHECK = 4  # the tick-box column (shown first)
HOLD_CHOICES = (500, 1000, 1500, 2000, 3000, 5000)  # ms, besides Tap and what you held
GENERIC_TEXT = "Key Press"
GENERIC_PICK = -1  # combo data: press the key as it is
LEAVE_OUT = -2  # combo data: a key with no keybind, not made generic
OVERLAP_NOTE = (
    "Keys you held down together will be pressed one after the other, since steps run in order."
)


class _Bridge(QObject):
    """Hands events from the input thread to the window."""

    event = Signal(object)
    read = Signal(object)  # {click time: text under it}, once the clicks are read


def _seconds(ms: int) -> str:
    return f"{ms} ms" if ms < 1000 else f"{ms / 1000:.1f} s"


class RecordDialog(QDialog):
    def __init__(self, service: VoiceService, room: int, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        self.room = room  # how many more action steps the sequence can take
        self.events: list[HookEvent] = []
        self.where: list[str | None] = []  # for each event: in the game, here, elsewhere
        self.recorded: list[recorder.Recorded] = []
        self.hooks = None
        self._started = 0.0
        self._pool: ThreadPoolExecutor | None = None  # grabs the game window on clicks
        self._shots: dict[float, tuple[Future, int, int]] = {}  # click time: picture, x, y
        self._texts: dict[float, str] = {}  # click time: the text clicked on
        self._reading = False
        self._found_last: list[recorder.Press] = []
        self.setWindowTitle("Record Steps")
        self.resize(760, 520)
        lay = QVBoxLayout(self)
        lay.addWidget(label(INTRO, wrap=True))
        self.spots = QCheckBox("Record left clicks and drags at their spot on screen")
        self.spots.setToolTip(SPOTS_TIP)
        self.spots.setChecked(bool(service.config["behavior"].get("record_mouse_spots", True)))
        self.spots.toggled.connect(self._spots_toggled)
        lay.addWidget(self.spots)
        behavior = service.config["behavior"]
        self.click_text = QCheckBox("Record clicks on text as Click Text steps")
        ocr = service.ocr_on()
        self.click_text.setChecked(ocr and bool(behavior.get("record_click_text", False)))
        self.click_text.setEnabled(ocr)
        self.click_text.setToolTip(CLICK_TEXT_TIP if ocr else OCR_NEEDED)
        self.click_text.toggled.connect(lambda on: self._option("record_click_text", on))
        lay.addWidget(self.click_text)
        if not ocr:
            off = label("Requires optical character recognition, which is off in Settings.")
            off.setStyleSheet(f"color: {PALETTE['error']}; margin-left: 26px;")
            lay.addWidget(off)
        self.typing = QCheckBox("Record typing after a click as one Type Text step")
        self.typing.setChecked(bool(behavior.get("record_typing", True)))
        self.typing.setToolTip(TYPING_TIP)
        self.typing.toggled.connect(lambda on: self._option("record_typing", on))
        lay.addWidget(self.typing)
        if not system.IS_WINDOWS:
            lay.addWidget(label(LINUX_MOUSE_NOTE, "warnText", wrap=True))
        self.toggle = QPushButton("Record")
        set_icon(self.toggle, "record")
        self.toggle.setObjectName("primary")
        self.toggle.setMinimumWidth(
            self.toggle.fontMetrics().horizontalAdvance("Record Again") + 48
        )
        self.toggle.clicked.connect(self._toggle)
        self.status = label("", "muted", wrap=True)
        top = row(self.toggle, self.status, stretch_end=False)
        top.setStretch(1, 1)  # the status takes the room, not the button
        lay.addLayout(top)
        self.list = QTreeWidget()
        # The tick box has a column of its own (the keycaps are painted over column 0).
        self.list.setHeaderLabels(["Key", "Hold", "Then", "Does", ""])
        self.list.setRootIsDecorated(False)
        style_tree(self.list, keys=0, edge=False)  # the tick box marks rows; no bar
        self.list.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        from PySide6.QtGui import QKeySequence, QShortcut

        rm = QShortcut(QKeySequence("Delete"), self.list)
        rm.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        rm.activated.connect(self.remove_selected)
        h = self.list.header()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        probe = QComboBox()  # as wide as its longest choice really draws, at any text size
        probe.addItems(["Hold Down", "Hold 1.5 s"])
        probe.ensurePolished()
        hold_w = max(130, probe.sizeHint().width() + 16)
        probe.deleteLater()
        for col, width in ((1, hold_w), (2, 120)):
            h.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            h.resizeSection(col, width)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        h.setStretchLastSection(False)
        h.setSectionResizeMode(CHECK, QHeaderView.ResizeMode.Fixed)
        h.resizeSection(CHECK, 34)
        h.moveSection(3, 1)  # Key, Does, Hold, Then: what it is before how long
        h.moveSection(CHECK, 0)  # the tick box first
        self.list.itemChanged.connect(lambda *_: self._checked_changed())
        lay.addWidget(self.list, 1)
        self.note = label("", wrap=True)
        self.note.setVisible(False)
        lay.addWidget(self.note)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.set_all = QPushButton("Set All Timings")
        set_icon(self.set_all, "timings")
        self.set_all.setToolTip("Change the hold and wait times of every step at once.")
        self.set_all.setEnabled(False)
        self.set_all.clicked.connect(self._set_all)
        self.delete_btn = QPushButton("Delete Steps")
        self.delete_btn.setObjectName("danger")
        set_icon(self.delete_btn, "trash-red")
        self.delete_btn.setToolTip("Tick the steps you didn't mean to record, then delete them.")
        self.delete_btn.setEnabled(False)
        self.delete_btn.clicked.connect(self.remove_checked)
        self.add_btn = self.buttons.addButton("Add Steps", QDialogButtonBox.ButtonRole.AcceptRole)
        self.add_btn.setObjectName("primary")
        self.add_btn.setEnabled(False)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addLayout(row(self.delete_btn, self.set_all, self.buttons, stretch_end=False))
        self._bridge = _Bridge()
        self._bridge.event.connect(self._on_event)
        self._bridge.read.connect(self._clicks_read)
        self._clock = QTimer(self)
        self._clock.setInterval(250)
        self._clock.timeout.connect(self._tick)

    def _spots_toggled(self, on: bool) -> None:
        from dudecmd.store.config import save_config

        self.service.config["behavior"]["record_mouse_spots"] = on
        save_config(self.service.config)
        if self.hooks is None and self.events:  # already recorded: show it the new way
            self.show_presses(self._found(max(e.t for e in self.events))[0])

    def _option(self, key: str, on: bool) -> None:
        from dudecmd.store.config import save_config

        self.service.config["behavior"][key] = on
        save_config(self.service.config)
        if self.hooks is None and self.events and not self._reading:
            self.show_presses(self._found_last)

    def _found(self, end: float) -> tuple[list[recorder.Press], int]:
        """The presses to keep, and how many were left out (made outside the game)."""
        events, dropped = recorder.in_game_only(self.events, self.where)
        found = recorder.drop_switching(recorder.presses(events, end))
        if not any(w is not None for w in self.where):  # nothing noted (tests, old runs)
            found = recorder.drop_stop_click(found)
        return found, dropped

    def _build(self, found):
        rows = recorder.build(
            found, self.service.index.actions, self._rank, mouse_spots=self.spots.isChecked()
        )
        if self.typing.isChecked():
            rows = recorder.merge_typing(rows, _typed_chars())
        for r in rows:
            if r.kind == CLICK_STEP:
                r.text = self._texts.get(r.press.down_t, "")
                r.as_text = bool(r.text) and self.click_text.isChecked()
        return rows

    @staticmethod
    def _key_text(r: recorder.Recorded) -> str:
        if r.is_mouse:
            return "Left Click" if r.kind == CLICK_STEP else "Left Drag"
        if r.kind == TYPE_STEP:
            return "Typing"
        return r.press.name

    @staticmethod
    def _action_text(r: recorder.Recorded) -> str:
        if r.is_mouse:
            return describe(r.mouse_step())
        if r.kind == TYPE_STEP:
            return describe(SequenceStep(TYPE_STEP, text=r.text))
        if r.is_generic:
            return f"Let go of {r.press.name}" if r.kind == LET_GO else GENERIC_TEXT
        if r.kind == LET_GO and r.partner is not None and r.partner.choices:
            return f"Let go of {r.partner.choices[0][0].label}"
        return r.choices[0][0].label if r.usable else "Unbound in Star Citizen"

    @staticmethod
    def _let_go_name(r: recorder.Recorded, combo: QComboBox) -> str:
        return r.press.name if r.generic else combo.currentText()

    def _pick_box(self, r: recorder.Recorded, pick: int) -> QComboBox:
        """What a key does: one of the actions bound to it, or the key as it is (Generic
        Key). A key with no keybind starts as Leave Out."""
        combo = QComboBox()
        if not r.choices:
            combo.addItem("Leave Out", LEAVE_OUT)
        for n, (action, _bind) in enumerate(r.choices):
            combo.addItem(action.label, n)
            combo.setItemData(combo.count() - 1, action.category, Qt.ItemDataRole.ToolTipRole)
        combo.addItem(GENERIC_TEXT, GENERIC_PICK)
        combo.setItemData(
            combo.count() - 1,
            f"Presses {r.press.name} as it is, whatever it's bound to",
            Qt.ItemDataRole.ToolTipRole,
        )
        at = combo.findData(GENERIC_PICK) if r.generic else combo.findData(pick)
        combo.setCurrentIndex(max(0, at))
        combo.setAccessibleName(f"What {r.press.name} does")
        combo.currentIndexChanged.connect(lambda _i, r=r, c=combo: self._picked(r, c))
        return combo

    def _click_pick(self, r: recorder.Recorded) -> QComboBox:
        """A click on text: Click Text for it, or Click At the spot."""
        box = QComboBox()
        box.setAccessibleName("What the click does")
        box.addItem(describe(SequenceStep("click_text", text=r.text)), True)
        x, y = r.press.pos_down
        box.addItem(describe(SequenceStep(CLICK_STEP, x=x, y=y, caption=r.text)), False)
        box.setCurrentIndex(0 if r.as_text else 1)
        box.currentIndexChanged.connect(
            lambda _i, b=box, r=r: setattr(r, "as_text", bool(b.currentData()))
        )
        return box

    def _hold_pick(self, r: recorder.Recorded, row: int) -> QComboBox:
        """Tap or Hold, in a box like the rest of the row. A key held while you did other
        things can be Hold Down (it stays down for them) or just a Tap."""
        box = QComboBox()
        box.setAccessibleName(f"How {r.press.name} is pressed")
        if r.kind == HOLD_DOWN:
            box.addItem("Hold Down", "down")
            box.addItem("Tap", "tap")
            box.setToolTip("Hold Down keeps the key down for the steps until Let Go.")
            box.currentIndexChanged.connect(
                lambda _i, b=box, row=row: b.currentData() == "tap" and self._to_tap(row)
            )
            return box
        lengths = sorted({*HOLD_CHOICES, *([r.hold_ms] if r.hold_ms else [])})
        box.addItem("Tap", 0)
        for ms in lengths:
            box.addItem(f"Hold {_seconds(ms)}", ms)
        box.setCurrentIndex(max(0, box.findData(r.hold_ms or 0)))
        box.setToolTip("Tap is a quick press. Fine-tune any hold in the editor afterwards.")
        box.currentIndexChanged.connect(
            lambda _i, b=box, r=r: setattr(r, "hold_ms", b.currentData() or None)
        )
        return box

    def _to_tap(self, row: int) -> None:
        """A Hold Down picked as Tap: one quick press, and its Let Go row goes."""
        down = self.recorded[row]
        up = down.partner
        picks = self.picks()
        gone = self.recorded.index(up) if up in self.recorded else -1
        kept = [picks.get(k, 0) for k in range(len(self.recorded)) if k != gone]
        self.recorded = recorder.as_tap(self.recorded, row)
        QTimer.singleShot(0, lambda: self._refill_with(dict(enumerate(kept))))

    def _refill_with(self, picks: dict[int, int]) -> None:
        with keep_scroll(self.list):
            self._fill_review(picks)

    def _picked(self, r: recorder.Recorded, combo: QComboBox) -> None:
        was_usable = r.usable
        r.generic = combo.currentData() == GENERIC_PICK
        if r.kind == HOLD_DOWN and r.usable:
            self._let_go_text(r, self._let_go_name(r, combo))
        if r.usable != was_usable:
            # Its timing boxes come and go with it; rebuilt once the list has settled.
            QTimer.singleShot(0, self._refill)

    def _refill(self) -> None:
        with keep_scroll(self.list):
            self._fill_review(self.picks())

    def _let_go_text(self, down: recorder.Recorded, action: str) -> None:
        if down.partner in self.recorded:
            it = self.list.topLevelItem(self.recorded.index(down.partner))
            if it is not None:
                box = self.list.itemWidget(it, 3)
                if isinstance(box, QComboBox):
                    box.setItemText(0, f"Let go of {action}")
                else:
                    it.setText(3, f"Let go of {action}")

    # -- recording --
    def _toggle(self) -> None:
        if self.hooks is None:
            self.start()
        else:
            self.stop()

    def start(self) -> None:
        from dudecmd import system

        self.events.clear()
        self.where.clear()
        self.list.clear()
        self.note.setVisible(False)
        self.add_btn.setEnabled(False)
        self.add_btn.setText("Add Steps")
        self.set_all.setEnabled(False)
        self.delete_btn.setEnabled(False)
        self.delete_btn.setText("Delete Steps")
        self.recorded = []
        self._shots.clear()
        self._texts.clear()
        if self.click_text.isEnabled() and self._pool is None:
            self._pool = ThreadPoolExecutor(1, thread_name_prefix="record-grab")
        try:
            self.hooks = system.input_hooks(self._bridge.event.emit)
            self.hooks.start()
        except (SystemProblem, OSError) as exc:
            self.hooks = None
            self.status.setText(str(exc))
            self.status.setStyleSheet(f"color: {PALETTE['error']};")
            return
        self._started = time.perf_counter()
        self.toggle.setText("Stop")
        self.toggle.setObjectName("danger")
        self.toggle.style().polish(self.toggle)
        self.status.setStyleSheet("")
        self._tick()
        self._clock.start()

    def stop(self) -> None:
        if self.hooks is None:
            return
        end = time.perf_counter()
        try:
            self.hooks.stop()
        finally:
            self.hooks = None
            self._clock.stop()
        self.toggle.setText("Record Again")
        self.toggle.setObjectName("")
        self.toggle.style().polish(self.toggle)
        found, dropped = self._found(end)
        self.show_presses(found)
        if dropped:
            n = f"{dropped} press{'es' if dropped != 1 else ''}"
            self.status.setText(f"Left out {n} made outside Star Citizen.")
        self._read_clicks(found)

    def _read_clicks(self, found: list[recorder.Press]) -> None:
        """Read the text under each left click kept, away from the window: a look at the
        whole game window takes about half a second."""
        times = {p.down_t for p in found if p.token == "mouse1"}
        shots = {t: s for t, s in self._shots.items() if t in times}
        if not shots or not self.click_text.isEnabled():  # read for captions too
            return
        engine = self.service.ocr_engine
        self._reading = True
        self.toggle.setEnabled(False)
        self.add_btn.setEnabled(False)
        n = len(shots)
        self.status.setText(f"Reading the text under {n} click{'s' if n != 1 else ''}…")

        def work() -> None:
            from dudecmd.ocr.find import text_at

            texts: dict[float, str] = {}
            try:
                ocr = engine()
                for t, (future, x, y) in shots.items():
                    grabbed = future.result() if ocr is not None else None
                    if grabbed is None:
                        continue
                    image, (ox, oy), _size = grabbed
                    text = text_at(ocr.read(image), x - ox, y - oy, MAX_TEXT_LEN)
                    if text:
                        texts[t] = text
            except Exception:  # noqa: BLE001 - reading is a bonus; the clicks still record
                import logging

                logging.getLogger(__name__).exception("reading recorded clicks failed")
            self._bridge.read.emit(texts)

        threading.Thread(target=work, name="record-read", daemon=True).start()

    def _clicks_read(self, texts: dict[float, str]) -> None:
        self._reading = False
        self.toggle.setEnabled(True)
        if self.hooks is not None:  # recording again already
            return
        self._texts = texts
        status = self.status.text()
        self.show_presses(self._found_last)
        if not status.startswith("Reading"):
            self.status.setText(status)

    def _on_event(self, e: HookEvent) -> None:
        if self.hooks is not None:
            self.events.append(e)
            where = self._where() if e.down else None
            self.where.append(where)
            if (
                self._pool is not None
                and self.click_text.isEnabled()
                and e.kind == "mouse"
                and e.button == 1
                and e.down
                and where == recorder.IN_GAME
                and e.x is not None
                and not (e.ours or e.injected)
            ):
                hide = tuple(self.service.overlay_windows)
                shot = self._pool.submit(system.grab_game_window, hide)
                self._shots[e.t] = (shot, e.x, e.y)
            self._tick()

    @staticmethod
    def _where() -> str:
        """Where a press is going: NOVA, the game or somewhere else."""
        from PySide6.QtWidgets import QApplication

        if QApplication.activeWindow() is not None:
            return recorder.IN_APP
        try:
            return recorder.IN_GAME if system.game_focused() else recorder.ELSEWHERE
        except Exception:
            return recorder.ELSEWHERE

    def _tick(self) -> None:
        """While recording: the presses so far, keys still down shown as held."""
        now = time.perf_counter()
        found = self._found(now)[0]
        n = len(found)
        secs = int(now - self._started)
        self.status.setText(
            f"Recording · {secs // 60}:{secs % 60:02d} · {n} press{'es' if n != 1 else ''}"
        )
        recorded = self._build(found)
        self.list.setUpdatesEnabled(False)
        self.list.clear()
        muted = _color(PALETTE["muted"])
        for i, r in enumerate(recorded):
            down = r.press.up_t >= now
            last = i == len(recorded) - 1
            # The same words as the boxes after recording.
            if r.kind == HOLD_DOWN:
                hold = "Hold Down"
            elif r.kind == LET_GO:
                hold = "Let Go"
            elif r.is_mouse or r.kind == TYPE_STEP:
                hold = ""
            else:
                hold = (
                    "Holding…" if down else (f"Hold {_seconds(r.hold_ms)}" if r.hold_ms else "Tap")
                )
            it = QTreeWidgetItem(
                [
                    self._key_text(r),
                    hold,
                    "" if last else _seconds(r.delay_after_ms),
                    self._action_text(r),
                ]
            )
            if not r.usable:
                for col in range(4):
                    it.setForeground(col, muted)
            self.list.addTopLevelItem(it)
        self.list.setUpdatesEnabled(True)
        if recorded:
            self.list.scrollToItem(self.list.topLevelItem(len(recorded) - 1))

    # -- review --
    def _rank(self, action, bind) -> tuple:
        """Where one key does several things: your commands first, then your own binds."""
        has_command = self.service.commands.for_action(action.id) is not None
        return (not has_command, bind.source != "user", action.label)

    def show_presses(self, found: list[recorder.Press]) -> None:
        self._found_last = found
        self.recorded = self._build(found)
        self._fill_review({})

    def _fill_review(self, picks: dict[int, int]) -> None:
        """The recorded presses with their timings and actions, all editable."""
        self.list.clear()
        muted = PALETTE["muted"]
        last = len(self.recorded) - 1
        self.list.blockSignals(True)
        for i, r in enumerate(self.recorded):
            it = QTreeWidgetItem([self._key_text(r), "", "", ""])
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(CHECK, Qt.CheckState.Unchecked)
            it.setToolTip(CHECK, "Tick to delete")
            self.list.addTopLevelItem(it)
            pause = None
            if r.usable and i < last:  # nothing comes after the last one
                pause = pause_box(r.delay_after_ms)
                if r.is_mouse:
                    pause.setMinimum(MIN_MOUSE_GAP_MS)
                pause.valueChanged.connect(lambda v, r=r: setattr(r, "delay_after_ms", v))
                self.list.setItemWidget(it, 2, pause)
            if r.is_mouse or r.kind in (LET_GO, TYPE_STEP):
                let_go = None
                if r.kind == LET_GO:  # the same kind of box as every other row, fixed
                    let_go = QComboBox()
                    let_go.addItem("Let Go")
                    let_go.setEnabled(False)
                    let_go.setToolTip("Lets go of the key held down above.")
                    self.list.setItemWidget(it, 1, let_go)
                does = None
                if r.kind == LET_GO and r.usable:  # follows the key's pick above
                    does = QComboBox()
                    does.addItem(self._action_text(r))
                    does.setEnabled(False)
                    self.list.setItemWidget(it, 3, does)
                elif r.kind == CLICK_STEP and r.text:  # on text: by its text, or the spot
                    does = self._click_pick(r)
                    self.list.setItemWidget(it, 3, does)
                else:
                    it.setText(3, self._action_text(r) if r.usable else "Left out with its key")
                boxes = [w for w in (pause, let_go, does) if w is not None]
                if boxes:
                    tall = max(w.sizeHint().height() for w in boxes) + 8
                    it.setSizeHint(1, QSize(0, tall))
                if not r.usable:
                    for col in range(4):
                        it.setForeground(col, _color(muted))
            else:
                hold = None
                if r.usable:
                    hold = self._hold_pick(r, i)
                    self.list.setItemWidget(it, 1, hold)
                else:
                    it.setText(1, _seconds(r.press.held_ms) if r.hold_ms else "tap")
                    it.setText(2, "" if i == last else _seconds(r.delay_after_ms))
                combo = self._pick_box(r, picks.get(i, 0))
                self.list.setItemWidget(it, 3, combo)
                if not r.usable:  # left out: grayed, so the steps that stay stand out
                    for col in range(3):
                        it.setForeground(col, _color(muted))
                # Tall enough for its boxes, so bigger text never clips them.
                boxes = [w for w in (hold, pause, combo) if w is not None]
                tall = max(w.sizeHint().height() for w in boxes) + 8
                it.setSizeHint(1, QSize(0, tall))
        for r in self.recorded:
            if r.kind == HOLD_DOWN and r.partner is not None and r.usable:
                combo = self.list.itemWidget(self.list.topLevelItem(self.recorded.index(r)), 3)
                if isinstance(combo, QComboBox):
                    self._let_go_text(r, self._let_go_name(r, combo))
        self.list.blockSignals(False)
        usable = sum(r.usable for r in self.recorded)
        notes = []
        if not self.recorded:
            self.status.setText("Nothing was recorded. Click Record and try again.")
        else:
            self.status.setText(f"{usable} of {len(self.recorded)} can become steps. {AFTER}")
        if any(r.overlapped for r in self.recorded):
            notes.append(OVERLAP_NOTE)
        if usable > self.room:
            notes.append(f"Only the first {self.room} fit in this sequence.")
        self.note.setText(" ".join(notes))
        self.note.setStyleSheet(f"color: {PALETTE['warning']};")
        self.note.setVisible(bool(notes))
        adding = min(usable, self.room)
        self.add_btn.setEnabled(adding > 0)
        self.add_btn.setText(
            f"Add {adding} Step{'' if adding == 1 else 's'}" if adding else "Add Steps"
        )
        self.set_all.setEnabled(usable > 0)
        self._checked_changed()

    def _set_all(self) -> None:
        usable = [r for r in self.recorded if r.usable]
        if not usable:
            return
        dlg = SetAllDialog(self, hold=usable[0].hold_ms or 0, pause=usable[0].delay_after_ms)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            dlg.timings().apply(usable)
            with keep_scroll(self.list):
                self._fill_review(self.picks())

    def checked_rows(self) -> set[int]:
        return {
            i
            for i in range(self.list.topLevelItemCount())
            if self.list.topLevelItem(i).checkState(CHECK) == Qt.CheckState.Checked
        }

    def _checked_changed(self) -> None:
        """The delete button says how many it will take out."""
        n = len(self.checked_rows())
        self.delete_btn.setEnabled(n > 0 and self.hooks is None)
        self.delete_btn.setText(f"Delete {n} Step{'' if n == 1 else 's'}" if n else "Delete Steps")

    def remove_checked(self) -> None:
        self._remove_rows(self.checked_rows())

    def _menu(self, pos) -> None:
        from PySide6.QtWidgets import QMenu

        it = self.list.itemAt(pos)
        if it is None or self.hooks is not None:  # nothing to remove while recording
            return
        if not it.isSelected():
            self.list.setCurrentItem(it)
        n = len(self.list.selectedItems())
        menu = QMenu(self)
        menu.addAction("Delete" if n == 1 else f"Delete {n} Steps", self.remove_selected)
        menu.exec(self.list.viewport().mapToGlobal(pos))

    def remove_selected(self) -> None:
        """Take out the selected presses. Their time is kept as a wait, so the rest of the
        timing doesn't shift."""
        if self.hooks is not None:
            return
        self._remove_rows(
            self.checked_rows()
            or {self.list.indexOfTopLevelItem(it) for it in self.list.selectedItems()}
        )

    def _remove_rows(self, rows: set[int]) -> None:
        if self.hooks is not None or not rows:
            return
        picks = self.picks()
        kept = [picks.get(i, 0) for i in range(len(self.recorded)) if i not in rows]
        self.recorded = recorder.remove(self.recorded, rows)
        with keep_scroll(self.list):
            self._fill_review(dict(enumerate(kept)))
            # The row that took the removed one's place is picked, so Remove can go again.
            if self.list.topLevelItemCount():
                at = min(min(rows), self.list.topLevelItemCount() - 1)
                self.list.setCurrentItem(self.list.topLevelItem(at))

    def picks(self) -> dict[int, int]:
        """Row -> which of its actions is picked (generic and left-out rows have none)."""
        out = {}
        for i in range(self.list.topLevelItemCount()):
            combo = self.list.itemWidget(self.list.topLevelItem(i), 3)
            if isinstance(combo, QComboBox) and isinstance(combo.currentData(), int):
                if combo.currentData() >= 0:
                    out[i] = combo.currentData()
        return out

    def steps(self):
        return recorder.to_steps(self.recorded, self.picks())

    def done(self, result: int) -> None:
        self.stop()  # never leave the listener running
        if self._pool is not None:
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = None
        super().done(result)


def _typed_chars() -> dict[tuple[str, bool], str]:
    global _CHARS
    if _CHARS is None:
        _CHARS = recorder.typed_chars(system.char_key)
    return _CHARS


_CHARS: dict[tuple[str, bool], str] | None = None


def _color(hex_: str):
    from PySide6.QtGui import QBrush, QColor

    return QBrush(QColor(hex_))
