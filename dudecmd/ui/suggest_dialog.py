"""Suggest a Keybind (spec Epic A, A5): pick a free keyboard bind for an action, then pick
how to add it (asked every time), change the keybinds or save a layout file."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QRadioButton,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from dudecmd.binds.combo import Combo
from dudecmd.binds.session import DIRECT, LAYOUT, BindSession
from dudecmd.binds.suggest import HANDS, VOICE, Suggestion
from dudecmd.importer.model import Action
from dudecmd.ui.widgets.common import FlowLayout, join_segments, label

PURPOSES = (
    (HANDS, "Hands", "You'll press it yourself, so it should be easy to reach."),
    (
        VOICE,
        "Voice & Macro Pad",
        "Only voice commands and the Macro Pad press it, so it can be a combo nobody "
        "presses by accident.",
    ),
)
# Suggestions favor keys voice commands and the Macro Pad press for you. Someone who'll
# press it by hand all the time may want a key of their own.
BY_HAND = (
    "Pressing it yourself a lot, not just by voice or the Macro Pad? Choose a key that "
    "suits your hands, or bind it yourself in Star Citizen's keybinding options."
)
HOW = {
    DIRECT: (
        "Change My Keybinds",
        "NOVA adds it to your keybinds and keeps a backup, so you can put them back.",
    ),
    LAYOUT: (
        "Save a Layout File",
        "Your keybinds stay as they are. You get a new layout with this keybind added, to "
        "load in Star Citizen's keybinding options.",
    ),
}


def _segments(options, on_pick) -> tuple[QHBoxLayout, QButtonGroup, dict]:
    lay = QHBoxLayout()
    lay.setSpacing(0)
    group = QButtonGroup()
    buttons = {}
    for i, (key, text, tip) in enumerate(options):
        b = QPushButton(text.replace("&", "&&"))  # a lone & would mark a shortcut key
        b.setObjectName("segment")
        b.setProperty("edge", "first" if i == 0 else "last")
        b.setCheckable(True)
        b.setMinimumHeight(30)  # segments have no height of their own
        b.setToolTip(tip)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.toggled.connect(lambda on, k=key: on and on_pick(k))
        group.addButton(b)
        lay.addWidget(b, 1)
        buttons[key] = b
    join_segments(group)
    return lay, group, buttons


class SuggestDialog(QDialog):
    """Suggestions for one action, or your own key, then Add Keybind."""

    def __init__(
        self, session: BindSession, action: Action, *, game_running: bool = False, parent=None
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.action = session.action(action.id) or action
        self.partner = session.unbound_partner(self.action)
        self.purpose = HANDS
        self.picked: Combo | None = None
        self.partner_combo: Combo | None = None
        self.own: Combo | None = None
        self.setWindowTitle("Suggest a Keybind")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 14)
        lay.setSpacing(10)
        lay.addWidget(label("Suggest a Keybind", "title"))
        lay.addWidget(
            label(
                f"A free keyboard bind for {self.action.label}. Voice commands press it for "
                "you once it's added.",
                "subtitle",
                wrap=True,
            )
        )

        lay.addWidget(label("Who Presses It", "section"))
        seg, self._purpose_group, self.purpose_buttons = _segments(PURPOSES, self._set_purpose)
        lay.addLayout(seg)

        lay.addWidget(label("Suggestions", "section"))
        self.chips_box = QWidget()
        self.chips = FlowLayout(self.chips_box)
        self.chips.setContentsMargins(0, 0, 0, 0)
        self.chip_group = QButtonGroup(self)
        self.chip_group.setExclusive(True)
        lay.addWidget(self.chips_box)
        self.why = label("", "muted", wrap=True)
        lay.addWidget(self.why)
        self.pair_note = label("", "muted", wrap=True)
        lay.addWidget(self.pair_note)
        self.empty = label("No free keys fit. Choose another key yourself.", "muted", wrap=True)
        lay.addWidget(self.empty)

        own_row = QHBoxLayout()
        self.choose = QPushButton("Choose Another Key")
        self.choose.clicked.connect(self._choose_key)
        own_row.addWidget(self.choose)
        own_row.addStretch(1)
        lay.addLayout(own_row)
        self.warn = label("", "warnText", wrap=True)
        self.warn.setVisible(False)
        lay.addWidget(self.warn)
        self.by_hand = label(BY_HAND, "muted", wrap=True)
        lay.addWidget(self.by_hand)

        if game_running:
            lay.addWidget(
                label(
                    "NOVA cannot write to the game's active keybinds while the game "
                    "is running. Close the game before proceeding.",
                    "muted",
                    wrap=True,
                )
            )

        buttons = QDialogButtonBox()
        self.ok = buttons.addButton("Add Keybind", QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok.setObjectName("primary")
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addStretch(1)
        lay.addWidget(buttons)
        self.purpose_buttons[HANDS].setChecked(True)

    # -- suggestions --
    def _set_purpose(self, purpose: str) -> None:
        self.purpose = purpose
        self._fill()

    def _suggestions(self) -> list[tuple[Suggestion, Suggestion | None]]:
        if self.partner is not None:
            pairs = self.session.suggester.suggest_pair(
                self.action, self.partner, self.purpose, limit=5
            )
            if pairs:
                return list(pairs)
        return [(s, None) for s in self.session.suggest(self.action, self.purpose)]

    def _fill(self) -> None:
        for b in self.chip_group.buttons():
            self.chip_group.removeButton(b)
            b.hide()
            b.deleteLater()
        while self.chips.count():
            self.chips.takeAt(0)
        found = self._suggestions()
        if self.own is not None:
            found.insert(0, (Suggestion(self.own, None, 0, ("Your pick",)), None))
        for i, (s, other) in enumerate(found):
            text = s.combo.label() + (f"  /  {other.combo.label()}" if other else "")
            b = QPushButton(text)
            b.setObjectName("chip")
            b.setCheckable(True)
            b.setToolTip(" · ".join(s.reasons))
            b.toggled.connect(lambda on, s=s, o=other: on and self._pick(s, o))
            self.chip_group.addButton(b)
            self.chips.addWidget(b)
            if i == 0:
                b.setChecked(True)
        self.empty.setVisible(not found)
        if not found:
            self._pick(None, None)

    def _pick(self, s: Suggestion | None, other: Suggestion | None) -> None:
        self.picked = s.combo if s else None
        self.partner_combo = other.combo if other else None
        reasons = list(s.reasons) if s else []
        if other is not None and reasons:
            reasons = reasons[1:]  # "Next to ..." says what the pair note below says
        self.why.setText(" · ".join(reasons))
        self.why.setVisible(bool(self.why.text()))
        if self.partner is not None and other is not None:
            self.pair_note.setText(
                f"{self.partner.label} gets {other.combo.label()}, so the pair sits together."
            )
        else:
            self.pair_note.setText("")
        self.pair_note.setVisible(bool(self.pair_note.text()))
        problem = self.session.problem(self.picked, self.action) if self.picked else None
        self.warn.setText(f"⚠ {problem}" if problem else "")
        self.warn.setVisible(bool(problem))
        self.ok.setEnabled(self.picked is not None and not problem)

    def _choose_key(self) -> None:
        from dudecmd.ui.widgets.triggers import TriggerDialog

        dlg = TriggerDialog(
            self,
            title="Choose a Key",
            what="Press the key you want, with any modifiers.",
            keys_only=True,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_text:
            return
        text = dlg.result_text
        if text.startswith("mouse"):
            self.warn.setText("⚠ Pick a keyboard key. Mouse buttons can be bound in the game.")
            self.warn.setVisible(True)
            return
        self.own = Combo.parse(text)
        self._fill()  # puts it first and picks it

    # -- result --
    def changes(self):
        out = [self.session.change(self.action, self.picked)]
        if self.partner is not None and self.partner_combo is not None:
            out.append(self.session.change(self.partner, self.partner_combo))
        return out

    def summary(self) -> str:
        n = len(self.changes())
        return f"Added {n} keybind{'s' if n != 1 else ''}"


GAME_OPEN = (  # the owner's wording
    "⚠ NOVA cannot write to the game's active keybinds while the game is "
    "running. Close the game before proceeding."
)


class HowDialog(QDialog):
    """Ask every time: change the keybinds, or save a layout file. While Star Citizen is
    running, changing the keybinds is off (the game writes over them as it closes); it
    comes back on by itself once the game closes."""

    def __init__(self, parent=None, default_name: str = "NOVA", folder=None,
                 running: Callable[[], bool] | None = None) -> None:  # fmt: skip
        super().__init__(parent)
        if running is None:
            from dudecmd import system

            running = system.game_running
        self._running = running
        self.game_open = False
        self.setWindowTitle("Add Keybind")
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 14)
        lay.setSpacing(10)
        lay.addWidget(label("How Do You Want to Add It?", "title"))
        self.group = QButtonGroup(self)
        self.buttons: dict[str, QRadioButton] = {}
        for key, (title, text) in HOW.items():
            box = QFrame()
            box.setObjectName("panel")
            bl = QVBoxLayout(box)
            rb = QRadioButton(title)
            rb.setStyleSheet("font-weight: 600;")
            rb.toggled.connect(self._update)
            self.group.addButton(rb)
            self.buttons[key] = rb
            bl.addWidget(rb)
            bl.addWidget(label(text, "muted", wrap=True))
            if key == DIRECT:
                self.game_note = label(GAME_OPEN, "warnText", wrap=True)
                self.game_note.hide()
                bl.addWidget(self.game_note)
            if key == LAYOUT:
                self.name = QLineEdit(default_name)
                self.name.setPlaceholderText("Layout name")
                self.name.textChanged.connect(self._update)
                bl.addWidget(self.name)
                if folder is not None:  # say where it goes, so it can be found later
                    where = label(f"Saved in {Path(folder)}", "muted", wrap=True)
                    where.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                    bl.addWidget(where)
            lay.addWidget(box)
        buttons = QDialogButtonBox()
        self.ok = buttons.addButton("Add", QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok.setObjectName("primary")
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addStretch(1)
        lay.addWidget(buttons)
        self.check_game()
        from PySide6.QtCore import QTimer

        self._watch = QTimer(self)  # the game closing turns it back on, no click needed
        self._watch.setInterval(2000)
        self._watch.timeout.connect(self.check_game)
        self._watch.start()

    def how(self) -> str | None:
        return next((k for k, b in self.buttons.items() if b.isChecked()), None)

    def check_game(self) -> None:
        try:
            self.game_open = bool(self._running())
        except Exception:  # can't tell: the writer checks again before it writes
            self.game_open = False
        direct = self.buttons[DIRECT]
        if self.game_open and direct.isChecked():
            self.group.setExclusive(False)
            direct.setChecked(False)
            self.group.setExclusive(True)
        direct.setEnabled(not self.game_open)
        self.game_note.setVisible(self.game_open)
        self._update()

    def accept(self) -> None:
        self.check_game()  # the game may have started while this was open
        if self.how() is None:
            return
        super().accept()

    def _update(self, *_args) -> None:
        how = self.how()
        self.name.setEnabled(how == LAYOUT)
        self.ok.setEnabled(how is not None and (how != LAYOUT or bool(self.name.text().strip())))


class BindManyDialog(QDialog):
    """Bind Unbound Actions (A6): pick actions, pick who presses them, check the keys."""

    def __init__(
        self, session: BindSession, actions: list[Action], voiced: set[str], parent=None
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.all = actions
        self.picked: dict[str, Combo | None] = {}
        self.purpose = HANDS
        self.setWindowTitle("Bind Unbound Actions")
        self.resize(560, 600)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 14)
        lay.setSpacing(10)
        self.title = label("Bind Unbound Actions", "title")
        lay.addWidget(self.title)
        self.subtitle = label("", "subtitle", wrap=True)
        lay.addWidget(self.subtitle)
        self.pages = QStackedWidget()
        lay.addWidget(self.pages, 1)

        # 1: which actions, and who presses them.
        pick = QWidget()
        pl = QVBoxLayout(pick)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(10)
        pl.addWidget(label("Who Presses Them", "section"))
        seg, self._purpose_group, self.purpose_buttons = _segments(PURPOSES, self._set_purpose)
        pl.addLayout(seg)
        pl.addWidget(label("Actions", "section"))
        self.list = QListWidget()
        self.list.setObjectName("keyList")
        for a in actions:
            it = QListWidgetItem(a.label)
            it.setData(Qt.ItemDataRole.UserRole, a.id)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if a.id in voiced else Qt.CheckState.Unchecked)
            self.list.addItem(it)
        self.list.itemChanged.connect(lambda _it: self._update())
        pl.addWidget(self.list, 1)
        self.pages.addWidget(pick)

        # 2: the keys, each one changeable.
        review = QWidget()
        rl = QVBoxLayout(review)
        rl.setContentsMargins(0, 0, 0, 0)
        self.table = QTreeWidget()
        self.table.setObjectName("keyList")
        self.table.setHeaderLabels(["Action", "Keybind"])
        self.table.setRootIsDecorated(False)
        self.table.header().setStretchLastSection(False)
        self.table.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemDoubleClicked.connect(lambda it, _c: self._change(it))
        rl.addWidget(self.table, 1)
        own = QHBoxLayout()
        self.change_btn = QPushButton("Choose Another Key")
        self.change_btn.clicked.connect(lambda: self._change(self.table.currentItem()))
        own.addWidget(self.change_btn)
        own.addStretch(1)
        rl.addLayout(own)
        self.warn = label("", "warnText", wrap=True)
        self.warn.setVisible(False)
        rl.addWidget(self.warn)
        self.by_hand = label(BY_HAND, "muted", wrap=True)
        rl.addWidget(self.by_hand)
        self.pages.addWidget(review)

        buttons = QDialogButtonBox()
        self.back = buttons.addButton("Back", QDialogButtonBox.ButtonRole.ResetRole)
        self.back.clicked.connect(lambda: self._go(0))
        self.next = buttons.addButton("Next", QDialogButtonBox.ButtonRole.ActionRole)
        self.next.setObjectName("primary")
        self.next.clicked.connect(self._next)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.purpose_buttons[HANDS].setChecked(True)
        self._go(0)

    def chosen(self) -> list[Action]:
        ids = {
            self.list.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.list.count())
            if self.list.item(i).checkState() == Qt.CheckState.Checked
        }
        return [a for a in self.all if a.id in ids]

    def _set_purpose(self, purpose: str) -> None:
        self.purpose = purpose

    def _go(self, page: int) -> None:
        self.pages.setCurrentIndex(page)
        self.back.setVisible(page == 1)
        self.next.setText("Add Keybinds" if page == 1 else "Next")
        self.subtitle.setText(
            "Pick the actions to bind. The ones that already have commands are picked."
            if page == 0
            else "Each one is free and none of them share a key. Double-click a row to "
            "pick another key."
        )
        self._update()

    def _next(self) -> None:
        if self.pages.currentIndex() == 0:
            self._plan()
            self._go(1)
        else:
            self.accept()

    def _plan(self) -> None:
        actions = self.chosen()
        plan = self.session.plan(actions, self.purpose)
        self.picked = {a.id: (s.combo if s else None) for a, s in zip(actions, plan, strict=True)}
        self.table.clear()
        for a in actions:
            it = QTreeWidgetItem([a.label, ""])
            it.setData(0, Qt.ItemDataRole.UserRole, a.id)
            self.table.addTopLevelItem(it)
            self._show_row(it)
        if self.table.topLevelItemCount():
            self.table.setCurrentItem(self.table.topLevelItem(0))

    def _show_row(self, it: QTreeWidgetItem) -> None:
        combo = self.picked.get(it.data(0, Qt.ItemDataRole.UserRole))
        it.setText(1, combo.label() if combo else "No free key fits")

    def _change(self, it: QTreeWidgetItem | None) -> None:
        if it is None:
            return
        from dudecmd.ui.widgets.triggers import TriggerDialog

        aid = it.data(0, Qt.ItemDataRole.UserRole)
        action = self.session.action(aid)
        dlg = TriggerDialog(
            self,
            title="Choose a Key",
            what=f"Press the key you want for {action.label}, with any modifiers.",
            keys_only=True,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_text:
            return
        if dlg.result_text.startswith("mouse"):
            self._say("Pick a keyboard key. Mouse buttons can be bound in the game.")
            return
        combo = Combo.parse(dlg.result_text)
        problem = self.session.problem(combo, action)
        if problem is None and any(c == combo for k, c in self.picked.items() if k != aid):
            problem = "Another action here already has it."
        if problem:
            self._say(problem)
            return
        self.picked[aid] = combo
        self._show_row(it)
        self._say("")

    def _say(self, text: str) -> None:
        self.warn.setText(f"⚠ {text}" if text else "")
        self.warn.setVisible(bool(text))

    def _update(self) -> None:
        if self.pages.currentIndex() == 0:
            self.next.setEnabled(bool(self.chosen()))
        else:
            self.next.setEnabled(any(self.picked.values()))
            self.change_btn.setEnabled(self.table.topLevelItemCount() > 0)

    def changes(self):
        return [
            self.session.change(self.session.action(aid), combo)
            for aid, combo in self.picked.items()
            if combo is not None
        ]

    def summary(self) -> str:
        n = len(self.changes())
        return f"Added {n} keybind{'s' if n != 1 else ''}"


def bind_many(parent, service, actions: list[Action], voiced: set[str]) -> Told | None:
    """Bind Unbound Actions, start to finish. None if the player canceled."""
    from dudecmd.binds.writer import WriteError

    session = session_for(service)
    if session is None:
        return Told("Pick your Star Citizen folder first, in Settings › General.")
    dlg = BindManyDialog(session, actions, voiced, parent)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return None
    changes = dlg.changes()
    if not changes:
        return None
    how = HowDialog(parent)
    if how.exec() != QDialog.DialogCode.Accepted or how.how() is None:
        return None
    try:
        out = session.apply(changes, how.how(), dlg.summary(),
                            layout_name=how.name.text())  # checks the game again  # fmt: skip
    except (WriteError, OSError) as exc:
        return Told(f"Couldn't add the keybinds. {exc}")
    n = _binds(changes)
    many = f"{n} keybind{'s' if n != 1 else ''}"
    undo = undo_for(service, session, out, changes)
    if out.how == LAYOUT:
        return Told(
            f"Saved {out.layout.name} with {many}. Load it in Star Citizen's keybinding options."
        )
    if out.how == "queued":
        from dudecmd.store.config import save_config

        save_config(service.config)
        return Told(f"{many.capitalize()} are added when Star Citizen closes.", undo)
    return Told(f"Added {many}.", undo)


def _binds(changes) -> int:
    """Keybinds, not counting an axis's invert, which rides along with its bind."""
    from dudecmd.binds.writer import OptionChange

    return sum(1 for c in changes if not isinstance(c, OptionChange))


