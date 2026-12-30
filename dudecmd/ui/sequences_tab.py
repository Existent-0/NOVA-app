"""Sequences tab: one phrase presses several actions in order ("attack mode").

Left: the list of sequences. Right: name, phrases, the steps (drag to reorder), the
selected step's settings, and Test with a 5-second countdown.

Hold times: every action step is pressed with the game's own timing. For hold actions the
default is the shortest time the game accepts plus a safety margin; the editor won't go
below it and says why.
"""

from __future__ import annotations

import copy
import html

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStyle,
    QStyledItemDelegate,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from dudecmd import system
from dudecmd.input.activation import CONTINUOUS, HOLD, TAP, TimingSettings
from dudecmd.matching.conflicts import check_phrases, short_word_warning
from dudecmd.pipeline import bind_key, key_label
from dudecmd.sequences.runner import PlannedStep, plan_sequence
from dudecmd.service import VoiceService
from dudecmd.store.commands import (
    ACTION_STEP,
    CLICK_STEP,
    CLICK_TEXT_STEP,
    GENERIC,
    HOLD_DOWN,
    LET_GO,
    MAIN_OVERLAY,
    MAX_ACTIONS,
    MAX_CAPTION_LEN,
    MAX_GROUP_NAME,
    MAX_MESSAGE_LEN,
    MAX_RUNTIME_MS,
    MAX_STEPS,
    MAX_TEXT_LEN,
    MAX_TEXT_WAIT_MS,
    MAX_TYPE_LEN,
    MESSAGE_ICONS,
    MESSAGE_STEP,
    MIN_MOUSE_GAP_MS,
    MOUSE_STEPS,
    OWN_OVERLAY,
    RUNTIME_LIMIT,
    SLIDE_STEP,
    TEXT_STEPS,
    TYPE_STEP,
    WAIT_STEP,
    WAIT_TEXT_STEP,
    Sequence,
    SequenceStep,
    clean_caption,
    duration_text,
)
from dudecmd.ui.commands_tab import ActionPicker
from dudecmd.ui.message_dialog import MESSAGE_COLORS, MessageDialog, swatch
from dudecmd.ui.record_dialog import LINUX_MOUSE_NOTE
from dudecmd.ui.timings import HOLD_LIMIT_TEXT, HoldTime
from dudecmd.ui.voice_phrase import ask_by_voice, say_row
from dudecmd.ui.widgets import metrics
from dudecmd.ui.widgets.common import (
    EDITOR_NUMBER_W,
    PALETTE,
    FitScroll,
    FlowLayout,
    editor_card,
    empty_hint,
    field_label,
    info_mark,
    keep_scroll,
    label,
    row,
)
from dudecmd.ui.widgets.confirm import confirm
from dudecmd.ui.widgets.groups import COUNT_ROLE, paint_group
from dudecmd.ui.widgets.reply import ReplyPicker, main_voice_name
from dudecmd.ui.widgets.resize import BoxGrip
from dudecmd.ui.widgets.rows import set_icon, theme_icon
from dudecmd.ui.widgets.settings_rows import Switch

ROLE = Qt.ItemDataRole.UserRole
ADD_SEQUENCE_TIP = "Combines sequences into a new one."
KEY_PRESS_TIP = "Press a key as it is, like Enter or Left Shift + F2, whatever it does in the game."
SHARE_FILTER = "NOVA sequences (*.json)"
INTRO = (
    "A sequence presses several actions in order when you say one command. For example, "
    "“attack mode” could set weapons, engines, and shields to maximum in one go. It runs "
    "once each time you say it."
)
MINIMUM_NOTE = (
    "Star Citizen requires “hold” functions to be pressed for at least 350 ms to qualify, "
    "while “tap” functions are immediate. For this reason, hold commands have an enforced "
    "minimum hold time."
)


def minimum_text(game_ms: int, minimum_ms: int) -> str:
    """Why a hold step can't be shorter, in plain words."""
    return (
        f"At least {minimum_ms} ms. Star Citizen only registers this hold after {game_ms} ms, "
        f"so {minimum_ms - game_ms} ms is added to be safe. You can make it longer, but "
        "not shorter."
    )


def _seconds(ms: int) -> str:
    return f"{ms} ms" if ms < 1000 else f"{ms / 1000:g} s"


def held_label(step: SequenceStep, label_: str) -> str:
    """ "Hold Down: Press W" / "Let Go: Press W", or the label as it is."""
    if step.held == HOLD_DOWN:
        return f"Hold Down: {label_}"
    return f"Let Go: {label_}" if step.held == LET_GO else label_


def step_text(ps: PlannedStep | None, step: SequenceStep, number: int, label_: str) -> str:
    if step.type == WAIT_STEP:
        text = f"{number}.  Wait {step.wait_ms} ms"
    elif step.type in MOUSE_STEPS:
        from dudecmd.sequences.mouse import describe

        text = f"{number}.  {describe(step)}"
        if step.delay_after_ms:
            text += f"   · then {step.delay_after_ms} ms"
    elif step.type in TEXT_STEPS:
        from dudecmd.sequences.mouse import describe

        text = f"{number}.  {describe(step)}   · up to {_seconds(step.wait_ms)}"
        if step.delay_after_ms:
            text += f", then {step.delay_after_ms} ms"
    elif step.type == TYPE_STEP:
        from dudecmd.sequences.mouse import describe

        text = f"{number}.  {describe(step)}"
        if step.delay_after_ms:
            text += f"   · then {step.delay_after_ms} ms"
    elif step.type == MESSAGE_STEP:
        shown = f"{step.icon} {step.message}".strip() if step.icon else step.message
        text = f"{number}.  Message: “{shown or '(empty)'}”"
        if step.overlay == OWN_OVERLAY:
            text += "   · Custom Messages"
    elif step.held:  # down until a Let Go step, or up: no time to hold it for
        text = f"{number}.  {held_label(step, label_)}"
        if ps is not None and ps.plan is None:
            text += f"   · ⚠ skipped: {ps.problem}"
        elif step.delay_after_ms:
            text += f"   · then {step.delay_after_ms} ms"
    else:
        text = f"{number}.  {label_}"
        if ps is not None and ps.plan is not None:
            p = ps.plan
            if p.family == HOLD:
                text += f"   · hold {p.press_ms} ms (min {p.game_hold_ms + 100} ms)"
            elif p.family == CONTINUOUS or (p.family == TAP and step.hold_ms):
                text += f"   · held {_seconds(p.press_ms)}"
            else:
                text += "   · tap"
            if step.delay_after_ms:
                text += f", then {step.delay_after_ms} ms"
        elif ps is not None and ps.game:
            text += "   · no key needed"
            if step.delay_after_ms:
                text += f", then {step.delay_after_ms} ms"
        elif ps is not None:
            text += f"   · ⚠ skipped: {ps.problem}"
    if not step.enabled:
        text += "   (off)"
    return text


NOTE_ROLE = Qt.ItemDataRole.UserRole + 1  # a link after a step's text (see StepRow)
OCR_NEEDED = "Requires optical character recognition"
OCR_PAGE = "Optical Character Recognition"


class StepRow(QStyledItemDelegate):
    """A step's line, plus a link after it where the step needs something turned on."""

    GAP = 14

    def note_rect(self, option, index) -> QRect | None:
        note = index.data(NOTE_ROLE)
        if not note:
            return None
        opt = type(option)(option)
        self.initStyleOption(opt, index)
        style = opt.widget.style() if opt.widget else QApplication.style()
        text = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, opt.widget)
        fm = opt.fontMetrics
        x = text.left() + 4 + fm.horizontalAdvance(opt.text) + self.GAP
        return QRect(x, text.top(), fm.horizontalAdvance(note) + 2, text.height())

    def paint(self, p: QPainter, option, index) -> None:
        super().paint(p, option, index)
        r = self.note_rect(option, index)
        if r is None:
            return
        p.save()
        font = QFont(option.font)
        font.setUnderline(True)
        p.setFont(font)
        p.setPen(QColor(PALETTE["error"]))
        p.drawText(
            r,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            index.data(NOTE_ROLE),
        )
        p.restore()

    def sizeHint(self, option, index) -> QSize:
        size = super().sizeHint(option, index)
        note = index.data(NOTE_ROLE)
        if note:
            size.setWidth(size.width() + self.GAP + option.fontMetrics.horizontalAdvance(note))
        return size


class StepList(QListWidget):
    """Steps in order; drag to reorder. A bright line shows where a step will land.

    The drag is the list's own, not Qt's drag and drop: that goes through the system's
    drag loop, which stalls now and then on Windows while a row is carried around."""

    reordered = Signal()
    note_clicked = Signal(int)  # the row whose link was clicked

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setItemDelegate(StepRow(self))
        self.setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.drop_y: int | None = None
        self._press: tuple[int, QPoint] | None = None  # row and where it was pressed
        self._drag_row = -1  # the row being carried, or -1
        self._slot = -1  # where it would land: the row it goes in front of
        self._scroll = QTimer(self)  # scrolls while the pointer is near the top or bottom
        self._scroll.setInterval(30)
        self._scroll.timeout.connect(self._autoscroll)

    def _slot_at(self, y: int) -> tuple[int, int]:
        """The gap between rows nearest to y (viewport coordinates): the row it's in
        front of (count() for the end), and its y."""
        n = self.count()
        if n == 0:
            return 0, 0
        first = self.indexAt(QPoint(4, 0)).row()
        first = 0 if first < 0 else first
        best = (0, 0)
        best_d = None
        for i in range(max(0, first - 1), n):
            r = self.visualItemRect(self.item(i))
            for slot, edge in ((i, r.top()), (i + 1, r.bottom() + 1)):
                d = abs(edge - y)
                if best_d is None or d < best_d:
                    best, best_d = (slot, edge), d
            if r.top() > y + r.height():
                break  # rows further down are only further away
        return best

    def _slot_y(self, y: int) -> int:
        return self._slot_at(y)[1]

    def mousePressEvent(self, e) -> None:
        super().mousePressEvent(e)
        pos = e.position().toPoint()
        row = self.indexAt(pos).row()
        left = e.button() == Qt.MouseButton.LeftButton
        self._press = (row, pos) if left and row >= 0 and self._note_at(pos) < 0 else None

    def _carry(self, pos: QPoint) -> None:
        slot, y = self._slot_at(pos.y())
        if (slot, y) != (self._slot, self.drop_y):
            old = self.drop_y
            self._slot, self.drop_y = slot, y
            w = self.viewport().width()
            for at in (old, y):  # only the strips the line leaves and lands on
                if at is not None:
                    self.viewport().update(0, at - 6, w, 12)
        edge = 24
        near = pos.y() < edge or pos.y() > self.viewport().height() - edge
        if near and not self._scroll.isActive():
            self._scroll.start()
        elif not near:
            self._scroll.stop()

    def _autoscroll(self) -> None:
        if self._drag_row < 0:
            self._scroll.stop()
            return
        pos = self.viewport().mapFromGlobal(QCursor.pos())
        bar = self.verticalScrollBar()
        step = -1 if pos.y() < 24 else 1
        bar.setValue(bar.value() + step * max(1, bar.singleStep()))
        self._carry(pos)
        self.viewport().update()

    def _end_drag(self) -> None:
        self._scroll.stop()
        self._drag_row, self._slot, self.drop_y = -1, -1, None
        self.viewport().unsetCursor()
        self.viewport().update()

    def keyPressEvent(self, e) -> None:
        if self._drag_row >= 0 and e.key() == Qt.Key.Key_Escape:
            self._press = None
            self._end_drag()  # put down where it was
            return
        super().keyPressEvent(e)

    def move_row(self, row: int, slot: int) -> bool:
        """Move a row to the gap in front of slot. True if it moved."""
        to = slot - 1 if slot > row else slot
        if row < 0 or to == row or not (0 <= to < self.count()):
            return False
        it = self.takeItem(row)
        self.insertItem(to, it)
        self.setCurrentRow(to)
        self.reordered.emit()
        return True

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        if self.drop_y is None:
            return
        from PySide6.QtGui import QPainter, QPen

        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(PALETTE["accent_light"]), 3))
        y = max(2, min(self.drop_y, self.viewport().height() - 2))
        p.drawLine(6, y, self.viewport().width() - 6, y)
        p.setBrush(QColor(PALETTE["accent_light"]))
        p.drawEllipse(2, y - 4, 8, 8)
        p.end()

    def steps(self) -> list[SequenceStep]:
        return [self.item(i).data(ROLE) for i in range(self.count())]

    def _note_at(self, pos) -> int:
        """The row whose link is under pos (viewport coordinates), or -1."""
        index = self.indexAt(pos)
        if not index.isValid() or not index.data(NOTE_ROLE):
            return -1
        from PySide6.QtWidgets import QStyleOptionViewItem

        opt = QStyleOptionViewItem()
        self.initViewItemOption(opt)
        opt.rect = self.visualRect(index)
        r = self.itemDelegate().note_rect(opt, index)
        return index.row() if r is not None and r.contains(pos) else -1

    def mouseMoveEvent(self, e) -> None:
        pos = e.position().toPoint()
        if self._drag_row >= 0:
            self._carry(pos)
            return
        if self._press is not None and e.buttons() & Qt.MouseButton.LeftButton:
            row, start = self._press
            if (pos - start).manhattanLength() >= QApplication.startDragDistance():
                self._drag_row = row
                self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
                self._carry(pos)
                return
        on = self._note_at(pos) >= 0
        shape = Qt.CursorShape.PointingHandCursor if on else Qt.CursorShape.ArrowCursor
        if self.viewport().cursor().shape() != shape:
            self.viewport().setCursor(shape)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        self._press = None
        if self._drag_row >= 0:
            row, slot = self._drag_row, self._slot
            self._end_drag()
            self.move_row(row, slot)
            return
        row = self._note_at(e.position().toPoint())
        super().mouseReleaseEvent(e)
        if row >= 0 and e.button() == Qt.MouseButton.LeftButton:
            self.note_clicked.emit(row)


