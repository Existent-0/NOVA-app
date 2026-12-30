"""Commands tab: the game's own actions, grouped under the in-game headings, and the
command editor.

Two ways to work, chosen per command set:
* Specific Mapping - the list holds only the actions you added (Add command).
* Total Mapping    - every action is listed; give phrases to the ones you want.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFontMetrics
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QTreeWidget,
    QTreeWidgetItem,
    QTreeWidgetItemIterator,
    QVBoxLayout,
    QWidget,
)

from dudecmd.importer.display import badge
from dudecmd.importer.groups import CATEGORIZED, IN_GAME, OTHER, VIEW_NAMES, VIEWS, common_category
from dudecmd.importer.model import (
    STATUS_JOYSTICK_ONLY,
    STATUS_READY,
    STATUS_UNBOUND,
    Action,
)
from dudecmd.matching.conflicts import check_phrases, short_word_warning
from dudecmd.matching.suggest import suggest
from dudecmd.pipeline import bind_key
from dudecmd.service import VoiceService
from dudecmd.store.commands import SPECIFIC, STANDARD, TOTAL, Command
from dudecmd.ui.voice_phrase import ask_by_voice, say_row
from dudecmd.ui.widgets import metrics
from dudecmd.ui.widgets.chips import ChipBar
from dudecmd.ui.widgets.chrome import PaneHead
from dudecmd.ui.widgets.columns import ColumnHeader, ColumnsButton
from dudecmd.ui.widgets.common import (
    EDITOR_NUMBER_W,
    PALETTE,
    FitScroll,
    FlowLayout,
    editor_card,
    empty_hint,
    info_mark,
    join_segments,
    label,
)
from dudecmd.ui.widgets.dock import DockSplitter, SideDock, VerticalTab
from dudecmd.ui.widgets.groups import (
    COUNT_ROLE,
    GROUP_ROLE,
    CountDelegate,
    GroupRowDelegate,
    GroupTree,
)
from dudecmd.ui.widgets.reply import ReplyPicker, main_voice_name
from dudecmd.ui.widgets.rows import KeycapLabel, set_icon, style_tree, theme_icon

STATUS_TEXT = {
    STATUS_READY: "Ready",
    STATUS_JOYSTICK_ONLY: "Needs Key",  # bound, but only on a stick, pad or axis
    STATUS_UNBOUND: "Unbound",
}
MISSING = "missing"
MISSING_GROUP = "Missing Actions"
TOGGLE_NOTICE = (
    "<b>This is a toggle.</b> It presses the same control every time, whatever your "
    "phrase says, so saying “deploy” while the gear is already down will raise it. If the "
    "game has separate actions (like Deploy and Retract), use those instead, and keep an "
    "eye on your cockpit indicators."
)
JOYSTICK_NOTE = (
    "This is only bound on a joystick, gamepad, or axis, and Star Citizen reads those "
    "straight from the device, so voice can't press them until you add a keyboard bind as "
    "well. Combos "
    "you'd never press by hand work well, like Left Alt + Left Shift + a letter."
)
MODE_NAMES = {
    SPECIFIC: "Specific Mapping",
    STANDARD: "Standard Mapping",
    TOTAL: "Total Mapping",
}
MODE_HINT = {
    SPECIFIC: "only the actions you added",
    STANDARD: "every action you have a keybind for",
    TOTAL: "every action in the game",
}
ID_ROLE = Qt.ItemDataRole.UserRole


def heading(a: Action, view: str = IN_GAME) -> tuple[str, str]:
    """(group, category). Every category stands on its own (no nesting), so both are the
    same: the game's category name (In-Game View) or its common group (Categorized View)."""
    cat = a.category or a.category_group or OTHER
    if view == CATEGORIZED:
        common = common_category(cat, a.category_group)
        return common, common
    return cat, cat


def category_path(a: Action) -> str:
    """Where an action lives, for the editor: "Common group  ›  game category"."""
    cat = heading(a)[0]
    common = common_category(cat, a.category_group)
    return cat if common == cat else f"{common}  ›  {cat}"


def ordered(rows: list, view: str) -> list:
    """Rows of (action id, action, command) in the order a view lists them: the game's
    own order, or groups and actions alphabetically with Other and missing ones last."""
    if view != CATEGORIZED:
        return rows

    def key(r):
        aid, a, _c = r
        g = heading(a, view)[0] if a else MISSING_GROUP
        return (g in (OTHER, MISSING_GROUP), g.lower(), (a.label if a else aid).lower())

    return sorted(rows, key=key)


def is_toggle(a: Action | None, cmd: Command | None = None) -> bool:
    """Whether Star Citizen's own binds file calls this action a toggle."""
    return bool(a and a.is_toggle)


def status_color(status: str) -> str:
    return {
        STATUS_READY: PALETTE["success"],
        STATUS_JOYSTICK_ONLY: PALETTE["warning"],
        STATUS_UNBOUND: PALETTE["muted"],
        MISSING: PALETTE["error"],
    }.get(status, PALETTE["muted"])


# -- action picker (Specific Mapping: Add command) ------------------------------------


class ActionPicker(QDialog):
    """Search the game's actions, grouped by heading, and pick one or more to add."""

    def __init__(
        self,
        service: VoiceService,
        parent=None,
        *,
        title: str = "Add Commands",
        subtitle: str = (
            "Pick the game actions you want to control by voice. "
            "Hold Ctrl or Shift to pick several."
        ),
        mark_added: bool = True,
        ready_only: bool = False,
        view: str = IN_GAME,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.mark_added = mark_added
        self.view = view
        self.setWindowTitle(title)
        self.resize(720, 640)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 14)
        lay.setSpacing(10)
        lay.addWidget(label(title, "title"))
        lay.addWidget(label(subtitle, "subtitle", wrap=True))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search actions, e.g. “landing”, “power”")
        self.search.textChanged.connect(self._fill)
        lay.addWidget(self.search)
        self.ready_only = QCheckBox("Only actions with a keyboard or mouse bind")
        self.ready_only.setChecked(ready_only)
        self.ready_only.toggled.connect(self._fill)
        lay.addWidget(self.ready_only)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Action", "Binds", "Status"])
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.tree.setColumnWidth(0, 330)
        self.tree.setColumnWidth(1, 220)
        style_tree(self.tree, binds=1, status=2)
        self.tree.itemDoubleClicked.connect(lambda it, _c: self._double(it))
        lay.addWidget(self.tree, 1)
        buttons = QDialogButtonBox()
        self.add_btn = buttons.addButton("Add", QDialogButtonBox.ButtonRole.AcceptRole)
        self.add_btn.setObjectName("primary")
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._fill()
        self.search.setFocus()

    def _fill(self) -> None:
        words = self.search.text().lower().split()
        have = {c.action_id for c in self.service.commands.commands} if self.mark_added else set()
        self.tree.clear()
        groups: dict[tuple, QTreeWidgetItem] = {}
        muted = QBrush(QColor(PALETTE["muted"]))
        rows = ordered([(a.id, a, None) for a in self.service.index.actions], self.view)
        for _aid, a, _c in rows:
            hay = f"{a.label} {a.category} {a.category_group} {a.name}".lower()
            hay += " " + common_category(a.category, a.category_group).lower()
            if words and not all(w in hay for w in words):
                continue
            if self.ready_only.isChecked() and a.status != STATUS_READY:
                continue
            g, c = heading(a, self.view)
            parent = groups.get((g,))
            if parent is None:
                parent = groups[(g,)] = QTreeWidgetItem(self.tree, [g])
                parent.setFlags(Qt.ItemFlag.ItemIsEnabled)
                f = parent.font(0)
                f.setBold(True)
                parent.setFont(0, f)
            if c != g:
                sub = groups.get((g, c))
                if sub is None:
                    sub = groups[(g, c)] = QTreeWidgetItem(parent, [c])
                    sub.setFlags(Qt.ItemFlag.ItemIsEnabled)
                parent = sub
            binds = "  ".join(badge(b, self.service.index.devices) for b in a.binds)
            it = QTreeWidgetItem(parent, [a.label, binds, STATUS_TEXT.get(a.status, a.status)])
            it.setData(0, ID_ROLE, a.id)
            if a.id in have:
                it.setText(2, "Added")
                it.setFlags(Qt.ItemFlag.ItemIsEnabled)
                for col in range(3):
                    it.setForeground(col, muted)
            elif a.status != STATUS_READY:
                for col in range(3):
                    it.setForeground(col, muted)
        if words or len(groups) < 8:
            self.tree.expandAll()

    def _double(self, item: QTreeWidgetItem) -> None:
        if item.data(0, ID_ROLE) and item.flags() & Qt.ItemFlag.ItemIsSelectable:
            self.accept()

    def chosen(self) -> list[str]:
        return [it.data(0, ID_ROLE) for it in self.tree.selectedItems() if it.data(0, ID_ROLE)]