def session_for(service) -> BindSession | None:
    """The bind session for the current import, built once (it reads the game data)."""
    from pathlib import Path

    channel = service.config.get("active_channel")
    if not channel:
        return None
    from dudecmd.binds.session import reuse_across_situations

    key = (channel, reuse_across_situations(service.config))
    cached = getattr(service, "_bind_session", None)
    if cached is not None and cached[0] is service.index and cached[1] == key:
        return cached[2]
    session = BindSession.build(Path(channel), service.config)
    service._bind_session = (service.index, key, session)
    return session


class Told(NamedTuple):
    """What to tell the player, and how to take it back (None: nothing to undo)."""

    text: str
    undo: Callable[[], str] | None = None
    button: str = "Undo"  # what the button beside the message says


def open_folder_of(path: Path) -> Callable[[], None]:
    """A button action that opens the folder a file was saved in."""

    def go() -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))

    return go


def undo_for(service, session: BindSession, out, changes) -> Callable[[], str] | None:
    if out.how == LAYOUT:
        return None

    def undo() -> str:
        from dudecmd import system
        from dudecmd.binds.writer import WriteError
        from dudecmd.store.config import save_config

        try:
            session.undo(out, changes, game_running=system.game_running())
        except (WriteError, OSError) as exc:
            return f"Couldn't undo it. {exc}"
        if out.how == "queued":
            save_config(service.config)
        n = _binds(changes)
        return f"Took back {n} keybind{'s' if n != 1 else ''}."

    return undo