class SequenceEditor(FitScroll):
    changed = Signal()  # saved; list needs a refresh
    regrouped = Signal(str)  # moved to this group ("" for none) with the Group drop-down
    show_action = Signal(str)  # open this action on the Commands page
    open_settings = Signal(str)  # open Settings on this page

    def __init__(self, service: VoiceService, parent=None) -> None:
        super().__init__(460, parent)
        self.service = service
        self.bridge = None  # set by SequencesTab; Say a Command needs it
        self.seq: Sequence | None = None
        self._loading = False
        self.setObjectName("editorScroll")
        body = QWidget()
        self.setWidget(body)
        lay = self.lay = QVBoxLayout(body)
        lay.setContentsMargins(metrics.PAD, metrics.PAD, metrics.PAD + 4, metrics.PAD)
        lay.setSpacing(metrics.GAP)

        self.empty = label(
            f"{INTRO}\n\nPick a sequence on the left, or make a new one.", "muted", wrap=True
        )
        lay.addWidget(self.empty)
        self.body = QWidget()
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(8)
        lay.addWidget(self.body)
        lay.addStretch(1)

        # name + enabled
        self.name = QLineEdit()
        self.name.setPlaceholderText("Name, e.g. “Attack Mode”")
        self.name.editingFinished.connect(self._name_changed)
        self.name.setObjectName("titleEdit")
        self.name.setToolTip("The sequence's name. Click to change it.")
        self.enabled = Switch("Sequence on")
        self.enabled.setToolTip("Off: the sequence is kept, but saying it does nothing.")
        self.enabled.toggled.connect(self._enabled_changed)
        self.delete_btn = QPushButton()
        self.delete_btn.setObjectName("danger")
        self.delete_btn.setAccessibleName("Delete Sequence")
        self.delete_btn.setToolTip("Delete this sequence")
        set_icon(self.delete_btn, "trash-red")
        self.delete_btn.clicked.connect(self._delete)
        top = QHBoxLayout()
        top.setSpacing(metrics.GAP)
        # The name's text lines up with everything under it: its box's padding and
        # border (only seen on hover) hang out to the left instead.
        self.name.setStyleSheet("QLineEdit#titleEdit { margin-left: -7px; }")
        top.addWidget(self.name, 1)
        top.addSpacing(4)
        top.addWidget(self.enabled, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(self.delete_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        bl.addLayout(top)
        self.group = QComboBox()
        self.group.setMinimumWidth(180)
        self.group.setMinimumHeight(metrics.CTL)
        self.group.setToolTip("The folder this sequence is listed under")
        self.group.activated.connect(self._group_picked)
        group_lbl = field_label("Folder")
        group_lbl.setBuddy(self.group)
        group_row = QHBoxLayout()
        group_row.setSpacing(metrics.GAP)
        group_row.addWidget(group_lbl)
        group_row.addWidget(self.group)
        group_row.addStretch(1)
        bl.addLayout(group_row)

        # phrases
        box, cl = editor_card("Commands")
        box.head.insertWidget(1, info_mark("Voice commands you speak that execute the sequence."))
        bl.addWidget(box)
        from dudecmd.ui.widgets.phrase_chips import ChipList, add_field

        self.phrases = ChipList()
        empty_hint(
            self.phrases, "No commands yet. Type one below, then say it to run the sequence."
        )
        from dudecmd.ui.widgets import phrase_modes

        phrase_modes.install(
            self.phrases, lambda: self.seq.phrase_modes if self.seq else {}, self._set_phrase_mode
        )
        self.phrases.chips()
        self.phrases.remove_requested.connect(self._remove_item)
        cl.addWidget(self.phrases)
        self.new_phrase = add_field()
        self.new_phrase.returnPressed.connect(self._add_phrase)
        cl.addLayout(say_row(self.new_phrase, self._say_command))
        self.phrase_msg = label("", wrap=True)
        self.phrase_msg.setVisible(False)
        cl.addWidget(self.phrase_msg)
        # steps: a toolbar (ways to add a step on the left, small buttons for the picked
        # step on the right), the list, then the picked step's settings
        self.total = label("", "muted", wrap=True)
        box, sl0 = editor_card("Steps", self.total)
        bl.addWidget(box)
        box.head.insertWidget(1, info_mark(MINIMUM_NOTE))
        self.steps = StepList()
        self.steps.note_clicked.connect(lambda _row: self.open_settings.emit(OCR_PAGE))
        self.steps.reordered.connect(self._reordered)
        self.steps.currentRowChanged.connect(self._show_step)
        self.add_action = QPushButton("Action")
        self.add_action.setObjectName("primary")
        set_icon(self.add_action, "plus")
        self.add_action.clicked.connect(self._add_actions)
        self.add_action.setAccessibleName("Add Action")
        self.add_action.setToolTip("Add actions from your keybinds")
        self.add_key = QPushButton("Key Press")
        self.add_key.setAccessibleName("Add Key Press")
        set_icon(self.add_key, "keyboard")
        self.add_key.setToolTip(KEY_PRESS_TIP)
        self.add_key.clicked.connect(self._add_key)
        self.add_seq = QPushButton("Sequence")
        self.add_seq.setAccessibleName("Add Sequence")
        set_icon(self.add_seq, "layers")
        self.add_seq.setToolTip(ADD_SEQUENCE_TIP)
        self.add_seq.clicked.connect(self._add_sequences)
        self.add_wait = QPushButton("Wait")
        self.add_wait.setAccessibleName("Add Wait")
        self.add_wait.setToolTip("Add a pause between steps")
        set_icon(self.add_wait, "clock")
        self.add_wait.clicked.connect(self._add_wait)
        self.add_msg = QPushButton("Message")
        self.add_msg.setAccessibleName("Add Message")
        set_icon(self.add_msg, "message")
        self.add_msg.setToolTip("Show a line on the overlay, like “Reload missiles”.")
        self.add_msg.clicked.connect(self._add_message)
        self.add_text = QPushButton("Text")
        self.add_text.setAccessibleName("Add Text")
        set_icon(self.add_text, "scan")
        self.add_text.setToolTip("Click or wait for text on screen, or type some in.")
        from PySide6.QtWidgets import QMenu

        text_menu = QMenu(self.add_text)
        text_menu.addAction("Click Text", lambda: self._add_text_step(CLICK_TEXT_STEP))
        text_menu.addAction("Wait for Text", lambda: self._add_text_step(WAIT_TEXT_STEP))
        text_menu.addSeparator()
        text_menu.addAction("Type Text", lambda: self._add_text_step(TYPE_STEP))
        self.add_text.setMenu(text_menu)
        self.add_mouse = QPushButton("Mouse")
        self.add_mouse.setAccessibleName("Add Mouse")
        set_icon(self.add_mouse, "mouse")
        self.add_mouse.setToolTip("Click a spot on the screen, or drag from one spot to another.")
        mouse_menu = QMenu(self.add_mouse)
        mouse_menu.addAction("Click At", lambda: self._add_mouse_step(CLICK_STEP))
        mouse_menu.addAction("Slide", lambda: self._add_mouse_step(SLIDE_STEP))
        self.add_mouse.setMenu(mouse_menu)
        self.record = QPushButton("Record")
        set_icon(self.record, "record")
        self.record.setToolTip("Press keys the way you would in the game and turn them into steps.")
        self.record.clicked.connect(self._record)
        self.set_all = QPushButton()
        set_icon(self.set_all, "clock")
        self.set_all.setAccessibleName("Set All Timings")
        self.set_all.setToolTip("Set All Timings: the hold and wait times of every step at once")
        self.set_all.clicked.connect(self._set_all)
        adders = QWidget()
        add_row = FlowLayout(adders)  # wraps when the editor is narrow
        add_row.setContentsMargins(0, 0, 0, 0)
        for b in (
            self.add_action,
            self.add_key,
            self.add_seq,
            self.record,
            self.add_wait,
            self.add_msg,
            self.add_text,
            self.add_mouse,
        ):
            add_row.addWidget(b)
        tools = QHBoxLayout()
        tools.setContentsMargins(0, 0, 0, 0)
        tools.setSpacing(metrics.GAP)
        tools.addWidget(adders, 1)
        self.up_btn = QPushButton()
        set_icon(self.up_btn, "arrow-up")
        self.up_btn.setToolTip("Move this step up (Alt+Up)")
        self.up_btn.clicked.connect(lambda: self.move_step(-1))
        self.down_btn = QPushButton()
        set_icon(self.down_btn, "arrow-down")
        self.down_btn.setToolTip("Move this step down (Alt+Down)")
        self.down_btn.clicked.connect(lambda: self.move_step(1))
        self.dup = QPushButton()
        set_icon(self.dup, "copy")
        self.dup.setToolTip("Add a copy right after it (Ctrl+D)")
        self.dup.clicked.connect(self._duplicate)
        self.del_step = QPushButton()
        self.del_step.setObjectName("danger")
        set_icon(self.del_step, "trash-red")
        self.del_step.setToolTip("Remove this step (Delete)")
        self.del_step.clicked.connect(self._remove_step)
        for b, name in (
            (self.set_all, "Set All Timings"),
            (self.up_btn, "Move Up"),
            (self.down_btn, "Move Down"),
            (self.dup, "Duplicate"),
            (self.del_step, "Remove Step"),
        ):
            b.setAccessibleName(name)
            tools.addWidget(b, 0, Qt.AlignmentFlag.AlignTop)
        sl0.addLayout(tools)
        sl0.addWidget(self.steps)
        sl0.addWidget(BoxGrip(self.steps, "sequence_steps", service.config, 260))
        self.msg = label("", wrap=True)
        self.msg.setVisible(False)
        sl0.addWidget(self.msg)

        # The picked step's settings, right under the list. Its buttons are in the
        # toolbar above, and on right-click, with Delete, Ctrl+D and Alt+Up / Alt+Down
        # as shortcuts in the list.
        self.step_box = QFrame()
        self.step_box.setObjectName("stepBox")
        sl = QVBoxLayout(self.step_box)
        sl.setContentsMargins(12, 10, 12, 12)
        sl.setSpacing(metrics.GAP)
        self.step_title = label("", "cardSection", wrap=True)
        sl.addWidget(self.step_title)
        for keys, fn in (
            ("Alt+Up", lambda: self.move_step(-1)),
            ("Alt+Down", lambda: self.move_step(1)),
            ("Delete", self._remove_step),
            ("Ctrl+D", self._duplicate),
        ):
            sc = QShortcut(QKeySequence(keys), self.steps)
            sc.setContext(Qt.ShortcutContext.WidgetShortcut)
            sc.activated.connect(fn)
        self.steps.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.steps.customContextMenuRequested.connect(self._step_menu)
        self.bind_pick = QComboBox()
        self.bind_pick.currentIndexChanged.connect(self._bind_changed)
        self.bind_row = QWidget()
        h = QHBoxLayout(self.bind_row)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(field_label("Key to press"))
        h.addWidget(self.bind_pick, 1)
        sl.addWidget(self.bind_row)
        # A Key Press step: its key, and Change to press a new one.
        self.key_text = label("", "keyBox")
        self.key_change = QPushButton("Change")
        self.key_change.setToolTip("Press a different key for this step")
        self.key_change.clicked.connect(self._change_key)
        self.key_text.setFixedHeight(self.key_change.sizeHint().height())
        self.key_row = QWidget()
        h = QHBoxLayout(self.key_row)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(field_label("Key to press"))
        h.addWidget(self.key_text, 1)
        h.addWidget(self.key_change)
        sl.addWidget(self.key_row)
        # Press it, or keep it down for the steps after it until a Let Go step.
        self.press_how = QComboBox()
        for text, held in (("Press", ""), ("Hold Down", HOLD_DOWN), ("Let Go", LET_GO)):
            self.press_how.addItem(text, held)
        self.press_how.setToolTip(
            "Hold Down keeps the key down for the steps after it, until a Let Go step for "
            "the same key."
        )
        self.press_how.currentIndexChanged.connect(self._press_how_changed)
        self.press_how_row = QWidget()
        h = QHBoxLayout(self.press_how_row)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(field_label("How to press"))
        h.addWidget(self.press_how)
        h.addStretch(1)
        sl.addWidget(self.press_how_row)
        self.press_info = label("", "muted", wrap=True)
        sl.addWidget(self.press_info)
        self.goto_btn = QPushButton("Show in Commands")
        self.goto_btn.setToolTip("Open this action on the Commands page to see its keybinds.")
        self.goto_btn.clicked.connect(self._goto_action)
        sl.addLayout(row(self.goto_btn))
        self.hold = HoldTime()
        self.hold.setFixedWidth(EDITOR_NUMBER_W)
        self.hold.valueChanged.connect(self._hold_changed)
        self.hold_row = QWidget()
        h = QHBoxLayout(self.hold_row)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(field_label("Hold for"))
        h.addWidget(self.hold)
        h.addStretch(1)
        sl.addWidget(self.hold_row)
        self.delay = QSpinBox()
        self.delay.setFixedWidth(EDITOR_NUMBER_W)
        self.delay.setRange(0, 10_000)
        self.delay.setSingleStep(50)
        self.delay.setSuffix(" ms")
        self.delay.valueChanged.connect(self._delay_changed)
        self.delay_row = QWidget()
        h = QHBoxLayout(self.delay_row)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(field_label("Then wait"))
        h.addWidget(self.delay)
        h.addStretch(1)
        sl.addWidget(self.delay_row)
        self.wait = QSpinBox()
        self.wait.setFixedWidth(EDITOR_NUMBER_W)
        self.wait.setRange(0, MAX_RUNTIME_MS)
        self.wait.setSingleStep(100)
        self.wait.setSuffix(" ms")
        self.wait.valueChanged.connect(self._wait_changed)
        self.wait_row = QWidget()
        h = QHBoxLayout(self.wait_row)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(field_label("Wait for"))
        h.addWidget(self.wait)
        h.addStretch(1)
        sl.addWidget(self.wait_row)
        # message steps
        self.msg_text = QLineEdit()
        self.msg_text.setMaxLength(MAX_MESSAGE_LEN)
        self.msg_text.setPlaceholderText("For example: Reload missiles")
        self.msg_text.textEdited.connect(self._message_changed)
        self.msg_icon = QComboBox()
        for icon, name in MESSAGE_ICONS.items():
            self.msg_icon.addItem(f"{icon}  {name}" if icon else name, icon)
        self.msg_icon.currentIndexChanged.connect(self._message_changed)
        self.msg_color = QComboBox()
        for color, name in MESSAGE_COLORS.items():
            self.msg_color.addItem(name, color)
            if color:
                self.msg_color.setItemIcon(self.msg_color.count() - 1, swatch(color))
        self.msg_color.addItem("Custom…", "custom")
        self.msg_color.activated.connect(self._color_picked)
        self.msg_where = QComboBox()
        self.msg_where.addItem("Command Overlay", MAIN_OVERLAY)
        self.msg_where.addItem("Custom Messages", OWN_OVERLAY)
        self.msg_where.setToolTip(
            "Custom Messages is a second box with its own place, size, and look. "
            "Arrange it in Settings › Overlays."
        )
        self.msg_where.currentIndexChanged.connect(self._message_changed)
        self.msg_box = QWidget()
        ml = QVBoxLayout(self.msg_box)
        ml.setContentsMargins(0, 0, 0, 0)
        for text, w in (
            ("Message", self.msg_text),
            ("Icon", self.msg_icon),
            ("Color", self.msg_color),
            ("Show on", self.msg_where),
        ):
            h = QHBoxLayout()
            h.addWidget(field_label(text))
            h.addWidget(w, 1)
            ml.addLayout(h)
        ml.addWidget(
            label(
                "It shows as the sequence reaches this step and stays as long as that "
                "overlay is set to. It presses nothing.",
                "muted",
                wrap=True,
            )
        )
        self.edit_msg = QPushButton("Edit Message")
        set_icon(self.edit_msg, "message")
        self.edit_msg.setToolTip("Change it in the message window, with a preview")
        self.edit_msg.clicked.connect(self._edit_message)
        ml.addLayout(row(self.edit_msg))
        sl.addWidget(self.msg_box)
        self.mouse_box = QWidget()
        mb = QVBoxLayout(self.mouse_box)
        mb.setContentsMargins(0, 0, 0, 0)
        from PySide6.QtWidgets import QGridLayout

        from dudecmd.store.commands import SCREEN_LIMIT

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        self.mouse_rows: list[QLabel] = []
        self.mouse_spins: list[QSpinBox] = []
        for r, name in enumerate(("Point", "End")):
            lbl = field_label(name)
            self.mouse_rows.append(lbl)
            grid.addWidget(lbl, r, 0)
            for c, axis in enumerate(("X", "Y")):
                spin = QSpinBox()
                spin.setRange(-SCREEN_LIMIT, SCREEN_LIMIT)
                spin.setPrefix(f"{axis}  ")
                spin.setSuffix(" px")
                spin.setMinimumWidth(120)
                spin.valueChanged.connect(self._mouse_changed)
                grid.addWidget(spin, r, 1 + c)
                self.mouse_spins.append(spin)
        cap = field_label("Caption")
        self.caption = QLineEdit()
        self.caption.setMaxLength(MAX_CAPTION_LEN)
        self.caption.setPlaceholderText("For example: Restock")
        self.caption.setAccessibleName("Caption")
        self.caption.setToolTip("A name for what's there. It doesn't change where it clicks.")
        self.caption.textEdited.connect(self._caption_changed)
        grid.addWidget(cap, 2, 0)
        grid.addWidget(self.caption, 2, 1, 1, 2)
        grid.setColumnStretch(3, 1)
        mb.addLayout(grid)
        self.mouse_info = label("", "muted", wrap=True)
        mb.addWidget(self.mouse_info)
        self.mouse_linux = label(LINUX_MOUSE_NOTE, "warnText", wrap=True)
        self.mouse_linux.setVisible(not system.IS_WINDOWS)
        mb.addWidget(self.mouse_linux)
        sl.addWidget(self.mouse_box)
        # text steps
        self.text_find = QLineEdit()
        self.text_find.setMaxLength(MAX_TEXT_LEN)
        self.text_find.setPlaceholderText("For example: Accept Contract")
        self.text_find.textEdited.connect(self._text_changed)
        self.text_wait = QSpinBox()
        self.text_wait.setFixedWidth(EDITOR_NUMBER_W)
        self.text_wait.setRange(1, MAX_TEXT_WAIT_MS // 1000)
        self.text_wait.setSuffix(" s")
        self.text_wait.valueChanged.connect(self._text_changed)
        self.text_box = QWidget()
        tl = QVBoxLayout(self.text_box)
        tl.setContentsMargins(0, 0, 0, 0)
        h = QHBoxLayout()
        h.addWidget(field_label("Text"))
        h.addWidget(self.text_find, 1)
        tl.addLayout(h)
        self.look_row = QWidget()
        h = QHBoxLayout(self.look_row)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(field_label("Look for"))
        h.addWidget(self.text_wait)
        h.addStretch(1)
        tl.addWidget(self.look_row)
        sl.insertWidget(sl.indexOf(self.delay_row), self.text_box)  # text first, then the wait
        self.text_notes = QWidget()
        nl = QVBoxLayout(self.text_notes)
        nl.setContentsMargins(0, 0, 0, 0)
        self.text_info = label("", "muted", wrap=True)
        nl.addWidget(self.text_info)
        self.text_off = label("", "warnText", wrap=True)
        self.text_off.setTextFormat(Qt.TextFormat.RichText)
        self.text_off.linkActivated.connect(lambda _href: self.open_settings.emit(OCR_PAGE))
        nl.addWidget(self.text_off)
        sl.insertWidget(sl.indexOf(self.delay_row) + 1, self.text_notes)
        self.steps.itemDoubleClicked.connect(self._step_double_clicked)
        self.step_on = Switch("Step on")
        self.step_on.setToolTip("Off: the sequence skips this step.")
        self.step_on.toggled.connect(self._step_on_changed)
        step_on_row = QHBoxLayout()
        on_name = field_label("Step on")
        on_name.setBuddy(self.step_on)
        step_on_row.addWidget(on_name)
        step_on_row.addWidget(self.step_on)
        step_on_row.addStretch(1)
        sl.addLayout(step_on_row)
        sl0.addWidget(self.step_box)

        # reply
        box, rl = editor_card("Reply")
        bl.addWidget(box)
        self.reply = ReplyPicker(
            main_voice=lambda: main_voice_name(service),
            player=lambda: getattr(service, "feedback", None),
        )
        self.reply.changed.connect(self._reply_changed)
        rl.addWidget(self.reply)

        self._hold_default: int | None = None  # the hold that "not set by hand" means
        self.show_sequence(None)

    # -- show --
    def show_sequence(self, seq: Sequence | None) -> None:
        self.seq = seq
        self.empty.setVisible(seq is None)
        self.body.setVisible(seq is not None)
        if seq is None:
            return
        self._loading = True
        self.name.setText(seq.name)
        self.enabled.setChecked(seq.enabled)
        self._fill_groups()
        self.reply.set_value(seq.reply)
        self.phrases.clear()
        for p in seq.phrases:
            self.phrases.addItem(p)
        self._tag_phrases()
        self.phrase_msg.setText("")
        self.phrase_msg.setVisible(False)
        self.msg.setText("")
        self.msg.setVisible(False)
        self._loading = False
        self._fill_steps(0 if seq.steps else -1)

    def _fill_groups(self) -> None:
        self.group.blockSignals(True)
        self.group.clear()
        self.group.addItem(NO_GROUP, "")
        for g in self.service.commands.sequence_groups:
            self.group.addItem(g, g)
        at = self.group.findData(self.seq.group if self.seq else "")
        self.group.setCurrentIndex(max(0, at))
        self.group.blockSignals(False)

    def _group_picked(self, _index: int) -> None:
        group = self.group.currentData() or ""
        if self.seq is not None and group != self.seq.group:
            self.regrouped.emit(group)

    def _plan(self):
        return plan_sequence(
            self.seq,
            {a.id: a for a in self.service.index.actions},
            self.service.index.activation_modes,
            self._timing(),
            getattr(self.service.pipeline, "game", None),
        )

    def _timing(self) -> TimingSettings:
        p = self.service.pipeline
        return p.timing if p is not None else TimingSettings.from_config(self.service.config)

    def _pref(self, key: str) -> int:
        from dudecmd.store.config import DEFAULTS

        prefs = self.service.config.get("preferences", {})
        return int(prefs.get(key, DEFAULTS["preferences"][key]))

    def _fill_steps(self, select: int | None = None) -> None:
        cur = self.steps.currentRow() if select is None else select
        planned = {id(ps.step): ps for ps in self._plan().steps}
        place = keep_scroll(self.steps).__enter__()
        self.steps.blockSignals(True)
        self.steps.clear()
        muted = QBrush(QColor(PALETTE["muted"]))
        warn = QBrush(QColor(PALETTE["warning"]))
        error = QBrush(QColor(PALETTE["error"]))
        ocr_off = not self.service.ocr_on()
        for i, st in enumerate(self.seq.steps, 1):
            ps = planned.get(id(st))
            name = self._action_label(st.action_id, st) if st.type == ACTION_STEP else ""
            it = QListWidgetItem(step_text(ps, st, i, name))
            it.setData(ROLE, st)
            if not st.enabled:
                it.setForeground(muted)
            elif st.type in TEXT_STEPS and ocr_off:  # it would stop the sequence
                it.setForeground(error)
                it.setData(NOTE_ROLE, OCR_NEEDED)
                it.setToolTip(f"{OCR_NEEDED}. Click to open Settings.")
            elif ps is not None and not ps.runnable:
                it.setForeground(warn)
            self.steps.addItem(it)
        self.steps.blockSignals(False)
        if self.steps.count():
            self.steps.setCurrentRow(max(0, min(cur, self.steps.count() - 1)))
        place.__exit__(None, None, None)  # your place in the list stays put
        self._show_step(self.steps.currentRow())
        self._show_total()

    def _show_total(self) -> None:
        sp = self._plan()
        n = self.seq.action_count
        text = f"Runs in about {duration_text(sp.total_ms)} · {n} of {MAX_ACTIONS} actions"
        if self.seq.mouse_count:
            m = self.seq.mouse_count
            text += f" · {m} mouse step{'' if m == 1 else 's'}"
        color = PALETTE["muted"]
        if sp.too_long:
            text += f" · over the {RUNTIME_LIMIT} limit, it won't run"
            color = PALETTE["error"]
        elif self._needs_ocr():
            text += " · needs optical character recognition to run"
            color = PALETTE["error"]
        elif sp.skipped:
            text += f" · {len(sp.skipped)} step(s) will be skipped"
            color = PALETTE["warning"]
        self.total.setText(text)
        self.total.setStyleSheet(f"color: {color};")
        full = len(self.seq.steps) >= MAX_STEPS
        self.add_action.setEnabled(not full and n < MAX_ACTIONS)
        self.add_key.setEnabled(not full and n < MAX_ACTIONS)
        self.record.setEnabled(not full and n < MAX_ACTIONS)
        self.add_wait.setEnabled(not full)
        self.add_msg.setEnabled(not full)
        self.add_mouse.setEnabled(not full)
        others = [s for s in self.service.commands.sequences if s is not self.seq and s.steps]
        self.add_seq.setEnabled(not full and bool(others))
        self.dup.setEnabled(not full and self.steps.currentRow() >= 0)
        self.set_all.setEnabled(bool(self.seq.steps))

    def _needs_ocr(self) -> bool:
        """It has a text step that's on, and OCR is off: it would stop at that step."""
        return not self.service.ocr_on() and any(
            st.enabled and st.type in TEXT_STEPS for st in self.seq.steps
        )

    def _action_label(self, action_id: str | None, st: SequenceStep | None = None) -> str:
        if action_id == GENERIC:
            return f"Press {key_label(st.bind_choice if st else None)}"
        a = self.service.action(action_id or "")
        return a.label if a else f"{action_id} (not in your game)"

    def _current_step(self) -> SequenceStep | None:
        it = self.steps.currentItem()
        return it.data(ROLE) if it else None

    def _show_step(self, _row: int = -1) -> None:
        st = self._current_step()
        self.step_box.setVisible(st is not None)
        self.del_step.setEnabled(st is not None)
        self.dup.setEnabled(st is not None and len(self.seq.steps) < MAX_STEPS)
        if st is None:
            self.up_btn.setEnabled(False)
            self.down_btn.setEnabled(False)
            return
        i = self.steps.currentRow()
        self.up_btn.setEnabled(i > 0)
        self.down_btn.setEnabled(i < len(self.seq.steps) - 1)
        self._loading = True
        is_action = st.type == ACTION_STEP
        is_message = st.type == MESSAGE_STEP
        from dudecmd.ui.access import simple_mode

        self.simple = simple_mode(self.service.config)
        is_mouse = st.type in MOUSE_STEPS
        is_type = st.type == TYPE_STEP
        is_text = st.type in TEXT_STEPS or is_type
        # Each row is shown or hidden once, as it ends up. Hiding the box you're typing in,
        # even for a moment, sends the cursor on to the next box.
        self.bind_row.setVisible(is_action and not self.simple and st.action_id != GENERIC)
        self.key_row.setVisible(is_action and st.action_id == GENERIC)
        self.press_how_row.setVisible(is_action and not self.simple)
        self.press_info.setVisible(is_action and not self.simple)
        self.delay_row.setVisible((is_action or is_mouse or is_text) and not self.simple)
        self.wait_row.setVisible(st.type == WAIT_STEP)
        self.msg_box.setVisible(is_message)
        self.mouse_box.setVisible(is_mouse)
        self.text_box.setVisible(is_text)
        self.text_notes.setVisible(is_text)
        self.delay.setMinimum(MIN_MOUSE_GAP_MS if is_mouse else 0)
        if not is_action:
            self.hold_row.setVisible(False)
            self.goto_btn.setVisible(False)
        self.step_on.setChecked(st.enabled)
        if is_message:
            self.step_title.setText("Message")
            self.msg_text.setText(st.message)
            self.msg_icon.setCurrentIndex(max(0, self.msg_icon.findData(st.icon)))
            self._show_color(st.color)
            self.msg_where.setCurrentIndex(max(0, self.msg_where.findData(st.overlay)))
            self._loading = False
            return
        if is_type:
            self.step_title.setText("Type Text")
            self.delay.setValue(st.delay_after_ms)
            self.look_row.setVisible(False)
            self.text_find.setMaxLength(MAX_TYPE_LEN)
            self.text_find.setPlaceholderText("For example: o7")
            if self.text_find.text() != st.text:
                self.text_find.setText(st.text)
            self.text_info.setText(
                "Types this into whatever has the keyboard, like a box clicked just before. "
                "To send it, add a Key Press step for Enter after."
            )
            self._type_warning(st)
            self._loading = False
            return
        if is_text:
            self.look_row.setVisible(True)
            self.text_find.setMaxLength(MAX_TEXT_LEN)
            self.text_find.setPlaceholderText("For example: Accept Contract")
            clicks = st.type == CLICK_TEXT_STEP
            self.step_title.setText("Click Text" if clicks else "Wait for Text")
            self.delay.setValue(st.delay_after_ms)
            if self.text_find.text() != st.text:
                self.text_find.setText(st.text)
            self.text_wait.setValue(max(1, round(st.wait_ms / 1000)))
            self.text_info.setText(
                "Finds this text in the game window and clicks the middle of it. If it "
                "doesn't show up in time, the sequence stops here."
                if clicks
                else "Waits until this text shows in the game window, then carries on. If it "
                "doesn't show up in time, the sequence stops here."
            )
            off = not self.service.ocr_on()
            self.text_off.setStyleSheet(f"color: {PALETTE['error']};")
            self.text_off.setText(
                'Requires <a href="ocr">Optical Character Recognition</a> to be enabled.'
                if off
                else ""
            )
            self.text_off.setVisible(off)
            self._loading = False
            return
        if is_mouse:
            slide = st.type != CLICK_STEP
            self.step_title.setText("Slide" if slide else "Click At")
            self.delay.setValue(st.delay_after_ms)
            self.mouse_rows[0].setText("Start" if slide else "Point")
            for w in (self.mouse_rows[1], *self.mouse_spins[2:]):
                w.setVisible(slide)
            for spin, v in zip(self.mouse_spins, (st.x, st.y, st.x2, st.y2), strict=True):
                spin.setValue(v)
            self.caption.setText(st.caption)
            self._mouse_info(st)
            self._loading = False
            return
        if not is_action:
            self.step_title.setText("Wait")
            self.wait.setValue(st.wait_ms)
            self._loading = False
            return
        self.step_title.setText(held_label(st, self._action_label(st.action_id, st)))
        if st.action_id == GENERIC:
            self.key_text.setText(key_label(st.bind_choice))
        self.press_how.setCurrentIndex(max(0, self.press_how.findData(st.held)))
        self.delay.setValue(st.delay_after_ms)
        a = self.service.action(st.action_id or "")
        self.bind_pick.clear()
        binds = self.service.voice_binds(a) if a else []
        from dudecmd.importer.display import badge

        for b in binds:
            self.bind_pick.addItem(badge(b, self.service.index.devices), bind_key(b))
        i = self.bind_pick.findData(st.bind_choice) if st.bind_choice else 0
        self.bind_pick.setCurrentIndex(max(0, i))
        self.bind_row.setEnabled(len(binds) > 1)  # GENERIC has none: it presses its own key
        self._show_press(st)
        self._loading = False

    def _goto_action(self) -> None:
        st = self._current_step()
        if st is not None and st.action_id and st.action_id != GENERIC:
            self.show_action.emit(st.action_id)

    def _show_press(self, st: SequenceStep) -> None:
        ps = next((p for p in self._plan().steps if p.step is st), None)
        if ps is not None and ps.game:
            self.press_info.setText("The game does this itself, so it needs no key.")
            self.press_info.setStyleSheet("")
            self.hold_row.setVisible(False)
            self.goto_btn.setVisible(False)
            return
        if ps is None or ps.plan is None:
            why = ps.problem if ps else "step is off"
            self.press_info.setText(
                f"This step will be skipped: {why}. Bind the action to a key in Star "
                "Citizen, and NOVA picks it up (or press F5)."
                if ps and st.enabled
                else f"This step will be skipped: {why}."
            )
            self.press_info.setStyleSheet(f"color: {PALETTE['warning']};")
            self.hold_row.setVisible(False)
            self.goto_btn.setVisible(bool(st.enabled and st.action_id not in (None, GENERIC)))
            return
        plan = ps.plan
        self.goto_btn.setVisible(False)
        self.press_info.setStyleSheet("")
        if st.held:  # down until a Let Go, or up: no time to hold it for
            self.hold_row.setVisible(False)
            self.press_info.setText(
                "Keeps the key down for the steps after it, until a Let Go step for the same "
                "key. Without one, it's let go when the sequence ends."
                if st.held == HOLD_DOWN
                else "Lets go of the key an earlier Hold Down step kept down."
            )
            return
        timing = self._timing()
        if plan.family == HOLD:
            # The shortest hold the game accepts (+ margin) is the spin box's floor.
            floor = plan.game_hold_ms + timing.hold_margin_ms
            self._hold_default = max(floor, timing.default_hold_ms)
            self.hold.setMinimum(floor)
            self.hold.setSpecialValueText("")
            self.hold.setValue(max(floor, st.hold_ms or self._hold_default))
            self.hold_row.setVisible(not getattr(self, "simple", False))
            self.press_info.setText(minimum_text(plan.game_hold_ms, floor))
        elif plan.family == CONTINUOUS:
            self._hold_default = timing.continuous_hold_ms
            self.hold.setMinimum(50)
            self.hold.setSpecialValueText("")
            self.hold.setValue(st.hold_ms or self._hold_default)
            self.hold_row.setVisible(not getattr(self, "simple", False))
            self.press_info.setText(
                "This action keeps working while the key is held, so choose how long to hold it. "
                + HOLD_LIMIT_TEXT
            )
        elif plan.family == TAP and not plan.is_wheel:
            # A quick tap by default; or hold the key down, like holding W to fly forward.
            self._hold_default = 0
            self.hold.setMinimum(0)
            self.hold.setSpecialValueText("Quick tap")
            self.hold.setValue(st.hold_ms or 0)
            self.hold_row.setVisible(not getattr(self, "simple", False))
            self.press_info.setText(
                "This is normally a quick tap. To keep the key held down, like holding forward to "
                "move, set how long to hold it. " + HOLD_LIMIT_TEXT
            )
        else:
            self.hold_row.setVisible(False)
            self.press_info.setText("How it's pressed: " + plan.press_text())

    # -- edits --
    def _save(self, refill: bool = True) -> None:
        self.service.commands_changed()
        if refill:
            self._fill_steps()
        self.changed.emit()

    def _name_changed(self) -> None:
        if self._loading or self.seq is None:
            return
        name = self.name.text().strip() or "Sequence"
        if name != self.seq.name:
            self.seq.name = name
            self._save(refill=False)

    def _reply_changed(self, value) -> None:
        if self.seq is None:
            return
        self.seq.reply = value
        self._save(refill=False)

    def _enabled_changed(self, on: bool) -> None:
        if self._loading or self.seq is None:
            return
        self.seq.enabled = on
        self._save(refill=False)

    def _say_command(self) -> None:
        if self.seq is None:
            return
        text = ask_by_voice(self.service, self.bridge, self)
        if text:
            self.new_phrase.setText(text)
            self._add_phrase()

    def _add_phrase(self) -> None:
        text = " ".join(self.new_phrase.text().split())
        if not text or self.seq is None:
            return
        if text.lower() in (p.lower() for p in self.seq.phrases):
            self.new_phrase.clear()
            return
        others = self.service.commands.all_phrases()
        others.pop(self.seq.id, None)
        fillers = tuple(self.service.config["recognition"]["fillers"])
        conflicts = check_phrases(self.seq.id, [text], others, fillers)
        blocking = [c for c in conflicts if c.blocking]
        if blocking:
            other = self.service.target_label(blocking[0].other_command_id)
            self._phrase_feedback(False, f"“{text}” is already used by {other}.")
            return
        self.seq.phrases.append(text)
        self.phrases.addItem(text)
        self.new_phrase.clear()
        notes = []
        if conflicts:
            c = conflicts[0]
            other = self.service.target_label(c.other_command_id)
            notes.append(f"“{text}” is close to “{c.other_phrase}” ({other}). {c.message}")
        notes.append(short_word_warning(text, fillers))
        self._phrase_feedback(True, " ".join(n for n in notes if n))
        self._save(refill=False)

    def _tag_phrases(self) -> None:
        from dudecmd.ui.widgets import phrase_modes

        phrase_modes.tag(self.phrases, self.seq.phrase_modes if self.seq else {})

    def _set_phrase_mode(self, phrase: str, mode: str) -> None:
        if self.seq is None:
            return
        modes = dict(self.seq.phrase_modes)
        if mode:
            modes[phrase] = mode
        else:
            modes.pop(phrase, None)
        self.seq.phrase_modes = modes
        self._tag_phrases()
        self._save(refill=False)

    def move_step(self, delta: int) -> None:
        """Move the selected step up (-1) or down (+1)."""
        if self.seq is None:
            return
        i = self.steps.currentRow()
        j = i + delta
        if i < 0 or not 0 <= j < len(self.seq.steps):
            return
        steps = self.seq.steps
        steps[i], steps[j] = steps[j], steps[i]
        self._save(refill=False)
        self._fill_steps(j)
        self.steps.setFocus()

    def _phrase_feedback(self, ok: bool, msg: str) -> None:
        self.phrase_msg.setStyleSheet(f"color: {PALETTE['warning' if ok else 'error']};")
        self.phrase_msg.setText(msg)
        self.phrase_msg.setVisible(bool(msg))

    def _remove_item(self, item) -> None:
        """× on a chip."""
        self.phrases.setCurrentItem(item)
        for it in list(self.phrases.selectedItems()):
            if it is not item:
                it.setSelected(False)
        item.setSelected(True)
        self._remove_phrase()

    def _remove_phrase(self) -> None:
        if self.seq is None:
            return
        for it in self.phrases.selectedItems():
            self.seq.phrases = [p for p in self.seq.phrases if p != it.text()]
            self.seq.phrase_modes.pop(it.text(), None)
            self.phrases.takeItem(self.phrases.row(it))
        self._save(refill=False)

    def _insert(self, steps: list[SequenceStep], defaults: bool = True) -> None:
        room = MAX_STEPS - len(self.seq.steps)
        action_room = MAX_ACTIONS - self.seq.action_count
        kept, dropped = [], 0
        for st in steps[:room]:
            if st.type == ACTION_STEP:
                if action_room <= 0:
                    dropped += 1
                    continue
                action_room -= 1
            kept.append(st)
        steps = kept
        if dropped:
            self.msg.setStyleSheet(f"color: {PALETTE['warning']};")
            self.msg.setText(
                f"A sequence can have up to {MAX_ACTIONS} actions and {MAX_STEPS} steps; "
                f"{dropped} weren't added."
            )
            self.msg.setVisible(True)
        if not steps:
            return
        at = self.steps.currentRow() + 1 if self.steps.currentRow() >= 0 else len(self.seq.steps)
        self.seq.steps[at:at] = steps
        if defaults:
            self._default_pauses(steps)
        self.service.commands_changed()
        self._fill_steps(at + len(steps) - 1)
        self.changed.emit()

    def _default_pauses(self, new: list[SequenceStep]) -> None:
        """New action steps pause for your preferred time: one after a quick press, another
        after a held key."""
        fresh = {id(st) for st in new if st.type == ACTION_STEP}
        if not fresh:
            return
        for ps in self._plan().steps:
            if id(ps.step) in fresh:
                held = ps.plan is not None and ps.plan.family in (HOLD, CONTINUOUS)
                ps.step.delay_after_ms = self._pref("after_hold_ms" if held else "after_press_ms")

    def _add_actions(self) -> None:
        dlg = ActionPicker(
            self.service,
            self,
            title="Add steps",
            subtitle="Pick the actions to press, in order. Hold Ctrl or Shift to pick several.",
            mark_added=False,
            ready_only=True,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._insert([SequenceStep(ACTION_STEP, aid) for aid in dlg.chosen()])

    def _record(self) -> None:
        from dudecmd.ui.record_dialog import RecordDialog

        room = min(MAX_ACTIONS - self.seq.action_count, MAX_STEPS - len(self.seq.steps))
        dlg = RecordDialog(self.service, room, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._insert(dlg.steps(), defaults=False)  # keep the recorded timings

    def _step_menu(self, pos) -> None:
        from PySide6.QtWidgets import QMenu

        it = self.steps.itemAt(pos)
        if it is None:
            return
        self.steps.setCurrentItem(it)
        menu = QMenu(self)
        for btn in (self.up_btn, self.down_btn, self.dup, self.del_step):
            act = menu.addAction(btn.text(), btn.click)
            act.setEnabled(btn.isEnabled())
        menu.addSeparator()
        menu.addAction("Set All Timings…", self._set_all)
        menu.exec(self.steps.viewport().mapToGlobal(pos))

    def _set_all(self) -> None:
        from dudecmd.ui.timings import SetAllDialog

        if self.seq is None or not self.seq.steps:
            return
        st = self._current_step()
        actions = [s for s in self.seq.steps if s.type == ACTION_STEP]
        waits = [s for s in self.seq.steps if s.type == WAIT_STEP]
        start = st if st is not None and st.type == ACTION_STEP else (actions or [None])[0]
        dlg = SetAllDialog(
            self,
            hold=(start.hold_ms or 0) if start else 0,
            pause=start.delay_after_ms if start else self._pref("after_press_ms"),
            wait=waits[0].wait_ms if waits else None,  # no Wait steps: nothing to set
        )
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.timings().apply(self.seq.steps):
            self._save()

    def _add_sequences(self) -> None:
        """Copy other sequences' steps in, in the order picked. A copy, not a link: change
        the original later and this one stays as it is."""
        from dudecmd.ui.sequence_chooser import SequenceChooser

        others = [s for s in self.service.commands.sequences if s is not self.seq and s.steps]
        if not others:
            return
        dlg = SequenceChooser(
            self,
            "Add Sequence",
            f"{ADD_SEQUENCE_TIP} Their steps are copied in and added in the order selected.",
            [s.name for s in others],
            "Add",
            checked=set(),
            details=[_seq_detail(s) for s in others],
            ordered=True,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            steps = [copy.deepcopy(st) for i in dlg.chosen() for st in others[i].steps]
            self._insert(steps, defaults=False)  # copies keep their timings

    def _add_message(self) -> None:
        dlg = MessageDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._insert([dlg.step()])

    def _edit_message(self) -> None:
        st = self._current_step()
        if st is None or st.type != MESSAGE_STEP:
            return
        dlg = MessageDialog(self, st)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            dlg.apply_to(st)
            self._save()

    def _step_double_clicked(self, it) -> None:
        st = it.data(ROLE)
        if st is not None and st.type == MESSAGE_STEP:
            self._edit_message()

    def _mouse_info(self, st: SequenceStep) -> None:
        from dudecmd.sequences.mouse import describe

        how = (
            " Holds the left button, moves along X, then along Y, and lets go."
            if st.type != CLICK_STEP
            else ""
        )
        self.mouse_info.setText(
            f"{describe(st)}.{how} It goes to the same spot every time, so keep the game's "
            "window and resolution the same. Change the numbers, or record again, to put it "
            "somewhere new."
        )

    def _caption_changed(self, text: str) -> None:
        st = self._current_step()
        if self._loading or st is None or st.type not in MOUSE_STEPS:
            return
        st.caption = clean_caption(text)
        self._save(refill=False)
        self._mouse_info(st)
        it = self.steps.currentItem()
        if it is not None:
            it.setText(step_text(None, st, self.steps.currentRow() + 1, ""))

    def _mouse_changed(self, *_args) -> None:
        st = self._current_step()
        if self._loading or st is None or st.type not in MOUSE_STEPS:
            return
        st.x, st.y, st.x2, st.y2 = (s.value() for s in self.mouse_spins)
        if st.type == CLICK_STEP:
            st.x2 = st.y2 = 0
        self._save(refill=False)  # refilling would move the cursor while you type
        self._mouse_info(st)
        it = self.steps.currentItem()
        if it is not None:
            it.setText(step_text(None, st, self.steps.currentRow() + 1, ""))

    def _show_color(self, color: str) -> None:
        i = self.msg_color.findData(color)
        if i < 0:  # a custom color: show it as its own entry before "Custom…"
            for j in range(self.msg_color.count() - 1, -1, -1):
                if str(self.msg_color.itemData(j)).startswith("#") and (
                    self.msg_color.itemData(j) not in MESSAGE_COLORS
                ):
                    self.msg_color.removeItem(j)
            i = self.msg_color.count() - 1
            self.msg_color.insertItem(i, color.upper(), color)
            self.msg_color.setItemIcon(i, swatch(color))
        self.msg_color.setCurrentIndex(i)

    def _color_picked(self, index: int) -> None:
        st = self._current_step()
        if st is None or st.type != MESSAGE_STEP:
            return
        color = self.msg_color.itemData(index)
        if color == "custom":
            from PySide6.QtWidgets import QColorDialog

            c = QColorDialog.getColor(QColor(st.color or "#FFFFFF"), self, "Message Color")
            if not c.isValid():
                self._show_color(st.color)
                return
            color = c.name().upper()
            self._show_color(color)
        st.color = color
        self._save()

    def _message_changed(self, *_args) -> None:
        st = self._current_step()
        if self._loading or st is None or st.type != MESSAGE_STEP:
            return
        st.message = self.msg_text.text().strip()[:MAX_MESSAGE_LEN]
        st.icon = self.msg_icon.currentData() or ""
        st.overlay = self.msg_where.currentData() or MAIN_OVERLAY
        self._save(refill=False)  # refilling would move the cursor while you type
        it = self.steps.currentItem()
        if it is not None:
            it.setText(step_text(None, st, self.steps.currentRow() + 1, ""))

    def _type_warning(self, st: SequenceStep) -> None:
        from dudecmd.sequences.type_text import untypable

        self.text_off.setStyleSheet("")
        bad = untypable(st.text)
        shown = html.escape(" ".join(bad))
        self.text_off.setText(f"Can't type {shown} with your keyboard." if bad else "")
        self.text_off.setVisible(bool(bad))

    def _add_text_step(self, kind: str) -> None:
        """Ask for the text in a pop-up, then add the step with it."""
        from dudecmd.ui.text_dialog import TextStepDialog

        dlg = TextStepDialog(kind, self, ocr_on=self.service.ocr_on())
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._insert([dlg.step()])

    def _text_changed(self, *_args) -> None:
        st = self._current_step()
        if self._loading or st is None or st.type not in (*TEXT_STEPS, TYPE_STEP):
            return
        if st.type == TYPE_STEP:  # typed as written, spaces and all
            st.text = self.text_find.text()[:MAX_TYPE_LEN]
            self._type_warning(st)
            self._save(refill=False)
            it = self.steps.currentItem()
            if it is not None:
                it.setText(step_text(None, st, self.steps.currentRow() + 1, ""))
            return
        st.text = " ".join(self.text_find.text().split())[:MAX_TEXT_LEN]
        st.wait_ms = self.text_wait.value() * 1000
        self._save(refill=False)  # refilling would move the cursor while you type
        it = self.steps.currentItem()
        if it is not None:
            it.setText(step_text(None, st, self.steps.currentRow() + 1, ""))

    def _pick_key(self, title: str) -> str | None:
        """Ask for a key to press: the bind_choice of a Key Press step, or None."""
        from dudecmd.pipeline import key_choice
        from dudecmd.ui.widgets.triggers import TriggerDialog

        dlg = TriggerDialog(self, title=title, what="Press the key to add.", keys_only=True)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_text:
            return None
        *mods, token = dlg.result_text.split("+")
        return key_choice(token, mods)

    def _add_key(self) -> None:
        choice = self._pick_key("Add Key Press")
        if choice:
            self._insert([SequenceStep(ACTION_STEP, GENERIC, choice)])

    def _change_key(self) -> None:
        st = self._current_step()
        if st is None or st.action_id != GENERIC:
            return
        choice = self._pick_key("Change Key")
        if choice:
            st.bind_choice = choice
            self._save()

    def _press_how_changed(self) -> None:
        st = self._current_step()
        if self._loading or st is None or st.type != ACTION_STEP:
            return
        st.held = self.press_how.currentData() or ""
        self._save()

    def _add_mouse_step(self, kind: str) -> None:
        """A click or slide at the middle of the main screen: change the numbers to put it
        where it goes, or record one instead."""
        from PySide6.QtGui import QGuiApplication

        c = QGuiApplication.primaryScreen().geometry().center()
        step = SequenceStep(kind, x=c.x(), y=c.y(), delay_after_ms=max(MIN_MOUSE_GAP_MS, 500))
        if kind == SLIDE_STEP:
            step.x2, step.y2 = c.x() + 200, c.y()
        self._insert([step], defaults=False)

    def _add_wait(self) -> None:
        self._insert([SequenceStep(WAIT_STEP, wait_ms=self._pref("wait_ms"))])

    def _duplicate(self) -> None:
        st = self._current_step()
        if st is not None:
            self._insert([copy.deepcopy(st)], defaults=False)  # a copy keeps its timings

    def _remove_step(self) -> None:
        st = self._current_step()
        if st is None:
            return
        self.seq.steps = [s for s in self.seq.steps if s is not st]
        self._save()

    def _reordered(self) -> None:
        self.seq.steps = self.steps.steps()
        self._save()

    def _bind_changed(self) -> None:
        st = self._current_step()
        if self._loading or st is None or st.action_id == GENERIC:  # its key is its bind
            return
        data = self.bind_pick.currentData()
        st.bind_choice = None if self.bind_pick.currentIndex() == 0 else data
        self._save()

    def _hold_changed(self, v: int) -> None:
        st = self._current_step()
        if self._loading or st is None:
            return
        # At your default, store nothing: it follows your Preferences (and the game).
        st.hold_ms = None if v == self._hold_default or v == 0 else v
        self._save()

    def _delay_changed(self, v: int) -> None:
        st = self._current_step()
        if self._loading or st is None:
            return
        st.delay_after_ms = v
        self._save()

    def _wait_changed(self, v: int) -> None:
        st = self._current_step()
        if self._loading or st is None:
            return
        st.wait_ms = v
        self._save()

    def _step_on_changed(self, on: bool) -> None:
        st = self._current_step()
        if self._loading or st is None:
            return
        st.enabled = on
        self._save()

    def _delete(self) -> None:
        if self.seq is None:
            return
        n = len(self.seq.steps)
        steps = "" if not n else (" and its step" if n == 1 else f" and its {n} steps")
        if not confirm(
            self,
            "Delete Sequence",
            f"Delete “{self.seq.name}”{steps}? This can't be undone.",
            "Delete",
            danger=True,
        ):
            return
        self.service.commands.remove_sequence(self.seq.id)
        self.service.commands_changed()
        self.show_sequence(None)
        self.changed.emit()


def _seq_detail(seq: Sequence) -> str:
    """A short line under a sequence's name in the export list, and what search matches."""
    phrases = ", ".join(seq.phrases) or "no commands"
    n = len(seq.steps)
    return f"{phrases} · {n} step{'s' if n != 1 else ''}"


LIST_WIDTH = 300  # the sequence list opens this wide
PHRASES_ROLE = Qt.ItemDataRole.UserRole + 50
STEPS_ROLE = Qt.ItemDataRole.UserRole + 51
ON_ROLE = Qt.ItemDataRole.UserRole + 52
KIND_ROLE = Qt.ItemDataRole.UserRole + 53  # "group" on a group's heading
FOLDED_ROLE = Qt.ItemDataRole.UserRole + 54  # a heading whose group is folded away
NEEDS_OCR_ROLE = Qt.ItemDataRole.UserRole + 55  # has text steps, and OCR is off
IN_ROLE = Qt.ItemDataRole.UserRole + 56  # a sequence row: the folder it's in ("" for none)
NO_GROUP = "No Folder"
END = "end"  # KIND_ROLE of the row that closes a folder: its panel's bottom edge
INSET = 8  # a folder's panel, in from each side of the list
INDENT = 8  # a sequence in a folder, in from the panel's edge
HEAD_LEFT = INSET + metrics.PAD + 6  # a folder heading's [−]/[+] box, clear of its grip
ABOVE, BELOW = 6, 6  # room above a folder's panel and below it
EMPTY_FOLDER = "Empty. Drag sequences here."


def is_heading(it) -> bool:
    return it is not None and it.data(0, KIND_ROLE) == "group"


def is_end(it) -> bool:
    return it is not None and it.data(0, KIND_ROLE) == END


def is_sequence(it) -> bool:
    return it is not None and it.data(0, KIND_ROLE) not in ("group", END)


def body_rect(r: QRect, inside: bool) -> QRect:
    """Where a sequence row's own content goes: the whole row, or inside its folder's
    panel."""
    return r.adjusted(INSET + INDENT, 0, -INSET, 0) if inside else QRect(r)


def item_body(view, it) -> QRect:
    return body_rect(view.visualItemRect(it), bool(it.data(0, IN_ROLE)))


def panel_inside(view, r: QRect) -> QRect:
    """Row r's part of a folder's panel, inside its edges (each edge is one pixel, at
    INSET in from the list's sides)."""
    w = view.viewport().width()
    return QRect(INSET + 1, r.top(), w - 2 * INSET - 2, r.height())


def paint_panel(p: QPainter, view, r: QRect, part: str, fill: str = "surface") -> None:
    """The part of a folder's panel in row r: "top" (rounded, under the heading),
    "middle" (its sides), or "bottom" (rounded)."""
    w = view.viewport().width()
    left, right, big = INSET + 0.5, w - INSET - 0.5, 10_000.0
    if part == "top":
        card = QRectF(left, r.top() + ABOVE + 0.5, right - left, big)
    elif part == "bottom":
        card = QRectF(left, r.bottom() - BELOW - big + 0.5, right - left, big)
    else:
        card = QRectF(left, r.top() - big, right - left, 3 * big)
    from PySide6.QtGui import QPainterPath

    path = QPainterPath()
    path.addRoundedRect(card, 8, 8)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setClipRect(QRect(0, r.top(), w, r.height()))
    p.fillPath(path, QColor(PALETTE[fill]))
    p.setPen(QPen(QColor(PALETTE["border"]), 1))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)
    p.restore()


class SequenceRow(QStyledItemDelegate):
    """A sequence in the list: a grip to drag it by, its name in the title font, how many
    steps, an on/off switch, and its commands underneath."""

    SW_W, SW_H = 30, 18
    GRIP_W = 13  # the strip on the left you drag a sequence by
    NUDGE = 3  # the grip and the name sit this far in from the row's left edge
    TEXT_GAP = 2  # and the name this much more, clear of the grip

    @classmethod
    def grip_rect(cls, r) -> QRect:
        return QRect(r.left() + cls.NUDGE, r.top(), cls.GRIP_W, r.height())

    @staticmethod
    def paint_grip(p: QPainter, r: QRect, level: int) -> None:
        """Three short bars, like a handle: "you can drag this". level 0 resting, 1 the row
        is under the mouse or picked, 2 the grip itself is."""
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        key = ("faint", "muted", "accent_light")[level]
        pen = QPen(QColor(PALETTE.get(key, PALETTE["muted"])), 1.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        cx, cy = r.left() + 7.5, r.center().y() + 0.5
        for dy in (-4, 0, 4):
            p.drawLine(QPointF(cx - 3.5, cy + dy), QPointF(cx + 3.5, cy + dy))
        p.restore()

    @staticmethod
    def paint_slot(p: QPainter, r: QRect) -> None:
        """Where the row being dragged will land: an empty, dashed spot."""
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(r, QColor(PALETTE["surface"]))
        pen = QPen(QColor(PALETTE["accent_light"]), 1, Qt.PenStyle.DashLine)
        p.setPen(pen)
        tint = QColor(PALETTE["accent"])  # accent_tint is CSS rgba(), not a QColor
        tint.setAlphaF(0.16)
        p.setBrush(tint)
        p.drawRoundedRect(QRectF(r).adjusted(6.5, 4.5, -6.5, -4.5), 4, 4)
        p.restore()

    @classmethod
    def switch_rect(cls, r) -> QRect:
        return QRect(r.right() - metrics.PAD - cls.SW_W + 1, r.top() + 11, cls.SW_W, cls.SW_H)

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        fm = QFontMetrics(option.font)
        if index.data(KIND_ROLE) == "group":
            return QSize(200, ABOVE + max(metrics.GROUP, fm.height() + 12))
        if index.data(KIND_ROLE) == END:
            # An empty folder has room for a whole sequence, so it's clear one fits.
            empty = not index.data(COUNT_ROLE)
            return QSize(200, BELOW + (self.row_height(fm) + 8 if empty else 6))
        return QSize(200, self.row_height(fm))

    @staticmethod
    def row_height(fm: QFontMetrics) -> int:
        return max(52, 11 + 18 + 4 + fm.height() + 11)

    def createEditor(self, parent, option, index):  # noqa: N802
        """Renaming a group: a text box over its heading."""
        editor = super().createEditor(parent, option, index)
        if isinstance(editor, QLineEdit):
            editor.setMaxLength(MAX_GROUP_NAME)
        return editor

    def updateEditorGeometry(self, editor, option, index) -> None:  # noqa: N802
        r = option.rect.adjusted(0, ABOVE, 0, 0)
        x = HEAD_LEFT + metrics.FOLD + 6
        w = max(120, r.width() - x - INSET - metrics.PAD - 24)
        editor.setGeometry(QRect(x, r.top() + 3, w, r.height() - 6))

    def paint(self, p: QPainter, option, index) -> None:
        from dudecmd.ui.widgets.groups import title_font
        from dudecmd.ui.widgets.rows import _plain_background

        view = option.widget
        inside = bool(index.data(IN_ROLE))
        if getattr(view, "_dragging", None) is not None and index.row() == view._slot:
            if inside:
                paint_panel(p, view, option.rect, "middle")
            self.paint_slot(p, body_rect(option.rect, inside).adjusted(-INDENT // 2, 0, 0, 0))
            return
        if index.data(KIND_ROLE) == END:
            paint_panel(p, view, option.rect, "bottom")
            if not index.data(COUNT_ROLE):
                # A dashed spot the size of a sequence row: where a dragged one goes.
                spot = QRectF(option.rect.adjusted(INSET + INDENT, 0, -INSET - INDENT, -BELOW))
                spot = spot.adjusted(0.5, 0.5, -0.5, -8.5)
                p.save()
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                p.setPen(QPen(QColor(PALETTE["border"]), 1, Qt.PenStyle.DashLine))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(spot, 4, 4)
                p.setFont(option.font)
                p.setPen(QColor(PALETTE["muted"]))
                p.drawText(spot, int(Qt.AlignmentFlag.AlignCenter), EMPTY_FOLDER)
                p.restore()
            return
        if index.data(KIND_ROLE) == "group":
            item = view.itemFromIndex(index)
            # lit while a sequence is held over it, waiting to open it
            hover = bool(option.state & QStyle.StateFlag.State_MouseOver) or item is view._waiting
            r = option.rect
            paint_panel(p, view, r, "top", "raised")
            w = view.viewport().width()
            head = QRect(INSET + 1, r.top() + ABOVE + 1, w - 2 * INSET - 2, r.height() - ABOVE - 1)
            paint_group(
                p,
                head,
                index.data() or "",
                index.data(COUNT_ROLE),
                view.is_folded(item),
                hover,
                option.font,
                fill=False,
                left=HEAD_LEFT,
            )
            if view._draggable:
                level = 2 if hover and view.grip_hover else 1 if hover else 0
                self.paint_grip(p, self.grip_rect(head), level)
            return
        # The row's tint (picked, or under the mouse) stays inside its folder's edges. The
        # list's stylesheet turns off Qt's own hover band, which ran across the whole row.
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if inside:
            paint_panel(p, view, option.rect, "middle")
            tint = panel_inside(view, option.rect)
        else:
            tint = QRect(option.rect)
        p.save()
        p.setClipRect(tint)
        if selected:
            _plain_background(self, p, option, index)
        elif hovered:
            p.fillRect(tint, QColor(PALETTE["raised"]))
        p.restore()
        r = body_rect(option.rect, inside)
        on = bool(index.data(ON_ROLE))
        faint = QColor(PALETTE.get("faint", PALETTE["muted"]))
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        line = r.adjusted(-INDENT + 1, 0, -1, 0) if inside else r
        p.fillRect(QRect(line.left(), r.bottom(), line.width(), 1), QColor(PALETTE["hairline"]))
        sw = self.switch_rect(r)
        steps = index.data(STEPS_ROLE) or 0
        small = QFont(option.font)
        small.setPointSizeF(max(7.0, option.font.pointSizeF() - 1))
        sfm = QFontMetrics(small)
        count = f"{steps} step" + ("" if steps == 1 else "s")
        needs_ocr = bool(index.data(NEEDS_OCR_ROLE)) and on
        line1 = QRect(r.left() + metrics.PAD + self.NUDGE + self.TEXT_GAP, sw.top(), 0, sw.height())
        tf = title_font(option.font)
        tf.setPointSizeF(option.font.pointSizeF() + 1)
        tf.setWeight(QFont.Weight.DemiBold)
        # The name keeps room for a few letters: in a narrow list (or with larger text) the
        # note on the right gets shorter first, down to just "OCR".
        keep = QFontMetrics(tf).horizontalAdvance("Hornet")
        tries = [f"Requires OCR · {count}", "Requires OCR", "OCR"] if needs_ocr else [count]
        for steps_text in tries:
            steps_w = sfm.horizontalAdvance(steps_text)
            if sw.left() - 10 - steps_w - 10 - line1.left() >= keep:
                break
        p.setFont(small)
        p.setPen(QColor(PALETTE["error" if needs_ocr else "muted"]))
        p.drawText(
            QRect(sw.left() - 10 - steps_w, line1.top(), steps_w, line1.height()),
            Qt.AlignmentFlag.AlignVCenter,
            steps_text,
        )
        p.setFont(tf)
        p.setPen(QColor("#FFFFFF" if selected else PALETTE["text"]) if on else faint)
        name_w = sw.left() - 10 - steps_w - 10 - line1.left()
        name = QFontMetrics(tf).elidedText(index.data() or "", Qt.TextElideMode.ElideRight, name_w)
        p.drawText(
            QRect(line1.left(), line1.top() - 2, name_w, line1.height() + 4),
            Qt.AlignmentFlag.AlignVCenter,
            name,
        )
        phrases = index.data(PHRASES_ROLE) or "No commands yet"
        p.setFont(small)
        p.setPen(QColor(PALETTE["muted"]) if on else faint)
        line2 = QRect(
            line1.left(), sw.bottom() + 5, r.right() - metrics.PAD - line1.left(), sfm.height()
        )
        p.drawText(
            line2,
            Qt.AlignmentFlag.AlignVCenter,
            sfm.elidedText(phrases, Qt.TextElideMode.ElideRight, line2.width()),
        )
        # the switch, drawn like Switch
        track = QRectF(sw).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QColor(PALETTE["accent"] if on else PALETTE["field_border"]))
        p.setBrush(QColor(PALETTE["accent"] if on else PALETTE["raised"]))
        p.drawRoundedRect(track, track.height() / 2, track.height() / 2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF" if on else PALETTE["muted"]))
        d = 10
        x = track.right() - 4 - d if on else track.left() + 4
        p.drawEllipse(QRectF(x, track.center().y() - d / 2, d, d))
        p.restore()
        if getattr(view, "_draggable", False):
            hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
            level = 2 if hover and view.grip_hover else 1 if hover or selected else 0
            self.paint_grip(p, self.grip_rect(r), level)
        # No bar on the left edge when picked: the tint says it, and the bar sat on the grip.


class _Ghost(QWidget):
    """The row being dragged, lifted off the list with a soft shadow. It follows the mouse
    and lets every click through."""

    M = 6  # room around the row for the shadow

    def __init__(self, pix: QPixmap, parent: QWidget) -> None:
        super().__init__(parent)
        self.pix = pix
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        dpr = pix.devicePixelRatio() or 1.0
        self.row = QRectF(self.M, self.M, pix.width() / dpr, pix.height() / dpr)
        self.resize(round(self.row.width()) + 2 * self.M, round(self.row.height()) + 2 * self.M)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        shadow = QColor(0, 0, 0, 14)
        for i in range(self.M, 0, -1):  # darker toward the row
            p.setBrush(shadow)
            p.drawRoundedRect(self.row.adjusted(-i, -i + 2, i, i + 2), 3 + i, 3 + i)
        p.fillRect(self.row, QColor(PALETTE["surface"]))  # the grab has no background
        p.drawPixmap(self.row.topLeft(), self.pix)
        p.setPen(QPen(QColor(PALETTE["accent_light"]), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(self.row.adjusted(0.5, 0.5, -0.5, -0.5))
        p.end()


class SequenceList(QTreeWidget):
    """The sequences, in your order, with any folders you've made among them. A folder is a
    panel: its heading, its sequences, and a row for its bottom edge. Drag a sequence by
    its grip to move it anywhere: let go above a folder's bottom edge and it goes in,
    below it and it stays out. Drag a heading by its grip to move the whole folder to any
    spot that isn't inside another folder. A click on a heading folds it, and the heading of
    the group you're scrolling through stays pinned to the top. Ctrl or Shift and click
    picks several. Pressing and dragging anywhere else never selects a run of rows.

    The drag is our own: the row lifts off and follows the mouse, the others slide out of
    its way, and a dashed spot shows where it will land. Esc puts it back. (Qt's drag and
    drop runs the system's drag loop and repainted the whole list on every move, which
    stuttered.)"""

    # [(sequence id, folder)] in their new order, the top level (see CommandSet.top_level),
    # and the sequence dragged ("" for a folder)
    moved = Signal(list, list, str)
    folded = Signal(str, bool)  # group, folded

    EDGE = 24  # near the top or bottom edge while dragging: the list scrolls
    OPEN_MS = 1500  # a sequence held over a folded heading this long opens the group

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.grip_hover = False
        self.searching = False  # set by the page: matches show, folded or not
        self._draggable = False  # cached: can_drag() for the rows painted right now
        self._dragging: QTreeWidgetItem | None = None
        self._slot = -1  # the row the dragged one sits in right now
        self._ghost: _Ghost | None = None
        self._grab_dy = 0  # where on the row it was picked up
        self._from = -1  # where it started, for Esc
        self._mouse_y = 0
        self._tucked: list[QTreeWidgetItem] = []  # a dragged group's rows, out of the way
        self._pinned: QTreeWidgetItem | None = None
        self._pin_rect = QRect()
        self._pin_hover = False
        self._waiting: QTreeWidgetItem | None = None  # the folded heading held over
        self._open = QTimer(self)
        self._open.setSingleShot(True)
        self._open.setInterval(self.OPEN_MS)
        self._open.timeout.connect(self._open_waiting)
        self._scroll = QTimer(self)
        self._scroll.setInterval(16)
        self._scroll.timeout.connect(self._edge_scroll)

    def items(self) -> list[QTreeWidgetItem]:
        return [self.topLevelItem(i) for i in range(self.topLevelItemCount())]

    def can_drag(self) -> bool:
        """Not while searching: with rows hidden, "between these two" isn't clear."""
        return not self.searching and self.topLevelItemCount() > 1

    def add(self, it: QTreeWidgetItem) -> None:
        self.addTopLevelItem(it)

    def heading_of(self, it: QTreeWidgetItem) -> QTreeWidgetItem | None:
        """The heading of the folder a row is in (a heading is its own), or None."""
        if it is None or (is_sequence(it) and not it.data(0, IN_ROLE)):
            return None
        i = self.indexOfTopLevelItem(it)
        while i >= 0:
            entry = self.topLevelItem(i)
            if is_heading(entry):
                return entry
            i -= 1
        return None

    def members(self, head: QTreeWidgetItem) -> list[QTreeWidgetItem]:
        """A folder's sequence rows (not its bottom edge)."""
        out = []
        for i in range(self.indexOfTopLevelItem(head) + 1, self.topLevelItemCount()):
            entry = self.topLevelItem(i)
            if not is_sequence(entry):
                break
            out.append(entry)
        return out

    def end_of(self, head: QTreeWidgetItem) -> QTreeWidgetItem | None:
        for i in range(self.indexOfTopLevelItem(head) + 1, self.topLevelItemCount()):
            entry = self.topLevelItem(i)
            if not is_sequence(entry):
                return entry if is_end(entry) else None
        return None

    def is_folded(self, head: QTreeWidgetItem) -> bool:
        return bool(head.data(0, FOLDED_ROLE)) and not self.searching

    def toggle(self, head: QTreeWidgetItem) -> None:
        """Fold a group away, or open it again. Not while searching: then every group
        with a match is open."""
        if self.searching or not is_heading(head):
            return
        fold = not head.data(0, FOLDED_ROLE)
        head.setData(0, FOLDED_ROLE, fold)
        for entry in self.members(head):
            entry.setHidden(fold)
        if not fold and self.visualItemRect(head).top() < 0:
            self.scrollToItem(head, QTreeWidget.ScrollHint.PositionAtTop)
        self.folded.emit(head.data(0, ROLE), fold)
        self.viewport().update()

    def order_by_group(self) -> list[tuple[str, str]]:
        """(sequence id, folder) for every sequence row, in list order."""
        return [(e.data(0, ROLE), e.data(0, IN_ROLE) or "") for e in self.items() if is_sequence(e)]

    def layout(self) -> list[tuple[str, str]]:
        """The top level, in list order: ("g", folder) and ("s", id) of loose sequences."""
        out = []
        for e in self.items():
            if is_heading(e):
                out.append(("g", e.data(0, ROLE)))
            elif is_sequence(e) and not e.data(0, IN_ROLE):
                out.append(("s", e.data(0, ROLE)))
        return out

    def paintEvent(self, event) -> None:  # noqa: N802
        self._draggable = self.can_drag()  # once per paint, not once per row
        super().paintEvent(event)
        self._paint_pinned()

    # -- the pinned heading --
    def _top_heading(self) -> QTreeWidgetItem | None:
        """The heading of the group the top of the list is in, when that heading has
        scrolled out of sight."""
        top = self.itemAt(QPoint(4, 1))
        head = self.heading_of(top) if top is not None else None
        if head is None or self.visualItemRect(head).top() >= 0:
            return None
        return head

    def _paint_pinned(self) -> None:
        head = self._top_heading() if self._dragging is None else None
        self._pinned = head
        if head is None:
            self._pin_rect = QRect()
            return
        h = self.visualItemRect(head).height()
        top = 0
        below = self.itemAt(QPoint(4, h + 1))  # the next heading pushes it up as it arrives
        if is_heading(below) and below is not head:
            top = min(0, self.visualItemRect(below).top() - h)
        w = self.viewport().width()
        self._pin_rect = QRect(0, top, w, h)
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self._pin_rect, QColor(PALETTE["background"]))
        card = QRectF(INSET + 0.5, top + 0.5, w - 2 * INSET - 1, h - 1)
        p.setPen(QPen(QColor(PALETTE["border"]), 1))
        p.setBrush(QColor(PALETTE["raised"]))
        p.drawRoundedRect(card, 8, 8)
        paint_group(
            p,
            card.toRect().adjusted(1, 1, -1, -1),
            head.text(0),
            head.data(0, COUNT_ROLE),
            self.is_folded(head),
            self._pin_hover,
            self.font(),
            left=HEAD_LEFT,
            fill=False,
        )
        p.end()

    def scrollContentsBy(self, dx: int, dy: int) -> None:  # noqa: N802
        from dudecmd.ui.widgets.groups import repaint_pinned

        super().scrollContentsBy(dx, dy)
        repaint_pinned(self, max(self._pin_rect.height(), self.sizeHintForRow(0), metrics.GROUP))

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self._pin_hover:
            self._pin_hover = False
            self.viewport().update(self._pin_rect)
        super().leaveEvent(event)

    # -- mouse and keys --
    def grip_of(self, it: QTreeWidgetItem) -> QRect:
        """Where a row's grip is (an empty rect for a folder's bottom edge)."""
        r = self.visualItemRect(it)
        if is_heading(it):
            return SequenceRow.grip_rect(
                QRect(INSET + 1, r.top() + ABOVE, r.width(), r.height() - ABOVE)
            )
        if is_sequence(it):
            return SequenceRow.grip_rect(item_body(self, it))
        return QRect()

    def _on_grip(self, pos) -> QTreeWidgetItem | None:
        it = self.itemAt(pos)
        if it is not None and self.can_drag() and not self._pin_rect.contains(pos):
            if self.grip_of(it).contains(pos):
                return it
        return None

    def mousePressEvent(self, event) -> None:  # noqa: N802
        pos = event.position().toPoint()
        left = event.button() == Qt.MouseButton.LeftButton
        if left and self._pinned is not None and self._pin_rect.contains(pos):
            self.toggle(self._pinned)
            event.accept()
            return
        it = self._on_grip(pos) if left else None
        if it is not None:
            self._pick_up(it, pos)
            event.accept()
            return
        it = self.itemAt(pos)
        if left and is_heading(it):
            self.toggle(it)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        """Double-click a heading to rename its group."""
        it = self.itemAt(event.position().toPoint())
        if is_heading(it) and event.button() == Qt.MouseButton.LeftButton:
            if not self._pin_rect.contains(event.position().toPoint()):
                self.toggle(it)  # the first click folded it: put that back
                self.editItem(it, 0)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if self._dragging is not None:
            if event.key() == Qt.Key.Key_Escape:
                self._place(self._dragging, self._from)  # back where it was
                self._put_down()
            event.accept()
            return
        it = self.currentItem()
        if is_heading(it):
            key = event.key()
            if key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.toggle(it)
                event.accept()
                return
            if key == Qt.Key.Key_F2:
                self.editItem(it, 0)
                event.accept()
                return
        super().keyPressEvent(event)

    # -- dragging --
    def _pick_up(self, it: QTreeWidgetItem, pos) -> None:
        heading = is_heading(it)
        if not heading:
            self.setCurrentItem(it)
        rect = self.visualItemRect(it)
        rect.setLeft(0)
        rect.setRight(self.viewport().width() - 1)
        pix = self.viewport().grab(rect)  # the row as it looks now, picked
        self._dragging = it
        self._tucked = []
        if heading:  # a folder moves as one: its rows step aside until it's put down
            end = self.end_of(it)
            self._tucked = [r for r in [*self.members(it), end] if r and not r.isHidden()]
            for r in self._tucked:
                r.setHidden(True)
        self._slot = self._from = self.indexOfTopLevelItem(it)
        self._grab_dy = pos.y() - rect.top()
        self._ghost = _Ghost(pix, self.viewport())
        self._ghost.show()
        self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
        self._follow(pos.y())
        self.viewport().update()

    def _spot(self, item: QTreeWidgetItem, top: int) -> int:
        """Where the dragged row would go with its top edge at `top`: the gap between
        two shown rows nearest to it. A folder can go in any gap that isn't inside
        another folder. Rows of a folded folder are passed over, so a sequence let go
        between a folded heading and its bottom edge joins the end of that folder."""
        rows = self.items()
        order = [r for r in rows if r is not item]
        shown = [r for r in order if not r.isHidden()]
        first = next((r for r in rows if not r.isHidden()), item)
        y = self.visualItemRect(first).top()
        heading = is_heading(item)
        best, best_d = len(shown), None
        for k in range(len(shown) + 1):
            prev = shown[k - 1] if k else None
            outside = (
                prev is None or is_end(prev) or (is_sequence(prev) and not prev.data(0, IN_ROLE))
            )
            if not heading or outside:
                d = abs(top - y)
                if best_d is None or d < best_d:
                    best, best_d = k, d
            if k < len(shown):
                y += self.visualItemRect(shown[k]).height()
        return order.index(shown[best]) if best < len(shown) else len(order)

    def _follow(self, y: int) -> None:
        """Move the lifted row to the mouse, and its spot to wherever it's over now."""
        self._mouse_y = y
        g, item = self._ghost, self._dragging
        if g is None or item is None:
            return
        h = max(1, self.visualItemRect(item).height())
        top = max(0, min(y - self._grab_dy, self.viewport().height() - h))
        g.move(-g.M, top - g.M)
        self._wait_on(item, y)
        at = self._spot(item, top)
        if at != self._slot:
            self._place(item, at)
        near = y < self.EDGE or y > self.viewport().height() - self.EDGE
        if near and not self._scroll.isActive():
            self._scroll.start()
        elif not near:
            self._scroll.stop()

    def _place(self, item: QTreeWidgetItem, at: int) -> None:
        """Move the dragged row's spot; the rows between slide over by one."""
        old = self.indexOfTopLevelItem(item)
        self.blockSignals(True)  # still the same sequence picked: the editor stays put
        self.takeTopLevelItem(old)
        self.insertTopLevelItem(at, item)
        self._slot = at
        if is_sequence(item):  # in the folder it's now in, if any
            before = self.topLevelItem(at - 1) if at > 0 else None
            if is_heading(before):
                item.setData(0, IN_ROLE, before.data(0, ROLE))
            elif is_sequence(before):
                item.setData(0, IN_ROLE, before.data(0, IN_ROLE) or "")
            else:
                item.setData(0, IN_ROLE, "")
            auto = self.hasAutoScroll()
            self.setAutoScroll(False)  # don't jump the list to the row
            self.setCurrentItem(item)
            self.setAutoScroll(auto)
        self.blockSignals(False)
        self.viewport().update()

    def _edge_scroll(self) -> None:
        if self._dragging is None:
            self._scroll.stop()
            return
        bar = self.verticalScrollBar()
        step = -6 if self._mouse_y < self.EDGE else 6
        before = bar.value()
        bar.setValue(before + step)
        if bar.value() == before:
            self._scroll.stop()
            return
        self._follow(self._mouse_y)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        pos = event.position().toPoint()
        if self._dragging is not None:
            self._follow(pos.y())
            return
        hover = self._pinned is not None and self._pin_rect.contains(pos)
        if hover != self._pin_hover:
            self._pin_hover = hover
            self.viewport().update(self._pin_rect)
        if event.buttons() & Qt.MouseButton.LeftButton:
            return  # pressing and dragging doesn't select a run of rows
        on = self._on_grip(pos) is not None
        if on != self.grip_hover:
            self.grip_hover = on
            if on:
                self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.viewport().unsetCursor()
            it = self.itemAt(pos)
            if it is not None:
                self.viewport().update(self.visualItemRect(it))
        super().mouseMoveEvent(event)

    def _wait_on(self, item: QTreeWidgetItem, y: int) -> None:
        """A sequence held over a folded heading: light it up, and open the group if it
        stays there for OPEN_MS."""
        under = self.itemAt(QPoint(metrics.PAD, y))
        if is_heading(item) or not is_heading(under) or not self.is_folded(under):
            under = None
        if under is self._waiting:
            return
        old, self._waiting = self._waiting, under
        self._open.stop()
        if under is not None:
            self._open.start()
        for head in (old, under):
            if head is not None:
                self.viewport().update(self.visualItemRect(head))

    def _open_waiting(self) -> None:
        head, self._waiting = self._waiting, None
        if head is None or self._dragging is None or not self.is_folded(head):
            return
        self.toggle(head)
        self._follow(self._mouse_y)  # its rows are in the way now: find the spot again

    def _put_down(self) -> None:
        self._open.stop()
        self._waiting = None
        self._scroll.stop()
        if self._ghost is not None:
            self._ghost.hide()
            self._ghost.deleteLater()
        for r in self._tucked:
            r.setHidden(False)
        self._tucked = []
        self._ghost, self._dragging, self._slot = None, None, -1
        self.viewport().unsetCursor()
        self.grip_hover = False
        self.viewport().update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        item = self._dragging
        if item is None:
            super().mouseReleaseEvent(event)
            return
        moved = self._slot != self._from
        self._put_down()
        if not moved:
            return
        dragged = "" if is_heading(item) else item.data(0, ROLE)
        self.moved.emit(self.order_by_group(), self.layout(), dragged)


class SequencesTab(QWidget):
    show_action = Signal(str)  # open this action on the Commands page
    open_settings = Signal(str)  # open Settings on this page

    def __init__(self, service: VoiceService, bridge, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        from dudecmd.ui.widgets.dock import DockSplitter, SideDock, VerticalTab

        # Left: search, the sequences, then New / Import / Export at the foot.
        split = self.split = DockSplitter()
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(0)
        search_bar = QFrame()
        search_bar.setObjectName("paneBar")
        sbl = QHBoxLayout(search_bar)
        sbl.setContentsMargins(metrics.PAD, 10, metrics.PAD, 10)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search sequences")
        self.search.addAction(theme_icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumHeight(metrics.CTL)
        self.search.textChanged.connect(self._filter)
        sbl.addWidget(self.search)
        ll.addWidget(search_bar)
        self.list = SequenceList()
        self.list.moved.connect(self._moved)
        self.list.folded.connect(self._folded)
        self.list.itemChanged.connect(self._heading_edited)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list.setObjectName("sequenceList")
        self.list.setProperty("flat", True)
        self.list.setHeaderHidden(True)
        self.list.setColumnCount(1)
        self.list.setRootIsDecorated(False)
        self.list.setIndentation(0)
        self.list.setMouseTracking(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setItemDelegateForColumn(0, SequenceRow(self.list))
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.currentItemChanged.connect(lambda *_: self._selected())
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.list.viewport().installEventFilter(self)
        ll.addWidget(self.list, 1)
        self.empty = label(
            "You don't have any sequences yet. Click “New Sequence”, give it a "
            "command, and add the actions it should press.",
            "muted",
            wrap=True,
        )
        self.empty.setContentsMargins(metrics.PAD, metrics.PAD, metrics.PAD, metrics.PAD)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignTop)
        ll.addWidget(self.empty, 1)
        foot = QFrame()
        foot.setObjectName("paneFoot")
        foot.setMinimumHeight(52)
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(metrics.PAD, 0, metrics.PAD, 0)
        fl.setSpacing(metrics.GAP)
        self.new_btn = QPushButton("New Sequence")
        set_icon(self.new_btn, "plus")
        self.new_btn.setObjectName("primary")
        self.new_btn.clicked.connect(self.new_sequence)
        self.import_btn = QPushButton()
        set_icon(self.import_btn, "import")
        self.import_btn.setAccessibleName("Import")
        self.import_btn.setToolTip(
            "Import: add sequences from a file someone shared with you, choosing which ones "
            "to bring in."
        )
        self.import_btn.clicked.connect(lambda: self.import_sequences())
        self.export_btn = QPushButton()
        set_icon(self.export_btn, "export")
        self.export_btn.setAccessibleName("Export")
        self.export_btn.setToolTip(
            "Export: save any of your sequences to a file you can share with others."
        )
        # A lambda: clicked() passes a "checked" flag that mustn't land in `seqs`.
        self.export_btn.clicked.connect(lambda: self.export_sequences())
        self.group_btn = QPushButton()
        set_icon(self.group_btn, "folder-plus")
        self.group_btn.setAccessibleName("Create Folder")
        self.group_btn.setToolTip("Create Folder")
        self.group_btn.clicked.connect(lambda: self.new_group())
        fl.addWidget(self.new_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        fl.addStretch(1)
        for b in (self.group_btn, self.import_btn, self.export_btn):
            b.setFixedSize(metrics.CTL + 2, metrics.CTL + 2)
            fl.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
        self.new_btn.setMinimumHeight(metrics.CTL + 2)
        ll.addWidget(foot)
        ui = service.config["ui"]
        self.list_dock = SideDock(left, "Your Sequences", "left")
        self.list_dock.toggled.connect(lambda on: ui.__setitem__("sequence_list_hidden", not on))
        self.count = label("", "muted")
        self.list_dock.head.lay.insertWidget(2, self.count, 0, Qt.AlignmentFlag.AlignVCenter)
        split.add_dock(self.list_dock, LIST_WIDTH)
        self.editor = SequenceEditor(service)
        self.editor.bridge = bridge
        self.editor.reserve_full_width()  # picking something won't widen it
        self.editor.changed.connect(self.refresh)
        self.editor.regrouped.connect(lambda g: self.move_to_group([self.editor.seq], g))
        self.editor.show_action.connect(self.show_action)
        self.editor.open_settings.connect(self.open_settings)
        self.dock = SideDock(self.editor, "Sequence Editor", "right")
        self.dock.toggled.connect(lambda on: ui.__setitem__("sequence_editor_hidden", not on))
        split.add_dock(self.dock, 620)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        if ui.get("sequence_editor_hidden"):
            self.dock.set_shown(False)
        elif ui.get("sequence_list_hidden"):
            self.list_dock.set_shown(False)
        strip = VerticalTab.WIDTH
        split.setSizes(
            [LIST_WIDTH if self.list_dock.shown else strip, 900 if self.dock.shown else strip]
        )
        lay.addWidget(split, 1)
        bridge.index.connect(lambda _i: self.reload())
        self.reload()

    def reload(self) -> None:
        """New command set or new binds."""
        self.refresh()
        self._selected()

    def after_undo(self, before, after) -> None:
        """Undo or Redo changed the sequences: show the one that changed, on the same step."""
        old = {s.id: s for s in before.sequences}
        cur = self.editor.seq.id if self.editor.seq else None
        row = self.editor.steps.currentRow()
        edited = [s.id for s in after.sequences if old.get(s.id) != s]
        commands = self.service.commands
        pick = cur if cur in edited or not edited else edited[0]
        seq = commands.sequence(pick) if pick else None
        self.editor.show_sequence(seq)
        if seq is not None and pick == cur and seq.steps:
            self.editor._fill_steps(min(max(row, 0), len(seq.steps) - 1))
        self.refresh()
        if seq is not None:
            self._select(seq.id)

    def _row(self, s: Sequence) -> QTreeWidgetItem:
        it = QTreeWidgetItem([s.name])
        it.setData(0, ROLE, s.id)
        it.setData(0, PHRASES_ROLE, ", ".join(s.phrases))
        it.setData(0, STEPS_ROLE, len(s.steps))
        it.setData(0, ON_ROLE, s.enabled)
        it.setData(0, IN_ROLE, s.group)
        tip = f"{s.name}\nCommands: {', '.join(s.phrases) or 'none yet'}"
        if not self.service.ocr_on() and any(
            st.enabled and st.type in TEXT_STEPS for st in s.steps
        ):
            it.setData(0, NEEDS_OCR_ROLE, True)
            tip += f"\n{OCR_NEEDED}: it stops at its text steps until it's turned on."
        it.setToolTip(0, tip)
        return it

    def _folded_groups(self) -> set[str]:
        return set(self.service.config["ui"].get("folded_sequence_groups", []))

    def refresh(self) -> None:
        """Rebuild the list where you left it: a drop into a folder, a rename, or an
        Undo never jumps it back to the top (docs/DESIGN.md, Keep your place)."""
        with keep_scroll(self.list):
            self._refill()

    def _refill(self) -> None:
        cur = self.editor.seq.id if self.editor.seq else None
        cs = self.service.commands
        folded = self._folded_groups()
        self.list.blockSignals(True)
        self.list.clear()
        pick = None
        by_id = {s.id: s for s in cs.sequences}
        rows = []
        for kind, key in cs.top_level():
            if kind == "s":
                rows.append((by_id[key], False))
                continue
            members = [s for s in cs.sequences if s.group == key]
            head = QTreeWidgetItem([key])
            head.setData(0, ROLE, key)
            head.setData(0, KIND_ROLE, "group")
            head.setData(0, COUNT_ROLE, len(members))
            head.setData(0, FOLDED_ROLE, key in folded)
            head.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsEditable)
            rows.append((head, False))
            rows += [(s, key in folded) for s in members]
            end = QTreeWidgetItem([""])
            end.setData(0, ROLE, key)
            end.setData(0, KIND_ROLE, END)
            end.setData(0, COUNT_ROLE, len(members))
            end.setFlags(Qt.ItemFlag.NoItemFlags)
            rows.append((end, False))
        for thing, hidden in rows:
            it = thing if isinstance(thing, QTreeWidgetItem) else self._row(thing)
            self.list.add(it)
            it.setHidden(hidden)
            if is_sequence(it) and it.data(0, ROLE) == cur:
                pick = it
        self.list.blockSignals(False)
        n = len(cs.sequences)
        self.count.setText(str(n) if n else "")
        shown = bool(n or cs.sequence_groups)
        self.empty.setVisible(not shown)
        self.list.setVisible(shown)
        self._filter()
        if pick is not None:
            self.list.setCurrentItem(pick)
        elif cur is not None and cs.sequence(cur) is None:
            self.editor.show_sequence(None)
        if self.editor.seq is not None:
            self.editor._fill_groups()  # a group was made, renamed, or deleted

    def _saved(self) -> None:
        """Only the order or the groups changed: save and keep Undo, but the speech
        matcher doesn't need its phrases again (that made a drop hitch)."""
        self.service.save()
        for hook in self.service.change_hooks:
            hook()

    def _moved(self, rows: list, layout: list | None = None, dragged: str = "") -> None:
        """A sequence or folder was dragged to a new place: keep that."""
        commands = self.service.commands
        before = ([(s.id, s.group) for s in commands.sequences], commands.top_level())
        by_id = {s.id: s for s in commands.sequences}
        order = []
        for sid, group in rows:
            s = by_id.get(sid)
            if s is not None and s not in order:
                s.group = group
                order.append(s)
        order += [s for s in commands.sequences if s not in order]
        commands.sequences[:] = order
        if layout is not None:
            commands.set_layout([tuple(e) for e in layout])
        if ([(s.id, s.group) for s in order], commands.top_level()) == before:
            return
        seq = by_id.get(dragged)
        if seq is not None and seq.group:
            self._unfold(seq.group)  # let go on a folded group: show where it went
        self._saved()
        self.refresh()
        if seq is not None:
            self._select(seq.id)

    def _folded(self, group: str, folded: bool) -> None:
        """Remember which groups are folded."""
        ui = self.service.config["ui"]
        keep = [g for g in ui.get("folded_sequence_groups", []) if g != group]
        if folded:
            keep.append(group)
        ui["folded_sequence_groups"] = keep

    def _unfold(self, group: str) -> None:
        if group in self._folded_groups():
            self._folded(group, False)

    def _filter(self, *_args) -> None:
        words = self.search.text().lower().split()
        self.list.searching = bool(words)
        head, hits, ends = None, set(), []
        for it in self.list.items():
            if is_heading(it):
                head = it
                continue
            if is_end(it):
                ends.append((it, head))
                head = None
                continue
            hay = f"{it.text(0)} {it.data(0, PHRASES_ROLE)}".lower()
            match = all(w in hay for w in words)
            if words:
                it.setHidden(not match)
                if match and head is not None:
                    hits.add(id(head))
            else:
                it.setHidden(head is not None and bool(head.data(0, FOLDED_ROLE)))
        for it in self.list.items():
            if is_heading(it):
                it.setHidden(bool(words) and id(it) not in hits)
        for end, head in ends:
            end.setHidden(head is None or head.isHidden())
        self.list.viewport().update()

    # -- groups --
    def _heading(self, group: str) -> QTreeWidgetItem | None:
        heads = (it for it in self.list.items() if is_heading(it))
        return next((it for it in heads if it.data(0, ROLE) == group), None)

    def new_group(self, seqs: list[Sequence] | None = None) -> str:
        """A new folder at the bottom of the list, its name ready to type over. `seqs`
        move into it."""
        self.search.clear()
        cs = self.service.commands
        entries = cs.top_level()
        group = cs.new_group()
        cs.set_layout([*entries, ("g", group)])
        if seqs:
            self.move_to_group(seqs, group)
        else:
            self._saved()
            self.refresh()
        head = self._heading(group)
        if head is not None:
            self.list.scrollToItem(head)
            self.list.setCurrentItem(head)
            self.list.editItem(head, 0)
        return group

    def _heading_edited(self, it: QTreeWidgetItem) -> None:
        """A heading's name was typed over: rename its group (unless another group already
        has that name, or it's empty: then it goes back)."""
        if not is_heading(it):
            return
        old, new = it.data(0, ROLE), it.text(0)
        if new == old:
            return
        cs = self.service.commands
        if cs.rename_group(old, new):
            new = cs.find_group(new) or new
            folded = old in self._folded_groups()
            self._folded(old, False)
            if folded:
                self._folded(new, True)
            self._saved()
        QTimer.singleShot(0, self.refresh)  # not while the text box is still closing

    def move_to_group(self, seqs: list[Sequence], group: str) -> None:
        """Put these sequences at the end of `group` ("" for none)."""
        cs = self.service.commands
        seqs = [s for s in seqs if s is not None and s in cs.sequences]
        if not seqs:
            return
        group = cs.ensure_group(group)
        for s in seqs:
            s.group = group
        cs.sequences[:] = [s for s in cs.sequences if s not in seqs] + seqs
        if group:
            self._unfold(group)
        self._saved()
        self.refresh()
        self._select(seqs[0].id)

    def delete_group(self, group: str) -> None:
        """Its sequences stay, where the folder was. Ctrl+Z brings the folder back."""
        self.service.commands.remove_group(group)
        self._folded(group, False)
        self._saved()
        self.refresh()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        """A click on a row's switch turns that sequence on or off."""
        from PySide6.QtCore import QEvent

        if obj is self.list.viewport() and event.type() == QEvent.Type.MouseButtonPress:
            pos = event.position().toPoint()
            it = self.list.itemAt(pos)
            if (
                it is not None
                and is_sequence(it)
                and SequenceRow.switch_rect(item_body(self.list, it)).contains(pos)
            ):
                seq = self.service.commands.sequence(it.data(0, ROLE))
                if seq is not None:
                    self.set_enabled([seq], not seq.enabled)
                return True
        return super().eventFilter(obj, event)

    def _selected(self) -> None:
        it = self.list.currentItem()
        if it is not None and not is_sequence(it):
            return
        seq = self.service.commands.sequence(it.data(0, ROLE)) if it else None
        if seq is not self.editor.seq:
            self.editor.show_sequence(seq)

    def new_sequence(self) -> None:
        """A new sequence, in no folder, at the bottom of the list."""
        self.dock.set_shown(True)
        cs = self.service.commands
        entries = cs.top_level()
        seq = cs.add_sequence("New Sequence")
        cs.set_layout([*entries, ("s", seq.id)])
        self.search.clear()
        self.service.commands_changed()
        self.refresh()
        for i in range(self.list.topLevelItemCount()):
            if (
                is_sequence(self.list.topLevelItem(i))
                and self.list.topLevelItem(i).data(0, ROLE) == seq.id
            ):
                self.list.setCurrentItem(self.list.topLevelItem(i))
        self.editor.name.setFocus()
        self.editor.name.selectAll()

    # -- sharing --
    def _selected_sequences(self) -> list[Sequence]:
        ids = [it.data(0, ROLE) for it in self.list.selectedItems() if is_sequence(it)]
        seqs = [self.service.commands.sequence(i) for i in ids]
        return [s for s in seqs if s is not None]

    def export_sequences(self, seqs: list[Sequence] | None = None) -> None:
        """Export `seqs`, or let the player pick from all of them (the selected ones ticked)."""
        import json

        from PySide6.QtWidgets import QFileDialog

        from dudecmd.store.share import export_sequences
        from dudecmd.ui.sequence_chooser import SequenceChooser
        from dudecmd.ui.sets import sets_dir

        everything = list(self.service.commands.sequences)
        if not everything:
            QMessageBox.information(self, "Export Sequences", "There are no sequences to export.")
            return
        if seqs is None:
            picked = {s.id for s in self._selected_sequences()}
            dlg = SequenceChooser(
                self,
                "Export Sequences",
                "Tick the sequences to save to one file. Your friends can pick which of them "
                "to import.",
                [s.name for s in everything],
                "Export",
                checked={i for i, s in enumerate(everything) if s.id in picked} or None,
                details=[_seq_detail(s) for s in everything],
            )
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            seqs = [everything[i] for i in dlg.chosen()]
        if not seqs:
            return
        name = seqs[0].name if len(seqs) == 1 else "Sequences"
        start = sets_dir() / f"{name}.sequences.json"
        path, _ = QFileDialog.getSaveFileName(self, "Export Sequences", str(start), SHARE_FILTER)
        if not path:
            return
        labels = {a.id: a.label for a in self.service.index.actions}
        data = export_sequences(seqs, labels)
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=1, ensure_ascii=False)
        except OSError as exc:
            QMessageBox.warning(self, "Export Sequences", f"Couldn't save the file: {exc}")
            return
        what = f"“{seqs[0].name}”" if len(seqs) == 1 else f"{len(seqs)} sequences"
        QMessageBox.information(
            self,
            "Export Sequences",
            f"Exported {what}. The file lists the game actions each step presses, not "
            "your keys, so it works with anyone's keybinds.",
        )

    def import_sequences(self) -> None:
        import json

        from PySide6.QtWidgets import QFileDialog

        from dudecmd.importer.model import STATUS_READY
        from dudecmd.store.share import (
            ShareError,
            import_sequences,
            sequence_details,
            sequence_names,
        )
        from dudecmd.ui.sequence_chooser import SequenceChooser
        from dudecmd.ui.sets import sets_dir

        path, _ = QFileDialog.getOpenFileName(
            self, "Import Sequences", str(sets_dir()), SHARE_FILTER
        )
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            names = sequence_names(data)
        except (OSError, ValueError, ShareError) as exc:
            QMessageBox.warning(self, "Import Sequences", f"Couldn't import that file. {exc}")
            return
        only = None
        if len(names) > 1:
            dlg = SequenceChooser(
                self,
                "Import Sequences",
                "This file has more than one sequence, so tick the ones you want. You can "
                "always delete any you don't end up needing.",
                names,
                "Import",
                details=sequence_details(data),
            )
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            only = set(dlg.chosen())
        try:
            fillers = tuple(self.service.config["recognition"]["fillers"])
            result = import_sequences(data, self.service.commands, fillers, only)
        except ShareError as exc:
            QMessageBox.warning(self, "Import Sequences", f"Couldn't import that file. {exc}")
            return
        if not result.added:
            QMessageBox.information(self, "Import Sequences", "Nothing was imported.")
            return
        self.service.commands_changed()
        self.refresh()
        self._select(result.added[0].id)
        need = []
        for aid in result.action_ids():
            a = self.service.action(aid)
            if a is None or a.status != STATUS_READY:
                need.append((aid, a.label if a else result.action_names.get(aid, aid)))
        lines = [f"Added {len(result.added)} sequence(s)."]
        if result.dropped_phrases:
            lines.append(
                "These commands were left off because something else already uses them: "
                + ", ".join(f"“{p}” ({n})" for n, p in result.dropped_phrases)
                + "."
            )
        box = QMessageBox(self)
        box.setWindowTitle("Import Sequences")
        goto = None
        if need:
            lines.append(
                "These actions need a keyboard or mouse bind in Star Citizen before their "
                "steps can run:\n\n" + "\n".join(f"•  {label_}" for _, label_ in need[:12])
            )
            lines.append("Bind them in the game, and NOVA picks them up (or press F5).")
            goto = box.addButton("Show in Commands", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Ok)
        box.setText("\n\n".join(lines))
        box.exec()
        if goto is not None and box.clickedButton() is goto:
            self.show_action.emit(need[0][0])

    # -- right-click menu --
    def _menu(self, pos) -> None:
        from PySide6.QtWidgets import QMenu

        it = self.list.itemAt(pos)
        if it is None:
            return
        if is_heading(it):
            self._group_menu(it, pos)
            return
        if not is_sequence(it):
            return
        if not it.isSelected():
            self.list.setCurrentItem(it)
        seqs = self._selected_sequences()
        if not seqs:
            return
        many = len(seqs) > 1
        menu = QMenu(self)
        move = menu.addMenu("Move to Folder")
        groups = self.service.commands.sequence_groups
        for g in ("", *groups):
            act = move.addAction(g or NO_GROUP, lambda g=g: self.move_to_group(seqs, g))
            act.setCheckable(True)
            act.setChecked(all(s.group == g for s in seqs))
        move.addSeparator()
        move.addAction("New Folder", lambda: self.new_group(seqs))
        menu.addSeparator()
        if any(not s.enabled for s in seqs):
            menu.addAction(
                "Enable Sequences" if many else "Enable", lambda: self.set_enabled(seqs, True)
            )
        if any(s.enabled for s in seqs):
            menu.addAction(
                "Disable Sequences" if many else "Disable", lambda: self.set_enabled(seqs, False)
            )
        if not many:
            menu.addAction("Duplicate", lambda: self.duplicate(seqs[0]))
        menu.addAction("Export", lambda: self.export_sequences(seqs))
        menu.addSeparator()
        menu.addAction(
            f"Delete {len(seqs)} Sequences" if many else "Delete", lambda: self.delete(seqs)
        )
        menu.exec(self.list.viewport().mapToGlobal(pos))

    def _group_menu(self, head: QTreeWidgetItem, pos) -> None:
        from PySide6.QtWidgets import QMenu

        group = head.data(0, ROLE)
        cs = self.service.commands
        members = [s for s in cs.sequences if s.group == group]
        menu = QMenu(self)
        menu.addAction("Rename Folder", lambda: self.list.editItem(head, 0))
        on = menu.addAction("Turn All On", lambda: self.set_enabled(members, True))
        off = menu.addAction("Turn All Off", lambda: self.set_enabled(members, False))
        on.setEnabled(any(not s.enabled for s in members))
        off.setEnabled(any(s.enabled for s in members))
        menu.addSeparator()
        menu.addAction("Delete Folder", lambda: self.delete_group(group))
        menu.exec(self.list.viewport().mapToGlobal(pos))

    def set_enabled(self, seqs: list[Sequence], on: bool) -> None:
        for s in seqs:
            s.enabled = on
        self.service.commands_changed()
        if self.editor.seq in seqs:
            self.editor.show_sequence(self.editor.seq)
        self.refresh()

    def duplicate(self, seq: Sequence) -> None:
        names = {s.name.lower() for s in self.service.commands.sequences}
        name, n = f"{seq.name} (Copy)", 2
        while name.lower() in names:
            name = f"{seq.name} (Copy {n})"
            n += 1
        cs = self.service.commands
        new = cs.add_sequence(name)
        new.steps = copy.deepcopy(seq.steps)
        new.reply = seq.reply
        new.enabled = seq.enabled
        new.group = seq.group  # in the same group, just under the original
        cs.sequences.remove(new)
        cs.sequences.insert(cs.sequences.index(seq) + 1, new)
        # Phrases stay with the original: two sequences can't share one.
        self.service.commands_changed()
        self.refresh()
        self._select(new.id)

    def delete(self, seqs: list[Sequence], ask: bool = True) -> None:
        if ask:
            what = f"“{seqs[0].name}”" if len(seqs) == 1 else f"these {len(seqs)} sequences"
            title = "Delete Sequence" if len(seqs) == 1 else "Delete Sequences"
            if not confirm(
                self, title, f"Delete {what}? This can't be undone.", "Delete", danger=True
            ):
                return
        for s in seqs:
            self.service.commands.remove_sequence(s.id)
        self.service.commands_changed()
        if self.editor.seq in seqs:
            self.editor.show_sequence(None)
        self.refresh()

    def _select(self, seq_id: str) -> None:
        """Pick a sequence in the list, opening its group if it's folded away."""
        for it in self.list.items():
            if not is_sequence(it) or it.data(0, ROLE) != seq_id:
                continue
            head = self.list.heading_of(it)
            if head is not None and self.list.is_folded(head):
                self.list.toggle(head)
            self.list.setCurrentItem(it)
            self.list.scrollToItem(it)
            return