# -- command editor ----------------------------------------------------------------------


def phrase_text(c) -> str:
    """The Commands column: the phrases themselves, as many as fit ("…" for the rest)."""
    return ", ".join(c.phrases) if c is not None and c.phrases else ""


class CommandEditor(FitScroll):
    """Right-hand editor for one action's voice command."""

    changed = Signal()  # phrases or settings changed (saved already)
    removed = Signal(str)  # action id whose command was removed

    def __init__(self, service: VoiceService, bridge, parent=None) -> None:
        super().__init__(EDITOR_FLOOR, parent)
        self.service = service
        self.bridge = bridge
        self.action: Action | None = None
        self.action_id: str | None = None
        self.setObjectName("editorScroll")
        body = QWidget()
        self.setWidget(body)
        self.lay = QVBoxLayout(body)
        self.lay.setContentsMargins(metrics.PAD, metrics.PAD, metrics.PAD + 4, metrics.PAD)
        self.lay.setSpacing(metrics.GAP)

        from dudecmd.ui.widgets.phrase_chips import ChipList, add_field
        from dudecmd.ui.widgets.settings_rows import Switch

        # The action: its name and on switch, then one line with its status and where it is.
        self.title = label("", "editorTitle", wrap=True)
        self.enabled_box = Switch("")
        self.enabled_box.setAccessibleName("Voice command on")
        self.enabled_box.setToolTip("Off: the command is kept, but saying it does nothing.")
        self.enabled_box.toggled.connect(self._enabled_changed)
        self.head = QWidget()
        hl = QHBoxLayout(self.head)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(metrics.GAP)
        hl.addWidget(self.title, 1)
        hl.addWidget(self.enabled_box, 0, Qt.AlignmentFlag.AlignTop)
        self.enabled_row = self.enabled_box
        self.status = label("", wrap=True)
        self.path = label("", "muted", wrap=True)  # only for an action that's gone
        self.empty = label(
            "Pick an action on the left to give it voice commands.", "muted", wrap=True
        )
        for w in (self.empty, self.head, self.status, self.path):
            self.lay.addWidget(w)
        self.notice = label(TOGGLE_NOTICE, "notice", wrap=True)
        self.lay.addWidget(self.notice)
        # No keyboard bind: offer one (Suggest a Keybind). A secondary action; the
        # panel's own buttons stay as they are.
        self.suggest_card = QFrame()
        self.suggest_card.setObjectName("panel")
        sc = QVBoxLayout(self.suggest_card)
        sc.setSpacing(8)
        self.suggest_text = label("", wrap=True)
        # The first time, it's a tip (Phrase Coach style) with ✕ to put it away.
        self.suggest_close = QPushButton("✕")
        self.suggest_close.setObjectName("tipClose")
        self.suggest_close.setFixedSize(24, 24)
        self.suggest_close.setToolTip("Don't show this tip again")
        self.suggest_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.suggest_close.clicked.connect(self._tip_seen)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(self.suggest_text, 1)
        head.addWidget(self.suggest_close, 0, Qt.AlignmentFlag.AlignTop)
        sc.addLayout(head)
        self.suggest_btn = QPushButton("Suggest a Keybind")
        set_icon(self.suggest_btn, "keyboard")
        self.suggest_btn.clicked.connect(self._suggest_keybind)
        sc.addWidget(self.suggest_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.lay.addWidget(self.suggest_card)

        # Commands: the phrases as chips, then a box to add one.
        box, cl = editor_card("Commands")
        box.head.insertWidget(1, info_mark("Voice commands you speak that execute the keybind."))
        self.lay.addWidget(box)
        self.phrases = ChipList()
        empty_hint(self.phrases, "No commands yet. Type one below, or pick a suggestion.")
        self.phrases.itemChanged.connect(self._edited)
        self.phrases.remove_requested.connect(self._remove_item)
        from dudecmd.ui.widgets import phrase_modes

        phrase_modes.install(
            self.phrases,
            lambda: self.command().phrase_modes if self.command() else {},
            self._set_phrase_mode,
        )
        self.phrases.chips()
        cl.addWidget(self.phrases)
        self.new_phrase = add_field()
        self.new_phrase.returnPressed.connect(self._add_typed)
        cl.addLayout(say_row(self.new_phrase, self._say_command))
        # Shown only while there's a suggestion left to add.
        self.sugg_box = QWidget()
        sb = QVBoxLayout(self.sugg_box)
        sb.setContentsMargins(0, 0, 0, 0)
        sb.setSpacing(6)
        self.sugg_row = FlowLayout()  # wraps, so long suggestions don't widen the editor
        sb.addLayout(self.sugg_row)
        cl.addWidget(self.sugg_box)
        self.hint = label(
            "Right-click a command to set how closely it matches.", "rowHint", wrap=True
        )
        cl.addWidget(self.hint)
        self.feedback = _Quiet()
        cl.addWidget(self.feedback)

        # Press: the binds, which one voice uses, and how it's pressed.
        box, pl = editor_card("Keybind(s)")
        self.press_card = box
        self.lay.addWidget(box)
        self.binds = KeycapLabel()  # the action's binds, as keycaps
        pl.addWidget(self.binds)
        self.bind_pick = QComboBox()
        self.bind_pick.currentIndexChanged.connect(self._bind_changed)
        self.bind_row = _kv("Key to press", self.bind_pick, stretch=True)
        pl.addWidget(self.bind_row)
        self.press_info = label("", "muted", wrap=True)
        pl.addWidget(self.press_info)
        self.hold = QSpinBox()
        self.hold.setRange(0, 30000)
        self.hold.setSingleStep(50)
        self.hold.setSuffix(" ms")
        self.hold.setSpecialValueText("game default")
        self.hold.setToolTip(
            "How long the key stays down. Hold actions never go below what the game needs."
        )
        self.hold.valueChanged.connect(self._hold_changed)
        self.hold.setFixedWidth(EDITOR_NUMBER_W)
        self.hold_row = _kv("Hold for", self.hold)
        pl.addWidget(self.hold_row)
        self.sticky = Switch("Keep holding until I say “release”")
        self.sticky.setToolTip(
            "The key stays down after the command, until you say “release” or “let go”, "
            "press Abort, or say another hold command. Handy if holding a key is hard."
        )
        self.sticky.toggled.connect(self._sticky_changed)
        self.sticky_row = _kv("Keep holding until I say “release”", self.sticky, first=False)
        pl.addWidget(self.sticky_row)

        # Reply: what the voice says back.
        box, rl = editor_card("Reply")
        self.lay.addWidget(box)
        self.reply = ReplyPicker(
            main_voice=lambda: main_voice_name(service),
            player=lambda: getattr(service, "feedback", None),
        )
        self.reply.changed.connect(self._reply_changed)
        self.reply_row = self.reply
        rl.addWidget(self.reply)

        # Footer: try it, or remove it.
        self.try_result = _Quiet()
        self.lay.addWidget(self.try_result)
        self.footer = QFrame()
        self.footer.setObjectName("editorFoot")
        fl = QHBoxLayout(self.footer)
        fl.setContentsMargins(0, 4, 0, 0)
        fl.setSpacing(metrics.GAP)
        self.try_btn = QPushButton("Hold to Test")
        set_icon(self.try_btn, "mic")
        self.try_btn.setToolTip(
            "Hold this button, say a phrase, let go. Nothing is sent to the game."
        )
        self.try_btn.pressed.connect(self._try_down)
        self.try_btn.released.connect(self._try_up)
        self.remove_cmd = QPushButton("Remove")
        self.remove_cmd.setObjectName("danger")
        self.remove_cmd.setToolTip("Remove this command (the action stays in the list)")
        set_icon(self.remove_cmd, "trash-red")
        self.remove_cmd.clicked.connect(self._remove_command)
        fl.addWidget(self.try_btn)
        fl.addStretch(1)
        fl.addWidget(self.remove_cmd)
        self.lay.addWidget(self.footer)
        self.lay.addStretch(1)
        self._loading = False
        self.show_action(None)

    # -- state --
    def command(self) -> Command | None:
        return self.service.commands.for_action(self.action_id) if self.action_id else None

    def _ensure_command(self) -> Command:
        cmd = self.command()
        if cmd is None:
            cmd = self.service.commands.add(self.action_id)
        return cmd

    def show_action(self, action_id: str | None) -> None:
        self._loading = True
        self.action_id = action_id
        self.action = self.service.action(action_id) if action_id else None
        cmd = self.command()
        has = action_id is not None
        self.empty.setVisible(not has)
        for w in self.findChildren(QWidget):
            if w is not self.empty and w.parent() is self.widget():
                w.setVisible(has)
        self.try_result.clear()
        self.feedback.clear()
        if not has:
            self._loading = False
            return
        a = self.action
        if a is None:
            self.title.setText(cmd.action_id if cmd else action_id)
            self.path.setText(
                "A game update removed this action, and nothing replaced it. Move your "
                "phrases to another action, or remove this command."
            )
            self.status.setText(
                f"<span style='color:{status_color(MISSING)}'>Missing action</span>"
            )
            self.binds.setVisible(False)
        else:
            self.title.setText(a.label)
            self.path.setText("")
            st = STATUS_TEXT.get(a.status, a.status)
            tip = ""
            game = getattr(self.service.pipeline, "game", None)
            if a.status in (STATUS_JOYSTICK_ONLY, STATUS_UNBOUND) and (
                game is not None and game.call(a.id, None)
            ):
                tip = "<br>The game does this itself, so your commands work without a key."
            elif a.status == STATUS_JOYSTICK_ONLY:
                tip = f"<br>{JOYSTICK_NOTE}"
            elif a.status == STATUS_UNBOUND:
                tip = "<br>Bind a key in Star Citizen and your commands here will start working."
            faint = PALETTE.get("faint", PALETTE["muted"])
            self.status.setText(
                f"<span style='color:{status_color(a.status)}'>●</span>&nbsp; {st}"
                f"<span style='color:{faint}'>&nbsp; · &nbsp;</span>"
                f"<span style='color:{PALETTE['muted']}'>{category_path(a)}{tip}</span>"
            )
            self.binds.set_binds([badge(b, self.service.index.devices) for b in a.binds])
            self.binds.setVisible(True)
        toggle = is_toggle(a, cmd)
        self.notice.setVisible(bool(toggle))
        self.phrases.clear()
        for p in cmd.phrases if cmd else []:
            self._phrase_item(p)
        self._tag_phrases()
        self._fill_suggestions()
        # bind choice
        self.bind_pick.clear()
        vb = self.service.voice_binds(a) if a else []
        for b in vb:
            self.bind_pick.addItem(badge(b, self.service.index.devices), bind_key(b))
        from dudecmd.ui.access import simple_mode

        self.simple = simple_mode(self.service.config)
        self.bind_row.setVisible(len(vb) > 1 and not self.simple)
        if cmd and cmd.bind_choice:
            i = self.bind_pick.findData(cmd.bind_choice)
            if i >= 0:
                self.bind_pick.setCurrentIndex(i)
        self.hold.setValue((cmd.hold_ms or 0) if cmd else 0)
        self.sticky.setChecked(bool(cmd and cmd.sticky))
        self._show_press(a, cmd)
        self.reply.set_value(cmd.reply if cmd else None)
        self.enabled_box.setChecked(cmd.enabled if cmd else True)
        self.remove_cmd.setVisible(cmd is not None)
        self.path.setVisible(bool(self.path.text()))
        self._show_suggest(a)
        self._loading = False

    def _show_suggest(self, a: Action | None) -> None:
        """The Suggest a Keybind card: only for an action with no keyboard bind."""
        from dudecmd.binds.combo import Combo
        from dudecmd.binds.queue import PendingQueue

        if a is None or any(Combo.from_bind(b) for b in a.binds):
            self.suggest_card.setVisible(False)
            return
        waiting = any(
            f"{getattr(c, 'action_map', '')}/{c.action}" == a.id
            for c in PendingQueue.from_config(self.service.config).changes
        )
        cmd = self.service.commands.for_action(a.id)
        tip = (
            not waiting
            and bool(cmd and cmd.phrases)
            and not self.service.config["ui"].get("bind_tip_seen")
        )
        if waiting:
            text = "Its new keybind is added when Star Citizen closes."
        elif tip:
            text = (
                "Your commands for this can't run until it has a keyboard bind. NOVA "
                "can suggest one that's free, and add it for you."
            )
        else:
            text = "No keyboard bind yet. NOVA can suggest one that's free."
        self.suggest_text.setText(text)
        if self.suggest_card.objectName() != ("tip" if tip else "panel"):
            self.suggest_card.setObjectName("tip" if tip else "panel")
            self.suggest_card.style().unpolish(self.suggest_card)
            self.suggest_card.style().polish(self.suggest_card)
        self.suggest_close.setVisible(tip)
        self.suggest_btn.setVisible(not waiting)
        self.suggest_card.setVisible(True)

    def _tip_seen(self) -> None:
        self.service.config["ui"]["bind_tip_seen"] = True
        self._show_suggest(self.action)

    def _suggest_keybind(self) -> None:
        if self.action is None:
            return
        from dudecmd.ui.suggest_dialog import suggest_keybind

        self.service.config["ui"]["bind_tip_seen"] = True  # found it: no need for the tip
        told = suggest_keybind(self.window(), self.service, self.action)
        if told is not None:
            win = self.window()
            if hasattr(win, "show_undoable"):
                win.show_undoable(told.text, told.undo, told.button)
            else:
                self.service.message(told.text)
        self._show_suggest(self.action)

    def _show_press(self, a: Action | None, cmd: Command | None) -> None:
        """How the key will be pressed, from the game's own timing for this bind."""
        from dudecmd.input.activation import (
            CONTINUOUS,
            HOLD,
            TimingSettings,
            UnsupportedBind,
            build_plan,
        )
        from dudecmd.pipeline import choose_bind

        p = self.service.pipeline
        timing = p.timing if p is not None else TimingSettings.from_config(self.service.config)
        bind = choose_bind(a, cmd.bind_choice if cmd else None, timing.prefer_device) if a else None
        plan = None
        if bind is not None:
            try:
                plan = build_plan(
                    bind,
                    self.service.index.activation_modes,
                    timing,
                    hold_ms=cmd.hold_ms if cmd else None,
                )
            except UnsupportedBind:
                plan = None
        simple = getattr(self, "simple", False)
        if plan is None:
            self.press_info.setText("")
            self.hold_row.setVisible(False)
            self.sticky.setVisible(False)
            self.sticky_row.setVisible(False)
            return
        text = "How it's pressed: " + plan.press_text()
        if plan.family == HOLD and cmd and cmd.hold_ms and cmd.hold_ms < plan.press_ms:
            text += (
                f" Your {cmd.hold_ms} ms is shorter than the game needs, so the minimum is used."
            )
        self.press_info.setText(text)
        self.press_info.setVisible(not simple)
        self.hold_row.setVisible(plan.family in (HOLD, CONTINUOUS) and not simple)
        self.sticky.setVisible(plan.family in (HOLD, CONTINUOUS))
        self.sticky_row.setVisible(plan.family in (HOLD, CONTINUOUS))
        if plan.family == HOLD:
            floor = plan.game_hold_ms + timing.hold_margin_ms
            default = max(floor, timing.default_hold_ms)
            self.hold.setSpecialValueText(f"your default ({default} ms)")
        else:
            self.hold.setSpecialValueText(f"your default ({timing.continuous_hold_ms} ms)")

    def _phrase_item(self, text: str) -> None:
        it = QListWidgetItem(text)
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
        self.phrases.addItem(it)

    def _fill_suggestions(self) -> None:
        while self.sugg_row.count():
            w = self.sugg_row.takeAt(0).widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self.sugg_box.setVisible(False)
        if not self.action:
            return
        cmd = self.command()
        mine = set(cmd.phrases) if cmd else set()
        used = {p.lower() for ps in self.service.commands.all_phrases().values() for p in ps}
        n = 0
        for s in suggest(self.action.name, self.action.label):
            if s in mine or s.lower() in used:
                continue
            b = QPushButton(f"+ {s}")
            b.setObjectName("chip")
            b.clicked.connect(lambda _=False, s=s: self.add_phrase(s))
            self.sugg_row.addWidget(b)
            n += 1
        self.sugg_box.setVisible(n > 0)

    # -- phrases --
    def _current_phrases(self) -> list[str]:
        out = []
        for i in range(self.phrases.count()):
            t = self.phrases.item(i).text().strip()
            if t and t not in out:
                out.append(t)
        return out

    def _check(self, phrases: list[str]) -> tuple[bool, str]:
        cmd = self._ensure_command()
        others = self.service.commands.all_phrases()  # commands and sequences
        others.pop(cmd.id, None)
        conflicts = check_phrases(
            cmd.id, phrases, others, tuple(self.service.config["recognition"]["fillers"])
        )
        blocking = [c for c in conflicts if c.blocking]
        if blocking:
            c = blocking[0]
            other = self._label_for_command(c.other_command_id)
            return False, f"“{c.phrase}” is already used by {other}."
        notes = [short_word_warning(p, self._fillers()) for p in phrases]
        if conflicts:
            c = conflicts[0]
            other = self._label_for_command(c.other_command_id)
            notes.insert(0, f"“{c.phrase}” is close to “{c.other_phrase}” ({other}). {c.message}")
        return True, " ".join(n for n in notes if n)

    def _fillers(self) -> tuple[str, ...]:
        return tuple(self.service.config["recognition"]["fillers"])

    def _label_for_command(self, cid: str) -> str:
        return self.service.target_label(cid)

    def add_phrase(self, text: str) -> None:
        text = " ".join(text.split())
        if not text or self.action_id is None:
            return
        phrases = self._current_phrases()
        if text in phrases:
            return
        ok, msg = self._check([text])
        self._show_feedback(ok, msg)
        if not ok:
            return
        self._phrase_item(text)
        self._save_phrases()
        self._fill_suggestions()

    def _say_command(self) -> None:
        text = ask_by_voice(self.service, self.bridge, self)
        if text:
            self.new_phrase.setText(text)
            self._add_typed()

    def _add_typed(self) -> None:
        self.add_phrase(self.new_phrase.text())
        if "already used" not in self.feedback.text():
            self.new_phrase.clear()

    def _remove_item(self, item: QListWidgetItem) -> None:
        """× on a chip."""
        self.phrases.takeItem(self.phrases.row(item))
        self._save_phrases()
        self._fill_suggestions()

    def _remove_selected(self) -> None:
        for it in self.phrases.selectedItems():
            self.phrases.takeItem(self.phrases.row(it))
        self._save_phrases()
        self._fill_suggestions()

    def _edited(self, item: QListWidgetItem) -> None:
        if self._loading:
            return
        text = " ".join(item.text().split())
        if not text:
            self.phrases.takeItem(self.phrases.row(item))
        else:
            ok, msg = self._check([text])
            self._show_feedback(ok, msg)
            if not ok:
                cmd = self.command()
                self._loading = True
                self.phrases.clear()
                for p in cmd.phrases if cmd else []:
                    self._phrase_item(p)
                self._loading = False
                return
        self._save_phrases()

    def _show_feedback(self, ok: bool, msg: str) -> None:
        self.feedback.setObjectName("errorText" if not ok else "warnText")
        self.feedback.setStyleSheet(f"color: {PALETTE['error'] if not ok else PALETTE['warning']};")
        self.feedback.setText(msg)

    def _tag_phrases(self) -> None:
        from dudecmd.ui.widgets import phrase_modes

        cmd = self.command()
        phrase_modes.tag(self.phrases, cmd.phrase_modes if cmd else {})

    def _set_phrase_mode(self, phrase: str, mode: str) -> None:
        cmd = self._ensure_command()
        modes = dict(cmd.phrase_modes)
        if mode:
            modes[phrase] = mode
        else:
            modes.pop(phrase, None)
        cmd.phrase_modes = modes
        self._tag_phrases()
        self._commit()

    def _sticky_changed(self, on: bool) -> None:
        if self._loading or self.action_id is None:
            return
        cmd = self._ensure_command()
        cmd.sticky = on
        self._commit()

    def _save_phrases(self) -> None:
        from dudecmd.ui.widgets.phrase_modes import prune

        cmd = self._ensure_command()
        cmd.phrases = self._current_phrases()
        cmd.phrase_modes = prune(cmd.phrase_modes, cmd.phrases)
        self.remove_cmd.setVisible(True)
        self._commit()

    def _commit(self) -> None:
        self.service.commands_changed()
        self.changed.emit()

    # -- options --
    def _bind_changed(self) -> None:
        if self._loading or self.action_id is None:
            return
        cmd = self._ensure_command()
        cmd.bind_choice = self.bind_pick.currentData()
        self._commit()

    def _hold_changed(self, v: int) -> None:
        if self._loading or self.action_id is None:
            return
        cmd = self._ensure_command()
        cmd.hold_ms = v or None
        self._show_press(self.action, cmd)
        self._commit()

    def _reply_changed(self, value) -> None:
        if self.action_id is None:
            return
        cmd = self._ensure_command()
        cmd.reply = value
        self._commit()

    def _enabled_changed(self, on: bool) -> None:
        if self._loading or self.action_id is None:
            return
        cmd = self._ensure_command()
        cmd.enabled = on
        self._commit()

    def _remove_command(self) -> None:
        cmd = self.command()
        if cmd is None:
            return
        self.service.commands.remove(cmd.id)
        self.service.commands_changed()
        aid = self.action_id
        self.removed.emit(aid)
        self.changed.emit()
        if self.service.commands.mode == SPECIFIC:
            self.show_action(None)
        else:
            self.show_action(aid)

    # -- try it --
    def _try_down(self) -> None:
        if not self.service.try_start():
            self.try_result.setText("The speech model is still loading. Try again in a moment.")
            return
        self.try_result.setStyleSheet(f"color: {PALETTE['success']};")
        self.try_result.setText("Listening… let go when you're done.")

    def _try_up(self) -> None:
        aid = self.action_id

        def done(transcript, match):
            self.bridge.later(lambda: self._show_try(aid, transcript, match))

        if self.service.try_stop(done):
            self.try_result.setStyleSheet(f"color: {PALETTE['muted']};")
            self.try_result.setText("Recognizing…")
        elif self.service.engine is not None:
            self.try_result.setStyleSheet(f"color: {PALETTE['muted']};")
            self.try_result.setText("That was too short. Keep holding the button while you speak.")

    def _show_try(self, aid, transcript, match) -> None:
        if aid != self.action_id:
            return
        heard = transcript.text or "(nothing)"
        cmd = self.command()
        mine = cmd is not None and match.command_id == cmd.id
        if match.accepted and mine:
            color, verdict = PALETTE["success"], f"That works ({match.score:.0f}% match)"
        elif match.accepted:
            other = self._label_for_command(match.command_id)
            color, verdict = (
                PALETTE["error"],
                f"That would run {other} instead ({match.score:.0f}% match)",
            )
        elif mine or (match.command_id and cmd and match.command_id == cmd.id):
            color, verdict = PALETTE["warning"], f"Close, but not quite: {match.reason}"
        else:
            color, verdict = PALETTE["warning"], f"No match: {match.reason}"
        self.try_result.setStyleSheet(f"color: {color};")
        self.try_result.setText(f"Heard “{heard}” in {transcript.decode_ms:.0f} ms. {verdict}.")


# -- the tab -------------------------------------------------------------------------------


def _kv(name: str, w: QWidget, *, stretch: bool = False, first: bool = True) -> QWidget:
    """A row in the editor: a name on the left, its control beside it. With first=False
    the control comes first (a switch with a long name after it)."""
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(12)
    name_lbl = label(name, wrap=not first)
    name_lbl.setObjectName("kvName")
    if first:
        name_lbl.setFixedWidth(KV_NAME_W)
        lay.addWidget(name_lbl)
        lay.addWidget(w, 1 if stretch else 0)
        if not stretch:
            lay.addStretch(1)
    else:
        lay.addWidget(w, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(name_lbl, 1)
        name_lbl.setBuddy(w)
    box.setMinimumHeight(metrics.CTL)
    return box


class _Quiet(QLabel):
    """A message line that only takes room while it has something to say."""

    def __init__(self) -> None:
        super().__init__()
        self.setWordWrap(True)
        self.setVisible(False)

    def setText(self, text: str) -> None:  # noqa: N802
        super().setText(text)
        self.setVisible(bool(text))

    def clear(self) -> None:
        self.setText("")


EDITOR_FLOOR = 300  # the command editor's narrowest
KV_NAME_W = 92  # the name column of the editor's rows
CAT_WIDTH = 240  # the categories panel opens this wide, or as wide as its names need
EDITOR_WIDTH = 340  # the command editor opens this wide


class EditorDock(SideDock):
    """The command editor, docked on the right."""

    def __init__(self, editor: QWidget, parent=None) -> None:
        super().__init__(editor, "Command Editor", "right", parent)
        self.editor = editor


class CommandsTab(QWidget):
    counts_changed = Signal()

    FILTERS = (
        ("all", "All"),
        ("bound", "Current Keybinds"),
        ("has_phrases", "Has Commands"),
        ("no_phrases", "No Commands"),
        ("toggle", "Toggle"),
        ("unbound", "Unbound"),
    )
    COLUMN_WIDTHS = [320, 190, 96, 190]

    def __init__(self, service: VoiceService, bridge, parent=None, *, fill: bool = True) -> None:
        super().__init__(parent)
        self.service = service
        self.bridge = bridge
        ui = service.config["ui"]
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # No page title: the tab says where you are, and the command set's name is in the
        # status bar. Which actions are listed (the mapping) and Add sit over the list.
        self.mode_pick = QComboBox()
        for m in (SPECIFIC, STANDARD, TOTAL):
            self.mode_pick.addItem(MODE_NAMES[m], m)
        self.mode_pick.setToolTip(
            "Specific: only the actions you added.\n"
            "Standard: every action you have a keybind for.\n"
            "Total: every action in the game.\nYour commands are kept either way."
        )
        self.mode_pick.currentIndexChanged.connect(self._mode_changed)
        self.add_btn = QPushButton("Add Command")
        self.add_btn.setObjectName("primary")
        set_icon(self.add_btn, "plus")
        self.add_btn.clicked.connect(self.add_commands)

        split = DockSplitter()
        self.split = split
        self.categories = QTreeWidget()
        self.categories.setObjectName("categoryTree")
        self.categories.setProperty("flat", True)
        self.categories.setHeaderLabels(["Category", "Voiced"])
        hdr = self.categories.headerItem()
        hdr.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        tip = "Actions that have commands, out of the actions listed"
        hdr.setToolTip(0, tip)
        hdr.setToolTip(1, tip)
        ch = self.categories.header()
        ch.setStretchLastSection(False)
        # Names take the room left over; the counts are always shown in full.
        ch.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        ch.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)  # set in _fit_categories
        self.categories.itemSelectionChanged.connect(self.refresh)
        self.categories.setRootIsDecorated(False)
        self.categories.setIndentation(12)
        self.categories.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        style_tree(self.categories)
        self.categories.setItemDelegateForColumn(1, CountDelegate(self.categories))

        # Two ways to list the categories: grouped by what they're for, or as in the game.
        self.view = ui.get("category_view", CATEGORIZED)
        if self.view not in VIEWS:
            self.view = CATEGORIZED
        self.view_buttons = QButtonGroup(self)
        self.view_buttons.setExclusive(True)
        views_row = QWidget()
        views_row.setMinimumHeight(metrics.SUBBAR)
        views = QHBoxLayout(views_row)
        views.setContentsMargins(metrics.PAD, 6, metrics.PAD, 6)
        views.setSpacing(0)
        tips = {
            CATEGORIZED: "Actions grouped by what they're for, in alphabetical order",
            IN_GAME: "Categories in the same order as the in-game keybind menu",
        }
        for i, v in enumerate(VIEWS):
            b = QPushButton(VIEW_NAMES[v])
            b.setObjectName("segment")
            b.setProperty("edge", "first" if i == 0 else "last")
            b.setCheckable(True)
            b.setChecked(v == self.view)
            b.setToolTip(tips[v])
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _on=False, v=v: self.set_view(v))
            b.setMinimumHeight(metrics.CTL)
            self.view_buttons.addButton(b)
            views.addWidget(b, 1)
        join_segments(self.view_buttons)
        cat_body = QWidget()
        cbl = QVBoxLayout(cat_body)
        cbl.setContentsMargins(0, 0, 0, 0)
        cbl.setSpacing(0)
        cbl.addWidget(views_row)
        # Room that keeps the two header rows (Category | Voiced and Action | Binds | ...)
        # on one line, whatever sits above each list. See _align_headers.
        self._cat_gap = QWidget()
        self._cat_gap.setFixedHeight(0)
        cbl.addWidget(self._cat_gap)
        cbl.addWidget(self.categories, 1)
        self.cat_dock = SideDock(cat_body, "Categories", "left")
        self.cat_dock.toggled.connect(self._cat_dock_toggled)

        # Center: a heading row with the search, the mapping and Add; the filters under
        # it; then the list they filter. The rows line up with the panels beside it.
        center = QWidget()
        cl = QVBoxLayout(center)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search actions and commands…")
        self.search.addAction(theme_icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh)
        self.search.setMinimumWidth(120)
        self.count_label = label("", "muted")
        self.count_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        head = PaneHead()
        head.add(self.search, 1)
        head.add(self.mode_pick)
        head.add(self.count_label)
        head.lay.addSpacing(4)
        head.add(self.add_btn)
        for w in (self.search, self.mode_pick, self.add_btn):
            w.setMinimumHeight(metrics.CTL)
        self.head = head
        cl.addWidget(head)
        self.filters = ChipBar(list(self.FILTERS), ui.get("filter_order"), ui.get("filter", "all"))
        self.filters.changed.connect(self._filter_changed)
        self.filters.reordered.connect(self._filters_moved)
        self.actions = GroupTree()
        self.actions.setHeader(ColumnHeader(self.actions))
        self.actions.setHeaderLabels(["Action", "Binds", "Status", "Commands"])
        style_tree(self.actions, binds=1, status=2)
        self.actions.setItemDelegateForColumn(0, GroupRowDelegate(self.actions))
        self.actions.folded.connect(self._folded)
        h = self.actions.header()
        # The action name takes whatever room is left, so every column always fits and
        # there's never a sideways scroll bar. The other columns can be dragged wider.
        h.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        h.setStretchLastSection(False)
        h.setMinimumSectionSize(40)
        self.actions.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        widths = ui.get("action_columns") or self.COLUMN_WIDTHS
        # Saved widths from older versions may be anything: keep each column sensible.
        limits = {1: (80, 480), 2: (60, 280), 3: (120, 520)}
        hfm = h.fontMetrics()
        for i, w in enumerate(widths[:4]):
            if i:
                lo, hi = limits[i]
                # Never narrower than its heading, with its padding and the divider.
                title = self.actions.headerItem().text(i).upper()
                lo = max(lo, hfm.horizontalAdvance(title) + 40)
                if i == 2:  # the longest status, after its dot
                    lo = max(lo, self.actions.fontMetrics().horizontalAdvance("! Needs Key") + 34)
                self.actions.setColumnWidth(i, max(lo, min(hi, int(w))))
        # Shown as Action, Binds, Commands, Status: what you say before whether it can run.
        # (Kept as columns 0-3 underneath, so saved widths and hidden columns still fit.)
        h.moveSection(h.visualIndex(3), 2)
        h.sectionResized.connect(self._column_resized)
        # Binds, Status and Commands can be hidden; the action name always shows.
        self.columns_btn = ColumnsButton(self.actions, [1, 3, 2], ui.get("hidden_columns"))
        self.columns_btn.changed.connect(self._columns_changed)
        chips = QWidget()
        chips.setObjectName("chipRow")
        chips.setMinimumHeight(metrics.SUBBAR)
        crl = QHBoxLayout(chips)
        crl.setContentsMargins(metrics.PAD, 4, metrics.PAD - 4, 4)
        crl.setSpacing(metrics.GAP)
        crl.addWidget(self.filters, 1, Qt.AlignmentFlag.AlignVCenter)
        # Under the Unbound filter: give many of them a keybind at once.
        self.bind_many_btn = QPushButton("Bind Unbound Actions")
        set_icon(self.bind_many_btn, "keyboard")
        self.bind_many_btn.clicked.connect(self.bind_unbound)
        self.bind_many_btn.setVisible(self.filters.current() == "unbound")
        crl.addWidget(self.bind_many_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        crl.addWidget(self.columns_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        cl.addWidget(chips)
        self.actions.itemSelectionChanged.connect(self._selected)
        self.empty = label("", "muted", wrap=True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.empty.setMargin(30)
        # The list and the empty message take the same space, so the search bar and the
        # filters stay pinned to the top whichever one shows.
        self._act_gap = QWidget()
        self._act_gap.setFixedHeight(0)
        cl.addWidget(self._act_gap)
        cl.addWidget(self.actions, 1)
        cl.addWidget(self.empty, 1)

        self.editor = CommandEditor(service, bridge)
        self.editor.reserve_full_width()  # picking something won't widen it
        self.editor.changed.connect(self._edited)
        self.editor.removed.connect(lambda _aid: self.refresh(keep_scroll=True))

        self.dock = EditorDock(self.editor)
        self.dock.toggled.connect(self._dock_toggled)
        split.add_dock(self.cat_dock, CAT_WIDTH)
        split.addWidget(center)
        split.add_dock(self.dock, EDITOR_WIDTH)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setStretchFactor(2, 0)
        outer.addWidget(split, 1)
        if ui.get("editor_hidden"):
            self.dock.set_shown(False)
        if ui.get("categories_hidden"):
            self.cat_dock.set_shown(False)
        strip = VerticalTab.WIDTH
        split.setSizes(
            [
                CAT_WIDTH if self.cat_dock.shown else strip,
                660,
                EDITOR_WIDTH if self.dock.shown else strip,
            ]
        )
        self._watch_layout()
        if fill:
            self.reload()

    # -- the two header rows stay level --
    def _watch_layout(self) -> None:
        for w in (self.categories, self.actions, self.filters, self.cat_dock):
            w.installEventFilter(self)

    def eventFilter(self, obj, event):  # noqa: N802 - Qt override
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Show):
            QTimer.singleShot(0, self._align_headers)
        return super().eventFilter(obj, event)

    def _align_headers(self) -> None:
        """Pad whichever list starts higher, so its header lines up with the other's.

        Measured at the top of each spacer, which only depends on what's above it (never
        on its own height), so the padding settles at once instead of feeding back."""
        if not (self.categories.isVisible() and self.actions.isVisible()):
            return

        def header_top(gap: QWidget, tree: QTreeWidget) -> int:
            """Where the header would be with no padding: the spacer's top, the layout's
            spacing after it, and where the header sits inside its list."""
            spacing = max(0, gap.parentWidget().layout().spacing())
            inside = tree.header().mapTo(tree, QPoint(0, 0)).y()
            return gap.mapTo(self, QPoint(0, 0)).y() + spacing + inside

        top_c = header_top(self._cat_gap, self.categories)
        top_a = header_top(self._act_gap, self.actions)
        cat = min(120, max(0, top_a - top_c))  # capped, in case of a mid-layout reading
        act = min(120, max(0, top_c - top_a))
        if (cat, act) != (self._cat_gap.height(), self._act_gap.height()):
            self._cat_gap.setFixedHeight(cat)
            self._act_gap.setFixedHeight(act)

    def _folded(self, key: str, folded: bool) -> None:
        """Remember which groups are folded, per view."""
        ui = self.service.config["ui"]
        keep = [k for k in ui.get("folded_groups", []) if k != f"{self.view}:{key}"]
        if folded:
            keep.append(f"{self.view}:{key}")
        ui["folded_groups"] = keep

    def _dock_toggled(self, shown: bool) -> None:
        self.service.config["ui"]["editor_hidden"] = not shown

    def _cat_dock_toggled(self, shown: bool) -> None:
        self.service.config["ui"]["categories_hidden"] = not shown

    def set_view(self, view: str) -> None:
        """Switch between the Categorized View and the In-Game View."""
        if view not in VIEWS:
            return
        for b in self.view_buttons.buttons():
            b.setChecked(b.text() == VIEW_NAMES[view])
        if view == self.view:
            return
        self.view = view
        self.service.config["ui"]["category_view"] = view
        self.categories.blockSignals(True)
        self.categories.clear()  # the old view's selection means nothing in the new one
        self.categories.blockSignals(False)
        self._fill_categories()
        self.refresh()

    # -- settings remembered between runs --
    def _column_resized(self, *_args) -> None:
        self.service.config["ui"]["action_columns"] = [
            self.actions.columnWidth(i) for i in range(4)
        ]

    def _columns_changed(self, hidden: list[str]) -> None:
        self.service.config["ui"]["hidden_columns"] = hidden

    def _filter_changed(self, key: str) -> None:
        self.service.config["ui"]["filter"] = key
        self.bind_many_btn.setVisible(key == "unbound")
        self.refresh()

    def unbound_actions(self) -> list[Action]:
        return [a for a in self.service.index.actions if a.status == STATUS_UNBOUND]

    def bind_unbound(self) -> None:
        from dudecmd.ui.suggest_dialog import bind_many

        voiced = {c.action_id for c in self.service.commands.commands if c.phrases}
        told = bind_many(self.window(), self.service, self.unbound_actions(), voiced)
        if told is None:
            return
        win = self.window()
        if hasattr(win, "show_undoable"):
            win.show_undoable(told.text, told.undo, told.button)
        else:
            self.service.message(told.text)
        self.editor.show_action(self.editor.action_id)

    def _filters_moved(self, order: list[str]) -> None:
        self.service.config["ui"]["filter_order"] = order

    # -- data --
    def reload(self) -> None:
        """Index or command set changed: rebuild everything."""
        cs = self.service.commands
        self.count_label.setToolTip(f"{MODE_NAMES.get(cs.mode, cs.mode)}: {MODE_HINT[cs.mode]}")
        self.mode_pick.blockSignals(True)
        self.mode_pick.setCurrentIndex(self.mode_pick.findData(cs.mode))
        self.mode_pick.blockSignals(False)
        self._fill_categories()
        self.refresh(keep_scroll=True)
        self.editor.show_action(self.editor.action_id)

    def _universe(self) -> list[tuple[str, Action | None, Command | None]]:
        """(action id, action, command) rows the current mode shows, before filters."""
        mode = self.service.commands.mode
        cmds = {c.action_id: c for c in self.service.commands.commands}
        actions = self.service.index.actions
        if mode == TOTAL:
            rows = [(a.id, a, cmds.get(a.id)) for a in actions]
        elif mode == STANDARD:
            # Everything you have a bind for, plus anything you gave phrases to.
            rows = [
                (a.id, a, cmds.get(a.id))
                for a in actions
                if a.status != STATUS_UNBOUND or a.id in cmds
            ]
        else:
            by_id = {a.id: a for a in actions}
            order = {a.id: i for i, a in enumerate(actions)}
            rows = [(c.action_id, by_id.get(c.action_id), c) for c in cmds.values()]
            rows.sort(key=lambda r: order.get(r[0], 1 << 30))
            return rows
        known = {a.id for a in actions}
        rows += [(c.action_id, None, c) for c in cmds.values() if c.action_id not in known]
        return rows

    def _fill_categories(self) -> None:
        sel = self._selected_category()
        scroll = self.categories.verticalScrollBar().value()
        self.categories.blockSignals(True)
        self.categories.clear()
        rows = ordered(self._universe(), self.view)
        total_with = sum(1 for _, _, c in rows if c and c.phrases)
        everything = QTreeWidgetItem(self.categories, ["All", f"{total_with} / {len(rows)}"])
        everything.setData(0, ID_ROLE, ("all",))
        everything.setToolTip(1, "Actions with commands / actions listed")
        groups: dict[str, QTreeWidgetItem] = {}
        subs: dict[tuple, QTreeWidgetItem] = {}
        counts: dict[tuple, list[int]] = {}
        for _aid, a, c in rows:
            g, cat = heading(a, self.view) if a else (MISSING_GROUP, MISSING_GROUP)
            for key in ((g,), (g, cat)):
                n = counts.setdefault(key, [0, 0])
                n[1] += 1
                if c and c.phrases:
                    n[0] += 1
            if g not in groups:
                groups[g] = QTreeWidgetItem(self.categories, [g, ""])
                groups[g].setData(0, ID_ROLE, (g,))
            if cat != g and (g, cat) not in subs:
                subs[(g, cat)] = QTreeWidgetItem(groups[g], [cat, ""])
                subs[(g, cat)].setData(0, ID_ROLE, (g, cat))
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        muted = QBrush(QColor(PALETTE["muted"]))
        lit = QBrush(QColor(PALETTE["accent_light"]))
        everything.setTextAlignment(1, right)
        everything.setForeground(1, lit if total_with else muted)
        everything.setData(1, COUNT_ROLE, (total_with, len(rows)))
        for node in [*groups.values(), *subs.values()]:
            key = node.data(0, ID_ROLE)
            if key in counts:
                n = counts[key]
                node.setText(1, f"{n[0]} / {n[1]}")
                node.setTextAlignment(1, right)
                node.setForeground(1, lit if n[0] else muted)
                node.setData(1, COUNT_ROLE, (n[0], n[1]))
                node.setToolTip(1, f"{n[0]} of {n[1]} actions have commands")
            node.setToolTip(0, node.text(0))
        self._fit_categories()
        target = None
        if sel:
            target = groups.get(sel[0]) if len(sel) == 1 else subs.get(tuple(sel))
        # Callers that need the action list rebuilt call refresh() themselves.
        self.categories.setCurrentItem(target or everything)
        self.categories.blockSignals(False)
        self.categories.verticalScrollBar().setValue(scroll)

    def _fit_categories(self) -> None:
        """The categories panel is always wide enough to show every name and count in
        full ("Shields and Countermeasures" included), at any text size."""
        t = self.categories
        fm = t.fontMetrics()
        bold = t.font()
        bold.setBold(True)
        fb = QFontMetrics(bold)
        names = counts = 0
        it = QTreeWidgetItemIterator(t)
        while it.value():
            item = it.value()
            depth = 0
            p = item.parent()
            while p is not None:
                depth += 1
                p = p.parent()
            names = max(names, fm.horizontalAdvance(item.text(0)) + depth * t.indentation())
            n = item.data(1, COUNT_ROLE)
            if n:
                counts = max(
                    counts, fb.horizontalAdvance(str(n[0])) + fm.horizontalAdvance(f" / {n[1]}")
                )
            it += 1
        # The headings are small capitals in their own font, and can be the wider ones.
        hf = QFontMetrics(t.header().font())
        head = t.headerItem()
        names = max(names, hf.horizontalAdvance(head.text(0).upper()) + 4)
        counts = max(counts, hf.horizontalAdvance(head.text(1).upper()) + 4)
        # The counts column is exactly as wide as its widest line plus the gap before it.
        t.header().resizeSection(1, counts + 2 * metrics.PAD)
        # 16 px in from the edge, 16 px between the columns, 16 px out to the edge, and
        # room for the scroll bar.
        need = metrics.PAD + names + 2 * metrics.PAD + counts + metrics.PAD + 10
        if t.minimumWidth() != need:
            t.setMinimumWidth(need)
            self.split._docks[self.cat_dock] = max(self.split._docks[self.cat_dock], need + 4)

    def _selected_category(self):
        items = self.categories.selectedItems()
        return items[0].data(0, ID_ROLE) if items else None

    def _passes(self, a: Action | None, c: Command | None, words: list[str], cat) -> bool:
        if a is None:
            hay = (c.action_id if c else "").lower() + " " + " ".join(c.phrases if c else [])
            g = catn = MISSING_GROUP
            status = MISSING
        else:
            g, catn = heading(a, self.view)
            hay = f"{a.label} {a.category} {g} {a.name}".lower()
            if c:
                hay += " " + " ".join(c.phrases).lower()
            status = a.status
        if cat and cat != ("all",):
            if cat[0] != g or (len(cat) > 1 and cat[1] != catn):
                return False
        if words and not all(w in hay for w in words):
            return False
        f = self.filters.current()
        has = bool(c and c.phrases)
        return {
            "all": True,
            "bound": status in (STATUS_READY, STATUS_JOYSTICK_ONLY),
            "has_phrases": has,
            "no_phrases": not has,
            "toggle": is_toggle(a, c),
            "unbound": status == STATUS_UNBOUND,
        }.get(f, True)

    def _is_new(self, a: Action) -> bool:
        return a.is_new and a.id not in set(self.service.config["ui"].get("seen_new", []))

    def refresh(self, *_args, keep_scroll: bool = False) -> None:
        """Rebuild the action list. keep_scroll: the list's contents only changed in place
        (a command removed, binds reloaded), so stay where the user was."""
        words = self.search.text().lower().split()
        cat = self._selected_category()
        current = self.editor.action_id
        scroll = self.actions.verticalScrollBar().value()
        self.actions.blockSignals(True)
        self.actions.clear()
        muted = QBrush(QColor(PALETTE["muted"]))
        from dudecmd.ui.access import simple_mode, symbols_on

        symbols = symbols_on(self.service.config)
        self.mode_pick.setVisible(not simple_mode(self.service.config))
        parents: dict[tuple, QTreeWidgetItem] = {}
        from collections import defaultdict

        tally: dict[tuple, list[int]] = defaultdict(lambda: [0, 0])  # (voiced, listed)
        shown = 0
        select_item = None
        rows = ordered(self._universe(), self.view)
        for aid, a, c in rows:
            if not self._passes(a, c, words, cat):
                continue
            g, catn = heading(a, self.view) if a else (MISSING_GROUP, MISSING_GROUP)
            parent = parents.get((g,))
            if parent is None:
                parent = parents[(g,)] = self._group_item(self.actions, g, g)
            tally[(g,)][1] += 1
            if catn != g:
                sub = parents.get((g, catn))
                if sub is None:
                    sub = parents[(g, catn)] = self._group_item(parent, catn, f"{g}/{catn}")
                tally[(g, catn)][1] += 1
                parent = sub
            if c and c.phrases:
                tally[(g,)][0] += 1
                if catn != g:
                    tally[(g, catn)][0] += 1
            name = a.label if a else aid
            tags = []
            if is_toggle(a, c):
                tags.append("⇄")
            if a and self._is_new(a):
                tags.append("NEW")
            if c and not c.enabled:
                tags.append("off")
            if tags:
                name += "   " + " ".join(tags)
            binds, all_binds = self._bind_text(a)
            status = STATUS_TEXT.get(a.status, a.status) if a else "Missing action"
            if symbols:
                st0 = a.status if a else MISSING
                mark = {STATUS_READY: "✓", STATUS_JOYSTICK_ONLY: "!", MISSING: "✕"}
                status = f"{mark.get(st0, '–')} {status}"
            n = len(c.phrases) if c else 0
            it = QTreeWidgetItem(parent, [name, binds, status, phrase_text(c)])
            if n:
                it.setToolTip(3, "\n".join(c.phrases))
            it.setData(0, ID_ROLE, aid)
            it.setToolTip(1, all_binds)
            it.setToolTip(0, f"{name}\nCommands: {', '.join(c.phrases)}" if n else name)
            st = a.status if a else MISSING
            it.setForeground(2, QBrush(QColor(status_color(st))))
            if st == STATUS_UNBOUND:
                for col in (0, 1, 3):
                    it.setForeground(col, muted)
            elif st == STATUS_JOYSTICK_ONLY:
                it.setToolTip(2, JOYSTICK_NOTE)
            if aid == current:
                select_item = it
            shown += 1
        # Folded groups stay folded, except while searching: then everything that matches
        # shows.
        folded = set(self.service.config["ui"].get("folded_groups", []))
        for key, item in parents.items():
            item.setData(0, COUNT_ROLE, tuple(tally[key]))
            gkey = item.data(0, GROUP_ROLE)
            item.setExpanded(bool(words) or f"{self.view}:{gkey}" not in folded)
        if select_item is not None:
            p = select_item.parent()
            while p is not None:  # the picked action is never hidden in a fold
                p.setExpanded(True)
                p = p.parent()
            self.actions.setCurrentItem(select_item)
        self.actions.blockSignals(False)
        if keep_scroll:
            self.actions.verticalScrollBar().setValue(scroll)
        total = len(rows)
        self.count_label.setText(f"{shown} of {total}")
        if not self.service.index.actions:
            msg = (
                "Your keybinds haven't been loaded yet. Open Settings › General and add "
                "your Star Citizen LIVE folder (…\\StarCitizen\\LIVE, the one with Data.p4k)."
            )
        elif self.service.commands.mode == SPECIFIC and total == 0:
            msg = (
                "You haven't added any commands yet.\nClick “Add Command” to pick the game "
                "actions you want to control by voice."
            )
        elif shown == 0:
            msg = "Nothing matches the search or filter."
        else:
            msg = ""
        self.empty.setText(msg)
        self.empty.setVisible(bool(msg))
        self.actions.setVisible(shown > 0)

    @staticmethod
    def _group_item(parent, name: str, key: str) -> QTreeWidgetItem:
        """A heading row in the action list: drawn by GroupRowDelegate, folds on click."""
        item = QTreeWidgetItem(parent, [name])
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        item.setFirstColumnSpanned(True)
        item.setData(0, GROUP_ROLE, key)
        item.setToolTip(0, f"{name}: click to fold or unfold")
        return item

    def _bind_text(self, a: Action | None) -> tuple[str, str]:
        """Short text for the list (the bind voice will press) and the full list as tooltip."""
        if a is None:
            return "", ""
        devices = self.service.index.devices
        full = "\n".join(badge(b, devices) for b in a.binds)
        usable = self.service.voice_binds(a)
        shown = usable or a.binds
        if not shown:
            return "", ""
        text = badge(shown[0], devices)
        if len(a.binds) > 1:
            text += f"  +{len(a.binds) - 1}"
        return text, full

    def _selected(self) -> None:
        items = self.actions.selectedItems()
        aid = items[0].data(0, ID_ROLE) if items else None
        if not aid:
            return
        self.editor.show_action(aid)
        a = self.service.action(aid)
        if a and a.is_new:
            seen = self.service.config["ui"].setdefault("seen_new", [])
            if aid not in seen:
                seen.append(aid)

    def _edited(self) -> None:
        # Update the row's phrase count without rebuilding the whole tree.
        items = self.actions.selectedItems()
        c = self.editor.command()
        if items and c is not None:
            n = len(c.phrases)
            items[0].setText(3, phrase_text(c))
            items[0].setToolTip(3, "\n".join(c.phrases))
            name = items[0].text(0)
            items[0].setToolTip(0, f"{name}\nCommands: {', '.join(c.phrases)}" if n else name)
        self._fill_categories()
        self.counts_changed.emit()

    def _mode_changed(self) -> None:
        mode = self.mode_pick.currentData()
        cs = self.service.commands
        if mode == cs.mode:
            return
        cs.mode = mode
        if mode == SPECIFIC:
            # Keep only commands that do something; empty ones were just clicks.
            cs.commands = [c for c in cs.commands if c.phrases]
        self.service.commands_changed()
        self.reload()

    def reveal(self, action_id: str) -> None:
        """Clear the search and filters, then select this action and open it."""
        self.filters.set_current("all")
        self.search.clear()
        if self.categories.topLevelItemCount():
            self.categories.setCurrentItem(self.categories.topLevelItem(0))
        self.editor.action_id = action_id
        self.refresh()
        self.editor.show_action(action_id)
        self.dock.set_shown(True)
        items = self.actions.selectedItems()
        if items:
            self.actions.scrollToItem(items[0])

    def add_commands(self) -> None:
        if not self.service.index.actions:
            self.empty.setText("Load your keybinds first in Settings › General.")
            return
        dlg = ActionPicker(self.service, self, view=self.view)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        chosen = dlg.chosen()
        if not chosen:
            return
        for aid in chosen:
            self.service.commands.add(aid)
        self.service.commands_changed()
        # Show the new ones: clear the search and filter that could hide them.
        self.filters.set_current("all")
        self.search.clear()
        self.editor.action_id = chosen[0]
        self._fill_categories()
        self.refresh()
        self.editor.show_action(chosen[0])
        self.editor.new_phrase.setFocus()
        self.counts_changed.emit()