def suggest_keybind(parent, service, action: Action) -> Told | None:
    """The whole flow for one action. Returns what to tell the player, or None if they
    canceled."""
    from PySide6.QtGui import QGuiApplication

    from dudecmd import system
    from dudecmd.binds.writer import WriteError

    QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        session = session_for(service)
        running = system.game_running()
    finally:
        QGuiApplication.restoreOverrideCursor()
    if session is None:
        return Told("Pick your Star Citizen folder first, in Settings › General.")
    dlg = SuggestDialog(session, action, game_running=running, parent=parent)
    if dlg.exec() != QDialog.DialogCode.Accepted or dlg.picked is None:
        return None
    how = HowDialog(parent)
    if how.exec() != QDialog.DialogCode.Accepted or how.how() is None:
        return None
    changes = dlg.changes()
    keys = ", ".join(c.combo.label() for c in changes if c.combo)
    try:
        out = session.apply(changes, how.how(), dlg.summary(),
                            layout_name=how.name.text())  # checks the game again  # fmt: skip
    except (WriteError, OSError) as exc:
        return Told(f"Couldn't add the keybind. {exc}")
    undo = undo_for(service, session, out, changes)
    if out.how == LAYOUT:
        return Told(
            f"Saved {out.layout.name} with {keys}. Load it in Star Citizen's keybinding options."
        )
    if out.how == "queued":
        from dudecmd.store.config import save_config

        save_config(service.config)  # it waits in the settings until the game closes
        return Told(f"{keys} is added when Star Citizen closes.", undo)
    return Told(f"Keybind added: {keys}.", undo)


def apply_waiting(service) -> str | None:
    """Keybinds that waited for Star Citizen to close: add them once it has, and the file
    has been quiet a moment. Returns what to tell the player, if anything happened."""
    if not service.config.get("pending_binds"):
        return None
    from dudecmd import system
    from dudecmd.binds.queue import PendingQueue
    from dudecmd.binds.writer import WriteError
    from dudecmd.store.config import save_config

    if system.game_running():
        return None
    session = session_for(service)
    if session is None:
        return None
    try:
        result = session.apply_pending(game_running=False)
    except (WriteError, OSError) as exc:
        PendingQueue().to_config(service.config)  # don't try the same broken change forever
        save_config(service.config)
        return f"Couldn't add the keybinds that were waiting. {exc}"
    if result is None:
        return None
    save_config(service.config)
    n = result.changed
    return f"{n} keybind{'s' if n != 1 else ''} added now that Star Citizen has closed."
