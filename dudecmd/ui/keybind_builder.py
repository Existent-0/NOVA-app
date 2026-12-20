"""Keybind Builder (spec Epic B, B1): a guided flow that builds keyboard and mouse keybinds
from the game's defaults, improves the ones you have, or adds a set for voice and the Macro
Pad. One question per page; only the review page writes anything."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from dudecmd.binds import builder as B
from dudecmd.binds.combo import Combo
from dudecmd.binds.session import BindSession
from dudecmd.binds.situations import Situation, Situations
from dudecmd.ui.widgets.builder import (
    BuilderPage,
    BuilderShell,
    ChoiceCard,
    SharedNote,
    card_group,
    scroll_body,
    tag,
)
from dudecmd.ui.widgets.common import label

# The first page asks the big question first: start over, or add to what you have.
# Three ways to start. Each goes through every action the game binds by default, with a
# toggle, separate on and off keys, or both wherever the game offers them.
GOALS = (
    (
        B.TOTAL,
        "The Game's Defaults",
        "Start with every keybind the game ships with. Change any of them, and pick a "
        "toggle or separate on and off keys wherever the game offers both.",
    ),
    (
        B.BLANK,
        "A Blank Slate",
        "Start with nothing bound, then press a key or button for each action you want. "
        "Mouse buttons stay as they are.",
    ),
    (
        B.BASE,
        "Your Keybinds",
        "Start with the keybinds you use now, or load a layout file, and add to them.",
    ),
)
UNBOUND = "Unbound"  # a row with nothing bound, keyboard or stick
# Answers saved by an older version: the start that does the same job, or none.
OLD_GOALS = {B.FRESH: B.TOTAL, B.IMPROVE: B.BASE, B.IMPORT: B.BASE}

SETUPS = (
    (B.KBM, "Keyboard & Mouse", "A keyboard and a mouse, nothing else."),
    ("hotas", "HOTAS", "A stick and a throttle (hands on throttle and stick)."),
    ("hosas", "HOSAS", "Two sticks, one in each hand."),
    ("hosam", "HOSAM", "A stick in one hand and the mouse in the other."),
    ("hotam", "HOTAM", "A throttle in one hand and the mouse in the other."),
    ("gamepad", "Gamepad", "A controller, like an Xbox pad."),
)
LATER = "Gamepads come in a later update."
# The owner's wording, as written.
DOUBLE_BINDING = (
    "Double binding is supported but may cause issues if improperly configured. Instances "
    "of double binding are noted and are not necessary to resolve unless it interferes "
    "with gameplay."
)
GREMLIN_CHECK = (
    "Open Joystick Gremlin and click <b>Tools › Input Viewer</b>, or the Viewer icon in "
    "its toolbar.",
    "On the left, each device has its own box, titled with its name. vJoy devices end in "
    "their number, like #1.",
    "In your stick's box, tick <b>Buttons + Hats</b>. Each button is a numbered circle that "
    "lights up while you hold it, and each hat lights the way you push it. That number is "
    "the button number the game and NOVA use.",
    "Tick <b>Axes - Current</b> too. Each axis gets a bar, labeled Axis 1, Axis 2, and so "
    "on, with its current position as a percentage. Move a stick, throttle, or slider: "
    "the bar that follows your hand is that axis.",
    "Keep the Input Viewer in front. It only updates while its window is active.",
    "Tick the same two boxes for your vJoy devices to see which vJoy input each button "
    "and axis turns into.",
)

CHOICE_TEXT = (
    (B.TOGGLE, "Toggle", "One key switches it"),
    (B.SEPARATE, "On & Off", "Separate keys, so you always know which it does"),
    (B.BOTH, "Both", "One key for your hands, and separate ones for voice and the Macro Pad"),
)
REST_TEXT = (
    (B.SUGGEST_REST, "Suggest the Rest", "Free combos for voice and the Macro Pad."),
    (B.LEAVE, "Leave Them", "Only change what you picked."),
)
HOW_TEXT = {
    B.KEEP: "No change",
    B.DEFAULT: "Game default",
    B.SUGGESTED: "Suggested",
    B.OWN: "Your key",
}


def choice_options(c) -> tuple:
    """The ways a choice can work, for its segmented switch."""
    if c.is_each:
        return (
            (B.TOGGLE, "Cycle", "Buttons that step to the next or previous mode"),
            (B.SEPARATE, "Each Mode", "A button for each mode, so one press goes straight there"),
            (B.BOTH, "Both", "Cycle buttons, and a button for each mode"),
        )
    if c.is_hold:
        return (
            (B.TOGGLE, "Toggle", "One press turns it on, the next turns it off"),
            (B.HOLD, "Hold", "On only while you hold the button"),
            (B.BOTH, "Both", "A toggle and a hold, each on its own button"),
        )
    return (
        (B.TOGGLE, "Toggle", "One button switches it"),
        (B.SEPARATE, f"{c.on_word} & {c.off_word}",
         "A button for each, so you always know which it does"),
        (B.BOTH, "Both", "The toggle, and a button for each"),
    )  # fmt: skip


def title_case(name: str) -> str:
    """ "PIP precision lines" -> "PIP Precision Lines" (acronyms stay as they are)."""
    return " ".join(w if w[:1].isupper() else w.capitalize() for w in name.split())


AXIS, BUTTONS = "axis", "buttons"  # how an axis row works: the axis, two buttons, or both
AXIS_WAYS = (
    (AXIS, "Axis", "Move a stick, twist, throttle, or slider"),
    (BUTTONS, "Buttons", "Two buttons or a hat, one for each way"),
    (B.BOTH, "Both", "The axis, and buttons too"),
)


def sections(wiz, sit, ids: list[str]) -> list[tuple[str, str]]:
    """(heading, action id) pairs, a heading where a new section starts. Total Binding
    puts what matters most first, then the rest under the game's own category names."""
    if wiz.answers.goal != B.TOTAL:
        return [("", a) for a in ids]
    ess = [a for a in ids if a in sit.essentials]
    rest: dict[str, list[str]] = {}
    for aid in ids:
        if aid not in sit.essentials:
            a = wiz.session.action(aid)
            rest.setdefault(a.category if a else "", []).append(aid)
    out = [("What Matters Most" if i == 0 else "", a) for i, a in enumerate(ess)]
    for head, aids in rest.items():
        out += [(head if i == 0 else "", a) for i, a in enumerate(aids)]
    return out


def choose(answers: B.Answers, c, how: str) -> None:
    """Answer a choice. Stick presses on actions it no longer binds are dropped, so a
    button pressed for the toggle doesn't stay on it after picking Deploy & Retract."""
    answers.choices[c.toggle] = how
    for aid in set(c.ids) - set(B.choice_ids(c, how)):
        (answers.picks.get(aid) or {}).pop("stick", None)


def choice_block(c, how: str, on_pick, rows: list[QWidget], *, name: str = "",
                 options: tuple = ()) -> QFrame:  # fmt: skip
    """One card for a choice: its name and a Toggle | On & Off | Both switch on top, and
    a row for each button that answer needs under it. Picking adds or takes away rows."""
    from dudecmd.ui.suggest_dialog import _segments

    name = name or title_case(c.name)
    box = QFrame()
    box.setObjectName("builderRow")
    box.setAccessibleName(name)
    v = QVBoxLayout(box)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(0)
    head = QHBoxLayout()
    head.setContentsMargins(12, 8, 8, 8)
    head.setSpacing(10)
    head.addWidget(label(name, "cardTitle"), 1)
    seg, group, buttons = _segments(options or choice_options(c), on_pick)
    box._group = group  # keep the group alive with the card
    for b in buttons.values():
        b.setAccessibleName(f"{name}: {b.text().replace('&&', '&')}")
    buttons.get(how, next(iter(buttons.values()))).setChecked(True)
    head.addLayout(seg)
    v.addLayout(head)
    for r in rows:
        r.setObjectName("builderSubRow")
        v.addWidget(r)
    return box


def _cards(
    page: BuilderPage, options, picked, on_pick, cols: int = 1, into=None
) -> dict[str, ChoiceCard]:
    grid = QGridLayout()
    grid.setSpacing(8)
    group = card_group(page)
    cards = {}
    for i, (key, title, text) in enumerate(options):
        c = ChoiceCard(title, text)
        group.addButton(c)
        c.setChecked(key == picked)
        c.toggled.connect(lambda on, k=key: on and on_pick(k))
        grid.addWidget(c, i // cols, i % cols)
        cards[key] = c
    for col in range(cols):
        grid.setColumnStretch(col, 1)
    (into if into is not None else page.body).addLayout(grid)
    return cards


# -- 1. what are you building --
class GoalPage(BuilderPage):
    def __init__(self, wiz: KeybindBuilder) -> None:
        super().__init__(
            "How Do You Want to Start?",
            "Your keybinds are backed up before anything changes, and nothing changes "
            "until the last page, where you see every change first.",
        )
        self.wiz = wiz
        col = scroll_body(self)  # large text: scrolls rather than squeezing the cards
        _cards(self, GOALS, wiz.answers.goal, self._pick, into=col)
        col.addStretch(1)

    def _pick(self, goal: str) -> None:
        a = self.wiz.answers
        if a.goal != goal:
            a.forget_defaults()  # the game's stick defaults belong to The Game's Defaults
        a.goal = goal
        if goal in B.WALKS and not a.situations:  # everything, to start: untick any
            a.situations = B.first_parts(self.wiz.data, a)
        self.wiz._rebuild()  # so the step count is right before Next
        self.changed.emit()

    def complete(self) -> bool:
        return self.wiz.answers.goal is not None


# -- 2. your setup --
class SetupPage(BuilderPage):
    def __init__(self, wiz: KeybindBuilder) -> None:
        super().__init__("Your Setup", "What do you play with?")
        self.wiz = wiz
        col = scroll_body(self)  # the doubling card can make it taller than the window
        cards = _cards(self, SETUPS, wiz.answers.setup, self._pick, cols=2, into=col)
        for key, card in cards.items():
            card.setEnabled(key != "gamepad")
            if key == "gamepad":
                card.setToolTip(LATER)
        col.addWidget(label(LATER, "muted", wrap=True))
        col.addSpacing(6)
        col.addWidget(self._doubling_card())
        col.addStretch(1)
        self._show_card()

    def _doubling_card(self) -> QFrame:
        """B8: a stick player hears about button doubling once they pick sticks."""
        from dudecmd import system
        from dudecmd.ui.stick_guide import DOUBLING

        self.card = QFrame()
        self.card.setObjectName("tip")
        v = QVBoxLayout(self.card)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(8)
        v.addWidget(label("Double What Your Sticks Can Do", "cardTitle"))
        if system.IS_WINDOWS:
            v.addWidget(label(DOUBLING, wrap=True))
            row = QHBoxLayout()
            how = QPushButton("Show Me How")
            how.clicked.connect(self._show_me)
            later = QPushButton("Not Now")
            later.clicked.connect(self._not_now)
            row.addWidget(how)
            row.addWidget(later)
            row.addStretch(1)
            v.addLayout(row)
        else:
            v.addWidget(
                label(
                    "Stick players on Windows give each button a second job with Joystick "
                    "Gremlin, vJoy and HidHide. They're Windows tools, so they aren't here.",
                    wrap=True,
                )
            )
        self.card_hidden = False
        return self.card

    def _show_card(self) -> None:
        from dudecmd.binds import stick_check as SC
        from dudecmd.binds.devices import game_sticks

        uses = any(SC.is_vjoy(g.name, g.ids) for g in game_sticks(self.wiz.session.actionmaps))
        sticks = self.wiz.answers.setup in B.STICK_SETUPS
        self.card.setVisible(sticks and not uses and not self.card_hidden)

    def _show_me(self) -> None:
        from dudecmd.ui.stick_guide import show_stick_guide

        show_stick_guide(
            self,
            2 if self.wiz.answers.setup == "hosas" else 1,
            config=self.wiz.config,
            session=self.wiz.session,
            from_builder=True,  # its last button comes back here
        )

    def _not_now(self) -> None:
        self.card_hidden = True
        self._show_card()

    def _pick(self, setup: str) -> None:
        self.wiz.answers.setup = setup
        self._show_card()
        self.changed.emit()

    def complete(self) -> bool:
        return self.wiz.answers.setup in (B.KBM, *B.STICK_SETUPS)


# -- 2b. which stick is which (confirm by input, DESIGN.md §11) --
class _Listening(BuilderPage):
    """A page that hears stick presses while it's shown."""

    def __init__(self, wiz: KeybindBuilder, title: str, subtitle: str) -> None:
        super().__init__(title, subtitle)
        from dudecmd.binds import devices as D
        from dudecmd.ui.widgets.stick_listen import StickListener

        self.wiz = wiz
        self.game = D.game_sticks(wiz.session.actionmaps)
        self.listener = StickListener(self, hub=wiz.stick_hub)
        self.listener.pressed.connect(self._heard)

    def instance_of(self, stick) -> int | None:
        from dudecmd.binds import devices as D

        m = D.game_stick_for(stick, self.listener.connected(), self.game)
        return m.stick.instance if m else None

    def stick_name(self, inst: int) -> str:
        g = next((g for g in self.game if g.instance == inst), None)
        return f"Stick {inst}: {g.name}" if g else f"Stick {inst}"

    def can_listen(self) -> bool:
        if self.listener.error():
            self.wiz.say("NOVA can't read sticks here, so pick from the lists.")
            return False
        return True

    def left(self) -> None:
        self.listener.stop()

    def _heard(self, stick, token: str) -> None:
        raise NotImplementedError


def _restyle(w: QWidget, name: str) -> None:
    w.setObjectName(name)
    w.style().unpolish(w)
    w.style().polish(w)


class YourSticksPage(_Listening):
    def __init__(self, wiz: KeybindBuilder) -> None:
        super().__init__(
            wiz,
            "Which Stick Is Which?",
            "Do what each line asks, so NOVA knows which stick is which.",
        )
        from PySide6.QtWidgets import QComboBox

        self.setup = wiz.answers.setup
        self.roles = B.STICK_ROLES.get(self.setup, ())
        self.rows: dict[str, tuple[QLabel, QPushButton, QComboBox]] = {}
        self.active: str | None = None
        if not self.game:
            self.body.addWidget(
                label(
                    "Star Citizen hasn't listed a stick yet. Plug your sticks in, start the "
                    "game once, then open the Keybind Builder again.",
                    "warnText",
                    wrap=True,
                )
            )
        for role, ask in self.roles:
            box = QFrame()
            box.setObjectName("builderRow")
            h = QHBoxLayout(box)
            h.setContentsMargins(12, 8, 12, 8)
            h.setSpacing(10)
            names = QVBoxLayout()
            names.setSpacing(2)
            names.addWidget(label(B.ROLE_NAMES[role], "cardTitle"))
            status = label(ask, "muted", wrap=True)
            names.addWidget(status)
            h.addLayout(names, 1)
            again = QPushButton("Press Again")
            again.clicked.connect(lambda _=False, r=role: self._listen(r))
            h.addWidget(again)
            pick = QComboBox()
            pick.setAccessibleName(f"Or pick your {B.ROLE_NAMES[role].lower()}")
            pick.addItem("Pick from the list", 0)
            for g in self.game:
                pick.addItem(f"Stick {g.instance}: {g.name}", g.instance)
            pick.setCurrentIndex(max(0, pick.findData(wiz.answers.sticks.get(role, 0))))
            pick.currentIndexChanged.connect(
                lambda _i, r=role, p=pick: self._set(r, p.currentData(), picked=True)
            )
            h.addWidget(pick)
            self.body.addWidget(box)
            self.rows[role] = (status, again, pick)
        self.body.addWidget(
            label("Nothing happens? Pick from the list instead.", "muted", wrap=True)
        )
        self.body.addSpacing(6)
        self.body.addWidget(_gremlin_card())
        self.body.addStretch(1)
        for role, _ in self.roles:
            self._show(role)

    def entering(self) -> None:
        if not self.game or not self.can_listen():
            for _s, again, _p in self.rows.values():
                again.setEnabled(False)
            return
        nxt = self._next()
        if nxt:
            self._listen(nxt)

    def left(self) -> None:
        super().left()
        self.active = None
        for role, _ in self.roles:
            self._show(role)

    def _next(self) -> str | None:
        return next((r for r, _ in self.roles if not self.wiz.answers.sticks.get(r)), None)

    def _listen(self, role: str) -> None:
        self.active = role
        self.listener.start()
        for r, _ in self.roles:
            self._show(r)

    def _show(self, role: str, note: str = "") -> None:
        status, again, _pick = self.rows[role]
        ask = dict(self.roles)[role]
        inst = self.wiz.answers.sticks.get(role)
        if note:
            text, name = note, "warnText"
        elif self.active == role:
            text, name = ask, "accentText"
        elif inst:
            text, name = f"Heard: {self.stick_name(inst)}", "okText"
        else:
            text, name = ask, "muted"
        status.setText(text)
        _restyle(status, name)
        again.setText("Listening" if self.active == role else "Press Again")

    def _heard(self, stick, _token: str) -> None:
        role = self.active
        if role is None:
            return
        inst = self.instance_of(stick)
        if inst is None:
            self._show(role, f"Star Citizen doesn't list {stick.name or 'that stick'}.")
            return
        other = next(
            (r for r, i in self.wiz.answers.sticks.items() if i == inst and r != role), None
        )
        if other and other in dict(self.roles):
            self._show(role, f"That's your {B.ROLE_NAMES[other].lower()}. Use the other one.")
            return
        self._set(role, inst)

    def _set(self, role: str, inst: int, picked: bool = False) -> None:
        status, again, pick = self.rows[role]
        pick.blockSignals(True)
        pick.setCurrentIndex(max(0, pick.findData(inst)))
        pick.blockSignals(False)
        if inst:
            self.wiz.answers.sticks[role] = int(inst)
        else:
            self.wiz.answers.sticks.pop(role, None)
        if not picked or self.active == role:
            self.active = self._next()
        if self.active is None:
            self.listener.stop()
        for r, _ in self.roles:
            self._show(r)
        self.changed.emit()

    def complete(self) -> bool:
        got = [self.wiz.answers.sticks.get(r) for r, _ in self.roles]
        return all(got) and len(set(got)) == len(got)


class ModifierPage(_Listening):
    """Gremlin players: learn what their Modifier adds by watching it (confirm by input).
    Press a button, then the same one with Modifier held; the difference is the offset."""

    optional = True

    def __init__(self, wiz: KeybindBuilder) -> None:
        super().__init__(
            wiz,
            "Your Modifier Button",
            "Joystick Gremlin can give each button a second job while you hold a Modifier. "
            "Show NOVA yours, so it can name the binds that use it.",
        )
        self.first = ""
        self.step = label("", "accentText", wrap=True)
        self.result = label("", "muted", wrap=True)
        self.body.addWidget(self.step)
        self.body.addWidget(self.result)
        row = QHBoxLayout()
        again = QPushButton("Start Over")
        again.clicked.connect(self._again)
        none = QPushButton("I Don't Use One")
        none.clicked.connect(self._none)
        row.addWidget(again)
        row.addWidget(none)
        row.addStretch(1)
        self.body.addLayout(row)
        self.body.addStretch(1)
        self._show()

    def entering(self) -> None:
        if self.can_listen() and not self.wiz.answers.modifier:
            self.listener.start()
        self._show()

    def _show(self) -> None:
        m = self.wiz.answers.modifier
        if m:
            self.step.setText("")
            self.result.setText(
                f"✓ Your Modifier adds {m}: button 11 becomes {11 + m}. Binds that use it "
                f"read as Button {11 + m} (11 + Modifier)."
            )
            _restyle(self.result, "okText")
        elif self.first:
            self.step.setText("Now hold your Modifier and press that same button again.")
            self.result.setText(f"Heard: {B.stick_text(0, self.first).split(': ', 1)[1]}.")
            _restyle(self.result, "muted")
        else:
            self.step.setText("Press any button on a stick, without the Modifier.")
            self.result.setText("")
        self.step.setVisible(bool(self.step.text()))
        self.result.setVisible(bool(self.result.text()))

    def _heard(self, stick, token: str) -> None:
        if B.button_number(token) is None:
            return  # hats don't take part
        if not self.first:
            self.first = token
        elif token != self.first:
            offset = B.modifier_offset(self.first, token)
            if offset is None:
                self.result.setText(
                    "That one has a lower number. Press the same button as before, with "
                    "the Modifier held."
                )
                _restyle(self.result, "warnText")
                return
            self.wiz.answers.modifier = offset
            self.listener.stop()
            self.changed.emit()
        self._show()

    def _again(self) -> None:
        self.first = ""
        self.wiz.answers.modifier = 0
        if self.can_listen():
            self.listener.start()
        self.changed.emit()
        self._show()

    def _none(self) -> None:
        self.first = ""
        self.wiz.answers.modifier = 0
        self.listener.stop()
        self.step.setText("")
        self.result.setText("No Modifier, then. Binds show plain button numbers.")
        _restyle(self.result, "muted")
        self.step.hide()
        self.result.show()
        self.wiz.next()


# -- 3. where you'll use it --
class SituationsPage(BuilderPage):
    def __init__(self, wiz: KeybindBuilder) -> None:
        super().__init__(
            "Where You'll Use It",
            "Pick every part of the game you want keybinds for. Movement comes first in each one."
            if not wiz.answers.uses_sticks
            else "Pick every part of the game you want on your sticks. The seat parts are "
            "ticked to start; tick On Foot, EVA, or any other if you want those on a stick too.",
        )
        self.wiz = wiz
        grid = QGridLayout()
        grid.setSpacing(8)
        group = card_group(self, exclusive=False)
        self.sticks = wiz.answers.uses_sticks
        allowed = B.offered(wiz.data, wiz.answers)
        sits = [s for s in wiz.data.situations if s.id in allowed]
        self.cards: dict[str, ChoiceCard] = {}
        for i, s in enumerate(sits):
            c = ChoiceCard(s.name, s.about)
            group.addButton(c)
            c.setChecked(s.id in wiz.answers.situations)
            c.toggled.connect(lambda on, sid=s.id: self._pick(sid, on))
            grid.addWidget(c, i // 2, i % 2)
            self.cards[s.id] = c
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.body.addLayout(grid)
        self.body.addStretch(1)

    def entering(self) -> None:
        """The goal can pick them (Total Binding picks all): show what's picked."""
        for sid, c in self.cards.items():
            c.blockSignals(True)
            c.setChecked(sid in self.wiz.answers.situations)
            c.blockSignals(False)

    def _pick(self, sid: str, on: bool) -> None:
        chosen = self.wiz.answers.situations
        if on and sid not in chosen:
            chosen.append(sid)
        elif not on and sid in chosen:
            chosen.remove(sid)
        order = [s.id for s in self.wiz.data.situations]
        chosen.sort(key=order.index)
        self.changed.emit()

    def complete(self) -> bool:
        return bool(self.wiz.answers.situations)


# -- 4. essentials, one page per situation --
class EssentialsPage(BuilderPage):
    def __init__(self, wiz: KeybindBuilder, sit: Situation) -> None:
        keep = wiz.answers.goal in B.DEFAULTS
        super().__init__(
            f"{sit.name}: What Matters Most",
            (
                "The game's own keys come first. Change any you'd like to."
                if keep
                else "Your keys come first. Anything without one gets a free key."
            ),
        )
        self.wiz = wiz
        self.sit = sit
        self.rows = scroll_body(self)
        self.items: list[B.Essential] = []
        self.chips: dict[str, tuple] = {}
        self.built: tuple | None = None

    def entering(self) -> None:
        if self.built != tuple(B.essential_ids(self.sit, self.wiz.answers, self.wiz.session)):
            self._fill()

    def _fill(self) -> None:
        """The rows, choices as answered. Refilling keeps your place (DESIGN.md)."""
        from dudecmd.ui.widgets.common import keep_scroll

        w = self.wiz
        self.built = tuple(B.essential_ids(self.sit, w.answers, w.session))
        with keep_scroll(self.scroll_area):
            _clear(self.rows)
            self.chips = {}
            self.items = B.essentials(w.session, self.sit, w.answers)
            by_id = {e.action.id: e for e in self.items}
            for head, aid in sections(w, self.sit, B.base_ids(self.sit, w.answers, w.session)):
                if head:
                    self.rows.addWidget(label(head, "groupTitle"))
                c = B.choice_of(self.sit, aid)
                if c is None:
                    if aid in by_id:
                        self.rows.addWidget(self._row(by_id[aid]))
                    continue
                how = self.wiz.answers.choices.get(c.toggle, B.TOGGLE)
                subs = [self._row(by_id[x]) for x in B.choice_ids(c, how) if x in by_id]
                self.rows.addWidget(choice_block(c, how, lambda k, c=c: self._choose(c, k), subs))
            self.rows.addStretch(1)

    def _choose(self, c, how: str) -> None:
        from PySide6.QtCore import QTimer

        if self.wiz.answers.choices.get(c.toggle, B.TOGGLE) == how:
            return  # the switch showing the answer it already has, as the card is built
        choose(self.wiz.answers, c, how)
        QTimer.singleShot(0, self, self._fill)  # not inside the switch's own click
        self.changed.emit()

    def _row(self, e: B.Essential) -> QFrame:
        box = QFrame()
        box.setObjectName("builderRow")
        h = QHBoxLayout(box)
        h.setContentsMargins(12, 7, 8, 7)
        h.setSpacing(10)
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(label(e.action.label, "cardTitle"))
        was = []
        if not e.now and e.default:  # a hint while unbound; once bound, the key says it
            was.append(f"Game default: {e.default}")
        if not e.can_change:
            was.append("Mouse buttons stay as they are")
        sub = tag(" · ".join(was))
        sub.setVisible(bool(was))
        names.addWidget(sub)
        h.addLayout(names, 1)
        why = tag("")
        h.addWidget(why)
        chip = tag("", "keyChip")
        h.addWidget(chip)
        change = QPushButton("Change")
        change.setEnabled(e.can_change)
        change.setAccessibleName(f"Change {e.action.label}")
        change.clicked.connect(lambda _=False, e=e, b=change: self._menu(e, b))
        h.addWidget(change)
        self.chips[e.action.id] = (chip, why)
        self._show(e)
        return box

    def _how(self, e: B.Essential) -> tuple[str, Combo | None]:
        how, combo = self.wiz.answers.pick(e.action.id)
        return (how or B.first_pick(self.wiz.answers.goal, e)), combo

    def _show(self, e: B.Essential) -> None:
        chip, why = self.chips[e.action.id]
        moved = B.hold_moves(self.wiz.session, self.sit, self.wiz.answers).get(e.action.id)
        if moved:  # Hold: the toggle's own binds come here
            chip.setText(moved)
            chip.setProperty("none", False)
            chip.style().unpolish(chip)
            chip.style().polish(chip)
            why.setText("Moved from the toggle")
            return
        how, combo = self._how(e)
        text = {
            B.KEEP: e.now,
            B.DEFAULT: e.default,
            B.SUGGESTED: (combo or e.suggested).label() if (combo or e.suggested) else "",
            B.OWN: combo.label() if combo else "",
        }[how]
        chip.setText(text or UNBOUND)
        chip.setProperty("none", not text)
        chip.style().unpolish(chip)
        chip.style().polish(chip)
        # Only say where a key comes from when it's not the one you have now.
        why.setText(HOW_TEXT[how] if how != B.KEEP and text != e.now else "")
        problem = self.wiz.problems.get(e.action.id)
        chip.setToolTip(problem or "")

    def _menu(self, e: B.Essential, button: QPushButton) -> None:
        m = QMenu(self)
        if self.wiz.answers.pick(e.action.id)[0] is not None:
            m.addAction("Reset", lambda: self._reset(e))
            m.addSeparator()
        if e.now:
            m.addAction(f"Keep {e.now}", lambda: self._set(e, B.KEEP))
        if e.default and not e.same_as_default:
            m.addAction(f"Use the Game Default ({e.default})", lambda: self._set(e, B.DEFAULT))
        if e.suggested is not None:
            m.addAction(f"Use Suggested ({e.suggested.label()})", lambda: self._set(e, B.SUGGESTED))
        m.addAction("Press Your Own", lambda: self._own(e))
        m.exec(button.mapToGlobal(button.rect().bottomLeft()))

    def _set(self, e: B.Essential, how: str, combo: Combo | None = None) -> None:
        self.wiz.answers.set_pick(e.action.id, how, combo)
        self._show(e)
        self.changed.emit()

    def _reset(self, e: B.Essential) -> None:
        """Back to where this row started: the game's key (Start Fresh) or yours."""
        p = self.wiz.answers.picks.get(e.action.id) or {}
        p.pop("how", None)
        p.pop("combo", None)
        self._show(e)
        self.changed.emit()

    def _own(self, e: B.Essential) -> None:
        from dudecmd.ui.widgets.triggers import TriggerDialog

        dlg = TriggerDialog(
            self,
            title="Press Your Own",
            what=f"Press the key you want for {e.action.label}, with any modifiers.",
            keys_only=True,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_text:
            return
        if dlg.result_text.startswith("mouse"):
            self.wiz.say("Pick a keyboard key. Mouse buttons can be bound in the game.")
            return
        combo = Combo.parse(dlg.result_text)
        problem = self.wiz.session.problem(combo, e.action)
        if problem and problem.startswith("Already used by"):  # sharing is allowed
            self.wiz.say(
                f"⚠ {combo.label()} is also {problem[0].lower()}{problem[1:]}. Both happen "
                "when you press it. Pick another key if you don't want that."
            )
        elif problem:
            self.wiz.say(f"⚠ {combo.label()}: {problem}. Pick another key for it.")
        self._set(e, B.OWN, combo)


def _stick_row(title: str) -> tuple[QFrame, QHBoxLayout, QLabel]:
    """A row on the stick pages: the name with a status line under it; the caller adds
    the chip and buttons to the returned layout."""
    box = QFrame()
    box.setObjectName("builderRow")
    h = QHBoxLayout(box)
    h.setContentsMargins(12, 7, 8, 7)
    h.setSpacing(10)
    names = QVBoxLayout()
    names.setSpacing(0)
    names.addWidget(label(title, "cardTitle"))
    status = label("", "muted", wrap=True)
    names.addWidget(status)
    box.note = SharedNote()  # "⚠ Shared with 2 other actions", folds open
    names.addWidget(box.note)
    h.addLayout(names, 1)
    return box, h, status


class _Row:
    """One stick row's parts: the status line, the key (the button), its menu button."""

    def __init__(self, status, key, more, action, note, extra=None) -> None:
        self.status, self.key, self.more, self.action, self.note = status, key, more, action, note
        self.extra = extra  # an axis row's Axis entry (its x)


def _key_button(name: str, on_click, verb: str = "press the button or hat") -> QPushButton:
    """The key itself, as the row's button: click it, then press (or move) what you want."""
    b = QPushButton(UNBOUND)
    b.setObjectName("keyButton")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setAccessibleName(f"{name}: click, then {verb} you want")
    b.setToolTip(f"Click, then {verb} you want")
    b.clicked.connect(on_click)
    return b


def _more_button(name: str, on_click) -> QPushButton:
    b = QPushButton("⋯")
    b.setObjectName("moreButton")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setAccessibleName(f"More for {name}")
    b.clicked.connect(on_click)
    keep = b.sizePolicy()
    keep.setRetainSizeWhenHidden(True)  # keys line up whether or not a row has a menu
    b.setSizePolicy(keep)
    return b


def _gremlin_card() -> QFrame:
    """How to check presses and axes in Gremlin's Input Viewer, for when something's off."""
    card = QFrame()
    card.setObjectName("tip")
    v = QVBoxLayout(card)
    v.setContentsMargins(12, 10, 12, 10)
    v.setSpacing(4)
    v.addWidget(label("Identify Your Stick Inputs in Joystick Gremlin", "cardTitle"))
    v.addWidget(
        label(
            "Gremlin's Input Viewer shows every button press and each axis's current "
            "position, live, once you tick the right boxes. Use it to find out which input "
            "is which, or when a press doesn't show here or a bind does something you "
            "didn't expect:",
            "muted",
            wrap=True,
        )
    )
    for n, line in enumerate(GREMLIN_CHECK, 1):
        step = label(f"{n}. {line}", wrap=True)
        step.setTextFormat(Qt.TextFormat.RichText)
        v.addWidget(step)
    v.addWidget(
        label(
            "If Gremlin sees a press and NOVA doesn't, pick the stick from the list.",
            "muted",
            wrap=True,
        )  # fmt: skip
    )
    card.setAccessibleName("Identify your stick inputs in Joystick Gremlin")
    return card


def _double_binding_notice() -> QLabel:
    notice = label("⚠ " + DOUBLE_BINDING, "notice", wrap=True)
    notice.setAccessibleName(DOUBLE_BINDING)
    return notice


def _unbind_offers(wiz: KeybindBuilder, aid: str, unbind) -> list:
    """For a shared button's warning: (name, take the button from it) per other action."""
    a, act = wiz.answers, wiz.session.action(aid)
    press = a.press(aid)
    if press is None or not press[1] or act is None:
        return []
    users = B.stick_users(wiz.session, a, act, *press, wiz.data)
    return [(u.label, lambda _=False, o=u.id: unbind(aid, o)) for u in users]


def _menu_tip(more: QPushButton, items: list) -> None:
    """The ⋯ shows only with something in it, and its tooltip lists exactly that."""
    more.setVisible(bool(items))
    more.setToolTip("\n".join(text for text, _do in items))


def _show_key(key: QPushButton, text: str, live: bool, word: str = "Listening") -> None:
    key.setText(word if live else (text or UNBOUND))
    for prop, on in (("none", not text and not live), ("live", live)):
        key.setProperty(prop, on)
    key.style().unpolish(key)
    key.style().polish(key)


def _pop(parent: QWidget, button: QPushButton, items: list) -> None:
    """A row's menu: (text, do it) pairs, None for a line between."""
    m = QMenu(parent)
    for item in items:
        if item is None:
            m.addSeparator()
        else:
            m.addAction(*item)
    m.exec(button.mapToGlobal(button.rect().bottomLeft()))


def _fill_defaults(wiz: KeybindBuilder, presses=(), axes=()) -> None:
    """The Game's Defaults: rows nobody has answered start on the game's own stick
    input, on your main stick. Pressing or moving replaces it; Reset comes back to it."""
    a = wiz.answers
    if a.goal != B.TOTAL:
        return
    for aid in presses:
        d = B.stick_default(wiz.session, a, aid)
        if d is not None and a.press(aid) is None:
            a.set_press(aid, *d, default=True)
    for aid in axes:
        d = B.stick_default(wiz.session, a, aid, axis=True)
        if d is not None and a.axis(aid) is None:
            a.set_axis(aid, *d, False, default=True)


class StickEssentialsPage(_Listening):
    """A stick setup's essentials: the player presses the button or hat they want for
    each, and the press is the answer. Clashes show at once."""

    optional = True

    def __init__(self, wiz: KeybindBuilder, sit: Situation) -> None:
        super().__init__(
            wiz,
            f"{sit.name}: On Your Sticks",
            "Click a key, then press the button or hat you want. Leave any you'd rather "
            "not have on a stick.",
        )
        self.sit = sit
        self.active: str | None = None
        self.maps = B.stick_maps(wiz.session)
        self.body.addWidget(_double_binding_notice())  # stays put above the rows
        self.rows = scroll_body(self)
        self.widgets: dict[str, tuple] = {}
        self.built: tuple | None = None

    def _sticks(self) -> list[int]:
        return sorted(set(self.wiz.answers.sticks.values()))

    def _fill(self) -> None:
        """A row per button, choices as answered: landing gear is one row, Deploy and
        Retract, or all three. Refilling keeps your place (DESIGN.md)."""
        from dudecmd.ui.widgets.common import keep_scroll

        w = self.wiz
        self.built = tuple(B.button_ids(self.sit, w.answers, w.session))
        _fill_defaults(w, presses=self.built)
        with keep_scroll(self.scroll_area):
            _clear(self.rows)
            self.widgets = {}
            if self.sit.movement:
                self.rows.addWidget(
                    label(
                        "Moving, turning and strafing go on your sticks' axes, on the next page.",
                        "muted",
                        wrap=True,
                    )
                )
            reset = QPushButton("Reset All")
            reset.setObjectName("rowLink")
            reset.setCursor(Qt.CursorShape.PointingHandCursor)
            reset.setToolTip("Put every button on this page back the way it was")
            reset.clicked.connect(self._reset_all)
            self.rows.addLayout(_right(reset))
            ids = [a for a in B.base_ids(self.sit, w.answers, w.session)
                   if a not in self.sit.movement]  # fmt: skip
            for head, aid in sections(w, self.sit, ids):
                if head:
                    self.rows.addWidget(label(head, "groupTitle"))
                c = B.choice_of(self.sit, aid)
                if c is None:
                    a = self.wiz.session.action(aid)
                    if a is not None:
                        self.rows.addWidget(self._row(a))
                    continue
                how = self.wiz.answers.choices.get(c.toggle, B.TOGGLE)
                acts = [self.wiz.session.action(x) for x in B.choice_ids(c, how)]
                subs = [self._row(a) for a in acts if a is not None]
                self.rows.addWidget(choice_block(c, how, lambda k, c=c: self._choose(c, k), subs))
            self.rows.addStretch(1)

    def _choose(self, c, how: str) -> None:
        from PySide6.QtCore import QTimer

        if self.wiz.answers.choices.get(c.toggle, B.TOGGLE) == how:
            return  # the switch showing the answer it already has, as the card is built
        choose(self.wiz.answers, c, how)

        def refill() -> None:
            self._fill()
            self.active = next((x for x in self.widgets if not self._now(x)), None)
            if self.active and not self.listener.error():
                self.listener.start()
            self._show_all()

        QTimer.singleShot(0, self, refill)  # not inside the switch's own click
        self.changed.emit()

    def entering(self) -> None:
        if self.built != tuple(B.button_ids(self.sit, self.wiz.answers, self.wiz.session)):
            self._fill()
        if not self.can_listen():
            for w in self.widgets.values():
                w.key.setEnabled(False)
        else:  # start on the first one without a stick input
            first = next((x for x in self.widgets if not self._now(x)), None)
            if first:
                self._listen(first)
        self._show_all()

    def _row(self, a) -> QFrame:
        box, h, status = _stick_row(a.label)
        key = _key_button(a.label, lambda _=False, aid=a.id: self._listen(aid))
        h.addWidget(key)
        more = _more_button(a.label, lambda _=False, aid=a.id: self._menu(aid))
        h.addWidget(more)
        self.widgets[a.id] = _Row(status, key, more, a, box.note)
        return box

    def items(self, aid: str) -> list:
        """What the row's menu offers right now."""
        w, a = self.wiz, self.wiz.answers
        out: list = []  # clicking the key listens: the menu has the rest
        d = B.stick_default(w.session, a, aid)
        if d is not None and self._now(aid) != self._text(*d):
            out.append((f"Use the Game Default ({self._text(*d)})", lambda: self._default(aid)))
        started = (a.picks.get(aid) or {}).get("stick", {}).get("default")
        if a.press(aid) is not None and not started:
            out.append(("Reset", lambda: self._reset(aid)))
        if self._now(aid):
            out.append(("Unbind", lambda: self._unbind(aid)))
        return out

    def _menu(self, aid: str) -> None:
        _pop(self, self.widgets[aid].more, self.items(aid))

    def _text(self, inst: int, token: str) -> str:
        return B.stick_text(inst, token, self.wiz.answers.modifier, self.maps.get(inst))

    def _default(self, aid: str) -> None:
        d = B.stick_default(self.wiz.session, self.wiz.answers, aid)
        if d is None:
            return
        if self.active == aid:
            self.active = None
            self.listener.stop()
        self.wiz.answers.set_press(aid, *d)
        self._show_all()
        self.changed.emit()

    def _unbind(self, aid: str) -> None:
        """Off the stick: no button or hat for this action."""
        for inst in self._sticks():
            if B.stick_input(self.wiz.session, self.wiz.answers, aid, inst):
                self.wiz.answers.set_press(aid, inst, "")
                break
        if self.active == aid:
            self.active = None
            self.listener.stop()
        self._show_all()
        self.changed.emit()

    def _reset(self, aid: str) -> None:
        """Back to where the row started: the bind it had, or the game's default."""
        (self.wiz.answers.picks.get(aid) or {}).pop("stick", None)
        _fill_defaults(self.wiz, presses=[aid])
        self._show_all()
        self.changed.emit()

    def _reset_all(self) -> None:
        for aid in self.widgets:
            (self.wiz.answers.picks.get(aid) or {}).pop("stick", None)
        _fill_defaults(self.wiz, presses=list(self.widgets))
        self.active = None
        self.listener.stop()
        self._show_all()
        self.changed.emit()

    def _now(self, aid: str) -> str:
        parts = []
        for inst in self._sticks():
            token = B.stick_input(self.wiz.session, self.wiz.answers, aid, inst)
            if token:
                parts.append(
                    B.stick_text(inst, token, self.wiz.answers.modifier, self.maps.get(inst))
                )
        return ", ".join(parts)

    def _show_all(self) -> None:
        problems = B.press_shares(self.wiz.session, self.wiz.answers, self.wiz.data)
        for aid in self.widgets:
            self._show(aid, problems=problems)

    def _show(self, aid: str, note: str = "", problems: dict | None = None) -> None:
        r = self.widgets[aid]
        text = self._now(aid)
        live = self.active == aid
        _show_key(r.key, text, live)
        if problems is None:
            problems = B.press_shares(self.wiz.session, self.wiz.answers, self.wiz.data)
        problem = problems.get(aid) or []  # sharing is allowed: a warning, never a block
        d = B.stick_default(self.wiz.session, self.wiz.answers, aid)
        if note:
            msg, name = note, "warnText"
        elif live:
            msg, name = "Press the button or hat you want.", "accentText"
        elif d is not None and not text:  # a hint while unbound; once bound, the key says it
            msg, name = f"Game default: {self._text(*d)}", "muted"
        else:
            msg, name = "", "muted"
        r.status.setText(msg)
        r.status.setVisible(bool(msg))
        _restyle(r.status, name)
        shown = problem if not live and not note else []
        r.note.set(shown)
        r.note.offer(_unbind_offers(self.wiz, aid, self._unbind_others) if shown else [])
        _menu_tip(r.more, self.items(aid))  # nothing to offer: no menu

    def _listen(self, aid: str) -> None:
        was, self.active = self.active, aid
        self.listener.start()
        if was and was in self.widgets:
            self._show(was)
        self._show(aid)

    def left(self) -> None:
        super().left()
        was, self.active = self.active, None
        if was in self.widgets:
            self._show(was)

    def _heard(self, stick, token: str) -> None:
        aid = self.active
        if aid is None:
            return
        inst = self.instance_of(stick)
        if inst is None or inst not in self._sticks():
            self._show(aid, "That's not one of the sticks you picked. Use one of those.")
            return
        a = self.widgets[aid].action
        for other in self._sticks():  # one stick input per action: clear any other stick's
            if other != inst and B.stick_input(self.wiz.session, self.wiz.answers, aid, other):
                self.wiz.answers.set_press(aid, other, "")
        self.wiz.answers.set_press(aid, inst, token)
        clash = B.stick_users(self.wiz.session, self.wiz.answers, a, inst, token, self.wiz.data)
        self.active = None
        if not clash:  # on to the next one without a stick input
            self.active = next((x for x in self.widgets if x != aid and not self._now(x)), None)
        if self.active is None:
            self.listener.stop()
        self._show_all()
        self.changed.emit()

    def _unbind_others(self, aid: str, only: str | None = None) -> None:
        press = self.wiz.answers.press(aid)
        if press is None:
            return
        B.unbind_others(self.wiz.session, self.wiz.answers, aid, *press, self.wiz.data, only)
        # Anything that left without a stick input is next.
        self.active = next((x for x in self.widgets if not self._now(x)), None)
        if self.active:
            self.listener.start()
        else:
            self.listener.stop()
        self._show_all()
        self.changed.emit()


class StickAxesPage(_Listening):
    """B4: each axis by moving it the way that should make it go up, right or forward.
    The axis that moves is the answer, and the way it moved says whether the game should
    read it inverted, so both habits (pull back or push forward for nose up) just work."""

    optional = True
    HOW = ("Throttle Lever", "Spring-Back Stick")

    def __init__(self, wiz: KeybindBuilder, sit: Situation) -> None:
        super().__init__(
            wiz,
            f"{sit.name}: Axes",
            "Move each one the way that feels right to you. NOVA works out whether "
            "the game should read it the other way round.",
        )
        from dudecmd.binds.axes import AxisWatch

        self.sit = sit
        self.watch = AxisWatch()
        self.active: str | None = None
        self.body.addWidget(_double_binding_notice())  # stays put above the rows
        self.rows = scroll_body(self)
        self.widgets: dict[str, tuple] = {}
        self.built = False
        self.listener.moved.connect(self._moved)
        self.meter_text = label("", "muted")
        self.meter = QProgressBar()
        self.meter.setRange(0, 100)
        self.meter.setTextVisible(False)
        self.meter.setFixedHeight(6)
        self.meter.setAccessibleName("How far the axis has moved")
        heard = QHBoxLayout()  # above the list, so it shows wherever you've scrolled to
        heard.addWidget(self.meter_text)
        heard.addWidget(self.meter, 1)
        self.body.insertLayout(0, heard)
        self.presses: dict[str, tuple] = {}  # the button rows: action id -> widgets
        self.active_press: str | None = None

    def _sticks(self) -> list[int]:
        return sorted(set(self.wiz.answers.sticks.values()))

    def _target(self, aid: str) -> str:
        """The action the row binds: the relative one when the player picked a spring."""
        x = self.widgets[aid].extra
        spring = (self.wiz.answers.picks.get(aid) or {}).get("relative")
        return x.relative if x.relative and spring else aid

    def _answer(self, aid: str):
        return self.wiz.answers.axis(self._target(aid))

    def way(self, x) -> str:
        return self.wiz.answers.choices.get(x.action, AXIS) if x.buttons else AXIS

    def _fill(self) -> None:
        """A row per axis. One that also works as two buttons (strafe up and down on a
        hat) is a card with Axis | Buttons | Both, and rows for what's picked. Refilling
        keeps your place (DESIGN.md)."""
        from dudecmd.ui.widgets.common import keep_scroll

        self.built = True
        ways = {x.action: self.way(x) for x in self.sit.axes}
        _fill_defaults(
            self.wiz,
            presses=[b for x in self.sit.axes if ways[x.action] != AXIS for b in x.buttons],
            axes=[x.action for x in self.sit.axes if ways[x.action] != BUTTONS],
        )
        with keep_scroll(self.scroll_area):
            _clear(self.rows)
            self.widgets, self.presses = {}, {}
            for x in self.sit.axes:
                a = self.wiz.session.action(x.action)
                if a is None:
                    continue
                if not x.buttons:
                    self.rows.addWidget(self._row(x, a))
                    continue
                way = self.way(x)
                subs = [self._row(x, a, "Axis")] if way in (AXIS, B.BOTH) else []
                if way in (BUTTONS, B.BOTH):
                    acts = [self.wiz.session.action(b) for b in x.buttons]
                    subs += [self._press_row(b) for b in acts if b is not None]
                self.rows.addWidget(choice_block(
                    None, way, lambda k, x=x: self._way(x, k), subs, name=x.name,
                    options=AXIS_WAYS,
                ))  # fmt: skip
            self.rows.addWidget(
                label(
                    "Axes are named the way most sticks and vJoy number them. If one comes "
                    "out wrong in game, move it again here.",
                    "muted",
                    wrap=True,
                )
            )
            self.rows.addStretch(1)

    def _way(self, x, how: str) -> None:
        """Axis, buttons, or both. What's no longer picked is forgotten."""
        from PySide6.QtCore import QTimer

        if self.way(x) == how:
            return  # the switch showing the answer it already has, as the card is built
        self.wiz.answers.choices[x.action] = how
        if how == BUTTONS:
            for aid in (x.action, x.relative):
                if aid:
                    self.wiz.answers.clear_axis(aid)
        if how == AXIS:
            for b in x.buttons:
                (self.wiz.answers.picks.get(b) or {}).pop("stick", None)

        def refill() -> None:
            self.active = self.active_press = None
            self._fill()
            self.entering()

        QTimer.singleShot(0, self, refill)  # not inside the switch's own click
        self.changed.emit()

    def _press_row(self, a) -> QFrame:
        box, h, status = _stick_row(a.label)
        key = _key_button(a.label, lambda _=False, aid=a.id: self._listen_press(aid))
        h.addWidget(key)
        more = _more_button(a.label, lambda _=False, aid=a.id: self._menu_press(aid))
        h.addWidget(more)
        self.presses[a.id] = _Row(status, key, more, a, box.note)
        return box

    def press_items(self, aid: str) -> list:
        """What a button row's menu offers right now."""
        w, a = self.wiz, self.wiz.answers
        out: list = []  # clicking the key listens: the menu has the rest
        d = B.stick_default(w.session, a, aid)
        if d is not None and self._press_now(aid) != B.stick_text(*d, a.modifier):
            text = B.stick_text(*d, a.modifier)
            out.append((f"Use the Game Default ({text})", lambda: self._default_press(aid)))
        started = (a.picks.get(aid) or {}).get("stick", {}).get("default")
        if a.press(aid) is not None and not started:
            out.append(("Reset", lambda: self._reset_press(aid)))
        if self._press_now(aid):
            out.append(("Unbind", lambda: self._unbind_press(aid)))
        return out

    def _menu_press(self, aid: str) -> None:
        _pop(self, self.presses[aid].more, self.press_items(aid))

    def _unbind_press(self, aid: str) -> None:
        for inst in self._sticks():
            if B.stick_input(self.wiz.session, self.wiz.answers, aid, inst):
                self.wiz.answers.set_press(aid, inst, "")
                break
        if self.active_press == aid:
            self.active_press = None
            self.listener.stop()
        self._show_press(aid)
        self.changed.emit()

    def _default_press(self, aid: str) -> None:
        d = B.stick_default(self.wiz.session, self.wiz.answers, aid)
        if d is None:
            return
        if self.active_press == aid:
            self.active_press = None
            self.listener.stop()
        self.wiz.answers.set_press(aid, *d)
        self._show_press(aid)
        self.changed.emit()

    def _press_now(self, aid: str) -> str:
        w = self.wiz
        return ", ".join(
            B.stick_text(i, t, w.answers.modifier)
            for i in self._sticks()
            if (t := B.stick_input(w.session, w.answers, aid, i))
        )

    def _show_press(self, aid: str, note: str = "") -> None:
        r = self.presses[aid]
        a = self.wiz.answers
        text = self._press_now(aid)
        live = self.active_press == aid
        _show_key(r.key, text, live)
        d = B.stick_default(self.wiz.session, a, aid)
        if note:
            msg, name = note, "warnText"
        elif live:
            msg, name = "Press the button or hat you want.", "accentText"
        elif d is not None and not text:
            msg, name = f"Game default: {B.stick_text(*d, a.modifier)}", "muted"
        else:
            msg, name = "", "muted"
        r.status.setText(msg)
        r.status.setVisible(bool(msg))
        _restyle(r.status, name)
        shares = B.press_shares(self.wiz.session, a, self.wiz.data)
        shown = shares.get(aid, []) if not live and not note else []
        r.note.set(shown)
        r.note.offer(_unbind_offers(self.wiz, aid, self._unbind_others) if shown else [])
        _menu_tip(r.more, self.press_items(aid))

    def _unbind_others(self, aid: str, only: str | None = None) -> None:
        press = self.wiz.answers.press(aid)
        if press is None:
            return
        B.unbind_others(self.wiz.session, self.wiz.answers, aid, *press, self.wiz.data, only)
        for x in self.presses:
            self._show_press(x)
        self.changed.emit()

    def _listen_press(self, aid: str) -> None:
        was = self.active
        self.active, self.active_press = None, aid
        self.listener.stop_axes()
        self.listener.start()
        if was in self.widgets:
            self._show(was)
        self._meter(None, 0.0)
        for b in self.presses:
            self._show_press(b)

    def _reset_press(self, aid: str) -> None:
        (self.wiz.answers.picks.get(aid) or {}).pop("stick", None)
        _fill_defaults(self.wiz, presses=[aid])
        self._show_press(aid)
        self.changed.emit()

    def entering(self) -> None:
        if not self.built:
            self._fill()
        listen = self.can_listen()
        for r in self.presses.values():
            r.key.setEnabled(listen)
        for r in self.widgets.values():
            r.key.setEnabled(listen)
            if r.pick is not None:
                r.pick.setVisible(not listen)
        if listen:
            first = next((x for x in self.widgets if not self._answer(x)), None)
            if first:
                self._listen(first)
        self._meter(None, 0.0)
        for aid in self.widgets:
            self._show(aid)
        for aid in self.presses:
            self._show_press(aid)

    def _row(self, x, a, title: str = "") -> QFrame:
        """An axis row. Inside its card the card already names it, so the row says Axis."""
        from dudecmd.binds.axes import AXIS_NAMES

        box, h, status = _stick_row(title or x.name)
        if x.relative:
            how = QComboBox()
            how.addItems(self.HOW)
            how.setAccessibleName(f"Is the axis for {x.name} a throttle lever or a stick?")
            how.setToolTip(
                f"With a throttle lever, the {x.name.lower()} sits wherever you leave the "
                "lever. With a stick that springs back to the middle, pushing raises or "
                "lowers it, and letting go keeps it there."
            )
            spring = bool((self.wiz.answers.picks.get(a.id) or {}).get("relative"))
            how.setCurrentIndex(1 if spring else 0)
            how.currentIndexChanged.connect(lambda i, aid=a.id: self._how(aid, i))
            h.addWidget(how)
        key = _key_button(x.name, lambda _=False, aid=a.id: self._listen(aid), "move the axis")
        h.addWidget(key)
        more = _more_button(x.name, lambda _=False, aid=a.id: self._menu(aid))
        h.addWidget(more)
        pick = None
        if self.listener.error():  # NOVA can't read sticks here: a list instead
            pick = QComboBox()
            pick.setAccessibleName(f"Axis for {x.name}")
            pick.addItem(UNBOUND, None)
            for inst in self._sticks():
                for t in AXIS_NAMES:
                    for inv in (False, True):
                        pick.addItem(B.axis_text(inst, t, inv), (inst, t, inv))
            pick.currentIndexChanged.connect(lambda _i, aid=a.id: self._picked(aid))
            h.addWidget(pick)
        r = _Row(status, key, more, a, box.note, x)
        r.pick = pick
        self.widgets[a.id] = r
        return box

    def items(self, aid: str) -> list:
        """What an axis row's menu offers right now."""
        got = self._answer(aid)
        out: list = []  # clicking the key listens: the menu has the rest
        if got is not None:
            word = "Don't Invert" if got[2] else "Invert"
            out.append((word, lambda: self._flip(aid, not got[2])))
        d = B.stick_default(self.wiz.session, self.wiz.answers, self._target(aid), axis=True)
        if d is not None and (got is None or got[:2] != d):
            text = B.axis_text(*d)
            out.append((f"Use the Game Default ({text})", lambda: self._default_axis(aid)))
        started = (self.wiz.answers.picks.get(self._target(aid)) or {}).get("axis", {})
        if got is not None and not started.get("default"):
            out.append(("Reset", lambda: self._reset(aid)))
        return out

    def _menu(self, aid: str) -> None:
        _pop(self, self.widgets[aid].more, self.items(aid))

    def _default_axis(self, aid: str) -> None:
        d = B.stick_default(self.wiz.session, self.wiz.answers, self._target(aid), axis=True)
        if d is None:
            return
        if self.active == aid:
            self.active = None
            self.listener.stop_axes()
        self.wiz.answers.set_axis(self._target(aid), *d, False)
        self._show(aid)
        self.changed.emit()

    def _flip(self, aid: str, on: bool) -> None:
        got = self._answer(aid)
        if got is None or got[2] == on:
            return
        self.wiz.answers.set_axis(self._target(aid), got[0], got[1], on)
        self._show(aid)
        self.changed.emit()

    def _reset(self, aid: str) -> None:
        """Forget the move: back to the axis it had, or the game's default."""
        self.wiz.answers.clear_axis(self._target(aid))
        _fill_defaults(self.wiz, axes=[self._target(aid)])
        r = self.widgets[aid]
        if r.pick is not None:
            r.pick.blockSignals(True)
            r.pick.setCurrentIndex(0)
            r.pick.blockSignals(False)
        self._show(aid)
        self.changed.emit()

    def _now(self, aid: str) -> str:
        got = self._answer(aid)
        if got:
            return B.axis_text(*got)
        a = self.wiz.session.action(self._target(aid))
        return ", ".join(
            B.axis_text(b.instance, b.input)
            for i in self._sticks()
            for b in B.stick_binds(a, i)
            if b.input in B.AXIS_WORDS
        )

    def _show(self, aid: str, note: str = "") -> None:
        from dudecmd.binds.axes import move_words

        r = self.widgets[aid]
        x = r.extra
        got = self._answer(aid)
        live = self.active == aid
        _show_key(r.key, self._now(aid), live)
        d = B.stick_default(self.wiz.session, self.wiz.answers, self._target(aid), axis=True)
        if note:
            msg, name = note, "warnText"
        elif live:
            msg, name = f"Move the axis you want, the way that should {x.toward}.", "accentText"
        elif got:
            words = move_words(got[1], got[2])
            msg = f"✓ {words.capitalize() if words else 'Moved'} to {x.toward}"
            name = "okText"
        elif d is not None and not self._now(aid):
            msg, name = f"Game default: {B.axis_text(*d)}", "muted"
        else:
            msg, name = "", "muted"
        r.status.setText(msg)
        r.status.setVisible(bool(msg))
        _restyle(r.status, name)
        _menu_tip(r.more, self.items(aid))

    def _meter(self, stick, off: float) -> None:
        from dudecmd.binds.axes import MOVED

        on = self.active is not None and self.listener.axes_on
        self.meter_text.setVisible(on)
        self.meter.setVisible(on)
        if stick is None:
            self.meter_text.setText("Listening for an axis")
            self.meter.setValue(0)
        else:
            self.meter_text.setText(f"Hearing {stick}")
            self.meter.setValue(min(100, int(abs(off) / MOVED * 100)))

    def _listen(self, aid: str) -> None:
        was, self.active = self.active, aid
        if self.active_press is not None:  # from a button row to an axis
            self.active_press = None
            self.listener.stop()
            for b in self.presses:
                self._show_press(b)
        self.listener.start_axes()
        if was and was in self.widgets:
            self._show(was)
        self._show(aid)
        self._meter(None, 0.0)

    def left(self) -> None:
        super().left()
        self.listener.stop_axes()
        self.active_press = None
        was, self.active = self.active, None
        self._meter(None, 0.0)
        if was in self.widgets:
            self._show(was)

    def _heard(self, stick, token: str) -> None:
        """A button for a Buttons row (strafe up on a hat)."""
        aid = self.active_press
        if aid is None:
            return
        inst = self.instance_of(stick)
        if inst is None or inst not in self._sticks():
            self._show_press(aid, "That's not one of the sticks you picked. Use one of those.")
            return
        for other in self._sticks():  # one stick input per action
            if other != inst and B.stick_input(self.wiz.session, self.wiz.answers, aid, other):
                self.wiz.answers.set_press(aid, other, "")
        self.wiz.answers.set_press(aid, inst, token)
        self.active_press = next(
            (b for b in self.presses if b != aid and not self._press_now(b)), None
        )
        if self.active_press is None:
            self.listener.stop()
        for b in self.presses:
            self._show_press(b)
        self.changed.emit()

    def _how(self, aid: str, index: int) -> None:
        """Lever or spring: the same axis moves to the matching action."""
        got = self._answer(aid)
        self.wiz.answers.clear_axis(self._target(aid))
        self.wiz.answers.picks.setdefault(aid, {})["relative"] = index == 1
        if got:
            self.wiz.answers.set_axis(self._target(aid), *got)
        self._show(aid)
        self.changed.emit()

    def _picked(self, aid: str) -> None:
        value = self.widgets[aid].pick.currentData()
        if value is None:
            self.wiz.answers.clear_axis(self._target(aid))
        else:
            self.wiz.answers.set_axis(self._target(aid), *value)
        self._show(aid)
        self.changed.emit()

    def _moved(self, stick, axis: int, value: float) -> None:
        from dudecmd.binds.axes import axis_token

        aid = self.active
        if aid is None:
            return
        key = (stick.guid, stick.occurrence, stick.name, axis)
        got = self.watch.feed(key, value)
        inst = self.instance_of(stick)
        if got is None:
            if key not in self.watch.held and axis_token(axis):
                where = f"Stick {inst}" if inst else stick.name
                off = value - self.watch.rest.get(key, value)
                self._meter(f"{where}, {B.AXIS_WORDS[axis_token(axis)]}", off)
            return
        if inst is None or inst not in self._sticks():
            self._show(aid, "That's not one of the sticks you picked. Use one of those.")
            return
        for other, w in self.widgets.items():
            o = self._answer(other)
            if other != aid and o and (o[0], o[1]) == (inst, got.token):
                self._show(aid, f"That axis is {w.extra.name} already. Move another one.")
                return
        self.wiz.answers.set_axis(self._target(aid), inst, got.token, got.invert)
        self.active = next((x for x in self.widgets if not self._answer(x)), None)
        if self.active is None:
            self.listener.stop_axes()
        self._meter(None, 0.0)
        for x in self.widgets:
            self._show(x)
        self.changed.emit()


# -- 5. one button or two --
class ChoicesPage(BuilderPage):
    """The choices that aren't on the essentials pages (those are answered on their own
    rows): VTOL, door locks, and for Total Binding every other one the game offers."""

    def __init__(self, wiz: KeybindBuilder, choices) -> None:
        super().__init__(
            "Toggle or Separate Keys?",
            "The game lets these switch with one key, or turn on and off with separate "
            "keys. Separate keys suit voice: “gear down” never raises it.",
        )
        self.wiz = wiz
        rows = scroll_body(self)
        sits = list(dict.fromkeys(c.situation for c in choices))
        for sid in sits:
            if len(sits) > 1:
                sit = wiz.data.get(sid)
                rows.addWidget(label(sit.name if sit else sid, "groupTitle"))
            for c in (c for c in choices if c.situation == sid):
                rows.addWidget(self._row(c))
            rows.addSpacing(6)
        rows.addStretch(1)

    def _row(self, c) -> QFrame:
        from dudecmd.ui.suggest_dialog import _segments

        box = QFrame()
        box.setObjectName("builderRow")
        h = QHBoxLayout(box)
        h.setContentsMargins(12, 8, 8, 8)
        h.setSpacing(10)
        h.addWidget(label(title_case(c.name), "cardTitle"), 1)
        options = choice_options(c) if c.is_hold else [
            (k, t if k != B.SEPARATE else f"{c.on_word} & {c.off_word}", tip)
            for k, t, tip in CHOICE_TEXT
        ]  # fmt: skip
        seg, group, buttons = _segments(options, lambda k, c=c: self._pick(c, k))
        box._group = group  # keep the group alive with the row
        h.addLayout(seg)
        buttons[self.wiz.answers.choices.get(c.toggle, B.TOGGLE)].setChecked(True)
        return box

    def _pick(self, c, k: str) -> None:
        choose(self.wiz.answers, c, k)
        self.changed.emit()


# -- 6. everything else --
class RestPage(BuilderPage):
    optional = True

    def __init__(self, wiz: KeybindBuilder) -> None:
        super().__init__(
            "Everything Else",
            "What about the rest of each part of the game, the actions with no key?",
        )
        self.wiz = wiz
        self.rows = scroll_body(self)
        self.built = False

    def entering(self) -> None:
        if self.built:
            return
        self.built = True
        from dudecmd.ui.suggest_dialog import _segments

        taken = set()
        for sid in self.wiz.answers.situations:
            sit = self.wiz.data.get(sid)
            n = len(B.rest_actions(self.wiz.session, sit, taken))
            box = QFrame()
            box.setObjectName("builderRow")
            v = QVBoxLayout(box)
            v.setContentsMargins(12, 8, 12, 10)
            v.setSpacing(6)
            head = QHBoxLayout()
            head.addWidget(label(sit.name, "cardTitle"), 1)
            head.addWidget(tag(f"{n} without a key" if n else "Every action has a key"))
            v.addLayout(head)
            seg, group, buttons = _segments(REST_TEXT, lambda k, sid=sid: self._pick(sid, k))
            box._group = group
            v.addLayout(seg)
            for b in buttons.values():
                b.setEnabled(n > 0)
            buttons[B.rest_answer(self.wiz.answers, sid)].setChecked(True)
            self.rows.addWidget(box)
        self.rows.addStretch(1)

    def _pick(self, sid: str, k: str) -> None:
        self.wiz.answers.rest[sid] = k
        self.changed.emit()


# -- a whole group (B2) --
class FilePage(BuilderPage):
    def __init__(self, wiz: KeybindBuilder) -> None:
        super().__init__(
            "Which Keybinds?",
            "Start with the keybinds you use now, or a layout file: one you exported in "
            "Star Citizen, a friend's, or a copy NOVA saved after a run.",
        )
        self.wiz = wiz
        from dudecmd.binds import layout_import as L

        self.box = QVBoxLayout()
        self.box.setSpacing(8)
        self.body.addLayout(self.box)
        self.group = card_group(self)
        self.cards: dict[str, ChoiceCard] = {}
        now = ChoiceCard("The Keybinds You Use Now", "As they are in the game.")
        self.group.addButton(now)
        now.setChecked(not wiz.answers.layout)
        now.toggled.connect(lambda on: on and self._pick(""))
        self.box.addWidget(now)
        self.cards[""] = now
        self.box.addWidget(label("Or a Layout File, Newest First", "groupTitle"))
        for f in L.layout_files(wiz.origin.mappings)[:6]:
            self._add(f)
        if wiz.answers.layout and wiz.answers.layout not in self.cards:
            self._add(Path(wiz.answers.layout))
        browse = QPushButton("Choose a File")
        browse.clicked.connect(self._browse)
        self.body.addLayout(_left(browse))
        self.error = label("", "warnText", wrap=True)
        self.error.setVisible(False)
        self.body.addWidget(self.error)
        self.body.addStretch(1)

    def _add(self, f: Path) -> None:
        import time

        from dudecmd.binds import layout_import as L

        try:
            when = time.strftime("%d %b %Y", time.localtime(f.stat().st_mtime)).lstrip("0")
        except OSError:
            when = ""
        c = ChoiceCard(L.layout_name(f), f"{f.name}" + (f" · saved {when}" if when else ""))
        self.group.addButton(c)
        c.setChecked(str(f) == self.wiz.answers.layout)
        c.toggled.connect(lambda on, p=str(f): on and self._pick(p))
        self.box.addWidget(c)
        self.cards[str(f)] = c

    def _browse(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        path, _ = QFileDialog.getOpenFileName(
            self, "Choose a Layout File", str(self.wiz.session.mappings), "Layout files (*.xml)"
        )
        if not path:
            return
        path = str(Path(path))
        if path not in self.cards:
            self._add(Path(path))
        self.cards[path].setChecked(True)

    def _pick(self, path: str) -> None:
        from dudecmd.binds import layout_import as L

        a = self.wiz.answers
        if (a.layout or "") != path:
            a.take, a.devices = [], {}
        a.layout = path or None
        if not path:  # the keybinds you use now
            self.wiz._parsed_path, self.wiz.parsed = None, None
            self.error.setVisible(False)
            self.changed.emit()
            return
        self.wiz._parsed_path = path
        try:
            self.wiz.parsed = L.read_layout(Path(path))
            self.error.setVisible(False)
        except L.LayoutError as exc:
            self.wiz.parsed = None
            self.error.setText(str(exc))
            self.error.setVisible(True)
        self.changed.emit()

    def complete(self) -> bool:
        if not self.wiz.answers.layout:
            return True  # the keybinds you use now
        return self.wiz.layout_file() is not None


class SticksPage(BuilderPage):
    """Only when the file's sticks don't line up with yours by name. The player presses a
    button on the stick they mean (DESIGN.md §11, confirm by input); a list is the
    fallback."""

    def __init__(self, wiz: KeybindBuilder, unmatched: list[int], listener=None) -> None:
        super().__init__(
            "Which Stick Is Which?",
            "The file's sticks don't have the same names as yours. For each one, press any "
            "button on the stick that should get its binds.",
        )
        self.wiz = wiz
        from PySide6.QtWidgets import QComboBox

        from dudecmd.binds import devices as D
        from dudecmd.binds import layout_import as L
        from dudecmd.ui.widgets.stick_listen import StickListener

        self.game = D.game_sticks(wiz.session.actionmaps)
        self.listener = listener or StickListener(self, hub=wiz.stick_hub)
        self.listener.pressed.connect(self._pressed)
        theirs = L._sticks(wiz.layout_file().devices)
        self.rows: list[tuple[int, QPushButton, QLabel, QComboBox]] = []
        self.active: int | None = None
        for inst in unmatched:
            box = QFrame()
            box.setObjectName("builderRow")
            h = QHBoxLayout(box)
            h.setContentsMargins(12, 8, 12, 8)
            h.setSpacing(10)
            names = QVBoxLayout()
            names.setSpacing(2)
            names.addWidget(label(f"Stick {inst} in the file: {theirs.get(inst, '')}", "cardTitle"))
            status = label("", "muted", wrap=True)
            names.addWidget(status)
            h.addLayout(names, 1)
            listen = QPushButton("Press a Button on It")
            listen.clicked.connect(lambda _=False, inst=inst: self._listen(inst))
            h.addWidget(listen)
            pick = QComboBox()
            pick.setAccessibleName(f"Or pick a stick for the file's stick {inst}")
            pick.addItem("Leave its binds out", 0)
            for g in self.game:
                pick.addItem(f"Stick {g.instance}: {g.name}", g.instance)
            pick.setCurrentIndex(max(0, pick.findData(wiz.answers.devices.get(str(inst), 0))))
            pick.currentIndexChanged.connect(
                lambda _i, inst=inst, p=pick: self._picked(inst, p.currentData())
            )
            h.addWidget(pick)
            self.body.addWidget(box)
            self.rows.append((inst, listen, status, pick))
        self.body.addWidget(
            label("Nothing happens? Pick from the list instead.", "muted", wrap=True)
        )
        self.body.addStretch(1)
        for inst, *_ in self.rows:
            self._show(inst)

    def _row(self, inst: int):
        return next(r for r in self.rows if r[0] == inst)

    def entering(self) -> None:
        err = self.listener.error()
        if err:
            for row in self.rows:
                row[1].setEnabled(False)
            self.wiz.say("NOVA can't read sticks here, so pick from the lists.")
            return
        first = next((i for i, *_ in self.rows if str(i) not in self.wiz.answers.devices), None)
        if first is not None:
            self._listen(first)

    def left(self) -> None:
        self.listener.stop()
        self.active = None
        for inst, *_ in self.rows:
            self._show(inst)

    def _listen(self, inst: int) -> None:
        self.active = inst
        self.listener.start()
        for i, *_ in self.rows:
            self._show(i)

    def _show(self, inst: int, note: str = "") -> None:
        _i, listen, status, _pick = self._row(inst)
        mine = self.wiz.answers.devices.get(str(inst))
        if self.active == inst:
            text, name = "Press any button on the stick for these binds.", "accentText"
        elif mine:
            g = next((g for g in self.game if g.instance == mine), None)
            text, name = f"Your stick {mine}: {g.name if g else ''}".strip(), "muted"
        elif mine == 0:
            text, name = "Its binds are left out.", "muted"
        else:
            text, name = "Not picked yet.", "muted"
        status.setText(note or text)
        status.setObjectName(name)
        status.style().unpolish(status)
        status.style().polish(status)
        listen.setText("Listening" if self.active == inst else "Press a Button on It")

    def _pressed(self, stick, _token: str) -> None:
        from dudecmd.binds import devices as D

        inst = self.active
        if inst is None:
            return
        m = D.game_stick_for(stick, self.listener.connected(), self.game)
        if m is None:
            self._show(inst, f"Star Citizen doesn't list {stick.name or 'that stick'}. "
                             "Pick from the list.")  # fmt: skip
            return
        self._set(inst, m.stick.instance)
        note = ""
        if m.assumed:
            note = (
                f"Your stick {m.stick.instance}: {m.stick.name}. Two of your sticks look the "
                "same, so this assumes Star Citizen counts them in the order Windows does. "
                "If binds land on the other stick, pick it from the list."
            )
        # On to the next one that still needs an answer.
        nxt = next((i for i, *_ in self.rows if str(i) not in self.wiz.answers.devices), None)
        self.active = nxt
        if nxt is None:
            self.listener.stop()
        for i, *_ in self.rows:
            self._show(i, note if i == inst else "")

    def _set(self, inst: int, mine: int) -> None:
        _i, _l, _s, pick = self._row(inst)
        pick.blockSignals(True)
        pick.setCurrentIndex(max(0, pick.findData(mine)))
        pick.blockSignals(False)
        self.wiz.answers.devices[str(inst)] = int(mine)
        self.changed.emit()

    def _picked(self, inst: int, mine: int) -> None:
        if self.active == inst:
            self.active = None
        self.wiz.answers.devices[str(inst)] = int(mine)
        self._show(inst)
        self.changed.emit()


def _clear(lay) -> None:
    """Empty a layout now: hidden at once, deleted when Qt gets to it."""
    while lay.count():
        it = lay.takeAt(0)
        if it.layout() is not None:
            _clear(it.layout())
        w = it.widget()
        if w is not None:
            w.hide()
            w.deleteLater()


def _many(n: int, one: str, more: str = "") -> str:
    return f"{n} {one if n == 1 else (more or one + 's')}"


def _left(w: QWidget) -> QHBoxLayout:
    h = QHBoxLayout()
    h.addWidget(w)
    h.addStretch(1)
    return h


def _right(w: QWidget) -> QHBoxLayout:
    h = QHBoxLayout()
    h.addStretch(1)
    h.addWidget(w)
    return h


# -- 7. review --


class ReviewPage(BuilderPage):
    apply_text = "Apply"

    def __init__(self, wiz: KeybindBuilder) -> None:
        super().__init__("Review", "")
        self.wiz = wiz
        self.rows = scroll_body(self)
        self.planned: list[B.Planned] = []
        self.shared: dict[str, list[str]] = {}

    def entering(self) -> None:
        from PySide6.QtGui import QGuiApplication

        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.planned = B.plan(self.wiz.session, self.wiz.data, self.wiz.answers)
            self.wiz.problems = B.check(self.wiz.session, self.planned)
            sticks = self.wiz.answers if self.wiz.answers.uses_sticks else None
            self.shared = B.shared(self.wiz.session, self.planned, sticks, self.wiz.data)
        finally:
            QGuiApplication.restoreOverrideCursor()
        _clear(self.rows)
        n = len(self.planned)
        bad = len(self.wiz.problems)
        self.subtitle = (
            "Nothing to change. Go back and pick something, or close."
            if not n
            else f"{n} keybind{'s' if n != 1 else ''} to change. Apply asks whether to change "
            "your keybinds or save a layout file."
            + (f" {bad} need{'s' if bad == 1 else ''} another key first." if bad else "")
        )
        self.wiz.sub.setText(self.subtitle)
        mine = {p.action.id for p in self.planned}
        shares = {aid: names for aid, names in self.shared.items() if aid in mine}
        if shares:  # allowed, and said once at the top, with the whole list a click away
            note = SharedNote()
            labels = {p.action.id: p.action.label for p in self.planned}
            note.set(
                [f"{labels[aid]}: {', '.join(names)}" for aid, names in shares.items()],
                f"{_many(len(shares), 'keybind shares', 'keybinds share')} a key or button "
                "with another action. That's allowed.",
            )
            self.rows.addWidget(note)
        by_sit: dict[str, list[B.Planned]] = {}
        for p in self.planned:
            by_sit.setdefault(p.situation, []).append(p)
        for sit in self.wiz.data.situations:
            items = by_sit.get(sit.id)
            if not items:
                continue
            self.rows.addSpacing(4)
            self.rows.addWidget(label(f"{sit.name} ({len(items)})", "section"))
            for p in items:
                self.rows.addWidget(self._row(p))
        if by_sit.get(""):
            self.rows.addSpacing(4)
            self.rows.addWidget(
                label(f"Unbound From a Shared Button ({len(by_sit[''])})", "section")
            )
            for p in by_sit[""]:
                self.rows.addWidget(self._row(p))
        self.rows.addStretch(1)
        self.changed.emit()

    def _row(self, p: B.Planned) -> QWidget:
        w = QFrame()
        w.setObjectName("builderRow")
        h = QHBoxLayout(w)
        h.setContentsMargins(12, 6, 12, 6)
        h.setSpacing(10)
        h.addWidget(label(p.action.label), 1)
        h.addWidget(tag(p.why))
        if p.old:
            h.addWidget(tag(p.old, "keyChip"))
            h.addWidget(tag("→"))
        new = tag(p.new or UNBOUND, "keyChip")
        h.addWidget(new)
        problem = self.wiz.problems.get(p.action.id)
        if problem:
            warn = label(f"⚠ {problem}", "warnText")
            warn.setToolTip("Go back and pick another key for it.")
            h.addWidget(warn)
        elif self.shared.get(p.action.id):
            names = self.shared[p.action.id]
            warn = label("⚠ Shared", "warnText")
            warn.setToolTip(B.shared_text(names) + ":\n" + "\n".join(names))
            warn.setAccessibleName(B.shared_text(names))
            h.addWidget(warn)
        return w

    def complete(self) -> bool:
        return bool(self.planned) and not self.wiz.problems


class KeybindBuilder(BuilderShell):
    def __init__(self, session: BindSession, config: dict, *, game_running: bool = False,
                 parent=None) -> None:  # fmt: skip
        super().__init__("Keybind Builder (Beta)", parent)
        self.origin = session  # the player's own keybinds: what Apply changes
        self.session = session  # or, starting from a layout file, a copy with it loaded
        self._base_for = None
        self.config = config
        self.data = Situations.load()
        self.answers = B.Answers.from_config(config)
        goal = self.answers.goal
        if goal is not None and goal not in {g for g, _t, _d in GOALS}:
            self.answers.goal = OLD_GOALS.get(goal)  # a way to start this version has
            if self.answers.goal is None:
                self.answers.page = ""
        self.problems: dict[str, str] = {}
        self.parsed = None
        self._parsed_path = None
        self.stick_hub = None  # tests give a fake; None: the app's shared SDL thread
        self.game_running = game_running
        self.note = label("", "warnText", wrap=True)
        self.note.setVisible(False)
        self.layout().insertWidget(self.layout().count() - 1, self.note)
        self._goal = GoalPage(self)
        self._fixed = [self._goal]
        self._kept: dict[str, BuilderPage] = {}
        self._built_for = None
        self._kind_for: bool | None = None
        self._rebuild()
        start = next((i for i, p in enumerate(self.pages) if _key(p) == self.answers.page), 0)
        # Reopening goes back to where you were, but never past a page that needs an answer.
        for i in range(start):
            if not self.pages[i].complete():
                start = i
                break
        self.go(start)

    def _rebuild(self) -> None:
        """The pages after Where You'll Use It depend on the answers so far."""
        a = self.answers
        devices = tuple(sorted(a.devices.items())) if a.goal in B.LOADED else ()
        kind = a.uses_sticks
        if a.goal in B.WALKS and kind != self._kind_for:  # keyboard or sticks: their parts
            if self._kind_for is not None or not a.situations:
                a.situations = B.first_parts(self.data, a)
            self._kind_for = kind
        allowed = B.offered(self.data, a)
        a.situations = [sid for sid in a.situations if sid in allowed]
        key = (a.goal, a.setup, tuple(a.situations), a.layout, self._unmatched(), devices)
        if key == self._built_for:
            return
        self._built_for = key
        pages: list[BuilderPage] = [self._goal]
        old = {_key(p): p for p in self.pages}
        if self._use_session():  # the keybinds the pages show changed: build them anew
            old = {}
        pages.append(self._keep(SetupPage))
        if a.uses_sticks:
            was = old.get("YourSticksPage")
            pages.append(was if was and was.setup == a.setup else YourSticksPage(self))
            if self._uses_vjoy():
                pages.append(self._keep(ModifierPage))
        if a.goal == B.BASE:  # which keybinds: yours as they are, or a file
            pages.append(self._keep(FilePage))
            if key[4]:
                pages.append(SticksPage(self, list(key[4])))
        was = old.get("SituationsPage")  # keyboard and sticks cover different parts
        pages.append(was if was and was.sticks == kind else SituationsPage(self))
        sits = [self.data.get(s) for s in a.situations]
        for s in sits:
            if a.uses_sticks:
                k, kind = f"sticks:{s.id}", StickEssentialsPage
            else:
                k, kind = f"essentials:{s.id}", EssentialsPage
            pages.append(old.get(k) or kind(self, s))
            if a.uses_sticks and s.axes:
                pages.append(old.get(f"axes:{s.id}") or StickAxesPage(self, s))
        choices = B.choices_for(self.data, a)
        if choices and not a.uses_sticks:
            pages.append(ChoicesPage(self, choices))
        if not a.uses_sticks:  # free key combos: a keyboard run's
            pages.append(RestPage(self))
        pages.append(ReviewPage(self))
        self.set_pages(pages)

    def _use_session(self) -> bool:
        """A Blank Slate or Your Keybinds: the pages work on a copy, emptied or with the
        layout file loaded. The defaults: the player's own. True when that changed."""
        a = self.answers
        layout = a.layout if a.goal == B.BASE and self.layout_file() is not None else None
        want = (a.goal, layout, tuple(sorted(a.devices.items())), a.uses_sticks)
        if a.goal not in B.LOADED:
            session, self._base_for = self.origin, None
        elif want == self._base_for:
            return False
        else:
            from dataclasses import replace

            start = replace(a, layout=layout)
            session, self._base_for = B.start_session(self.origin, self.data, start), want
        changed = session is not self.session
        self.session = session
        return changed

    def _uses_vjoy(self) -> bool:
        from dudecmd.binds import stick_check as SC
        from dudecmd.binds.devices import game_sticks

        return any(SC.is_vjoy(g.name, g.ids) for g in game_sticks(self.session.actionmaps))

    def keeps(self, page: BuilderPage) -> bool:
        return page is self._goal or page in self._kept.values()

    def _keep(self, kind) -> BuilderPage:
        """Pages that only gather answers stay the same widget while the goal moves."""
        name = kind.__name__
        if name not in self._kept:
            self._kept[name] = kind(self)
        return self._kept[name]

    def _decides(self, page: BuilderPage) -> bool:
        """Answering this page can change which pages come after it."""
        return page is self._goal or isinstance(
            page, SituationsPage | SetupPage | FilePage | SticksPage
        )

    def leaving(self, page: BuilderPage) -> None:
        if self._decides(page):
            self._rebuild()

    def count_known(self) -> bool:
        return not any(self._decides(p) for p in self.pages[self.index :])

    def layout_file(self):
        """The picked layout file, read (None when there's none or it can't be read)."""
        from dudecmd.binds import layout_import as L

        path = self.answers.layout
        if not path:
            return None
        if self.parsed is None or self._parsed_path != path:
            self._parsed_path = path
            try:
                self.parsed = L.read_layout(Path(path))
            except L.LayoutError:
                self.parsed = None
        return self.parsed

    def _unmatched(self) -> tuple[int, ...]:
        from dudecmd.binds import layout_import as L

        if self.answers.goal != B.BASE or not self.answers.uses_sticks:
            return ()  # a keyboard run takes no stick binds from the file
        if self.layout_file() is None:
            return ()
        _m, left = L.match_sticks(self.layout_file().devices, L.my_devices(self.origin))
        return tuple(left)

    def went(self, page: BuilderPage) -> None:
        self.say("")
        self.answers.page = _key(page)
        self.answers.to_config(self.config)

    def say(self, text: str) -> None:
        self.note.setText(text)
        self.note.setVisible(bool(text))

    def has_answers(self) -> bool:
        return not self.answers.empty()

    def planned(self) -> list[B.Planned]:
        page = self.pages[-1]
        return list(page.planned) if isinstance(page, ReviewPage) else []

    def changes(self):
        return [c for p in self.planned() for c in p.changes()]

    def finish(self) -> None:
        self.answers.to_config(self.config)
        self.accept()


def _key(page: BuilderPage) -> str:
    if isinstance(page, EssentialsPage):
        return f"essentials:{page.sit.id}"
    if isinstance(page, StickEssentialsPage):
        return f"sticks:{page.sit.id}"
    if isinstance(page, StickAxesPage):
        return f"axes:{page.sit.id}"
    return type(page).__name__


def build_keybinds(parent, service):
    """The whole flow: build, ask how to add them, apply. Returns Told, or None."""
    from PySide6.QtGui import QGuiApplication

    from dudecmd import system
    from dudecmd.binds.session import LAYOUT
    from dudecmd.binds.writer import WriteError
    from dudecmd.store.config import save_config
    from dudecmd.ui.suggest_dialog import HowDialog, Told, open_folder_of, session_for, undo_for

    QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        session = session_for(service)
        running = system.game_running()
    finally:
        QGuiApplication.restoreOverrideCursor()
    if session is None:
        return Told("Pick your Star Citizen folder first, in Settings › General.")
    dlg = KeybindBuilder(session, service.config, game_running=running, parent=parent)
    ok = dlg.exec() == QDialog.DialogCode.Accepted
    save_config(service.config)  # answers are kept, so it reopens where it left off
    if not ok:
        return None
    changes = dlg.changes()
    if not changes:
        return None
    how = HowDialog(parent, default_name="NOVA Builder", folder=session.mappings)
    if how.exec() != QDialog.DialogCode.Accepted or how.how() is None:
        return None
    n = len(changes)
    many = f"{n} keybind{'s' if n != 1 else ''}"
    try:
        out = session.apply(changes, how.how(), f"Keybind Builder: {many}",
                            layout_name=how.name.text())  # checks the game again  # fmt: skip
    except (WriteError, OSError) as exc:
        return Told(f"Couldn't change the keybinds. {exc}")
    copy = None
    if out.how != LAYOUT:  # a copy as a layout file too, so nothing is lost
        copy = save_copy(session, changes)
    B.clear(service.config)
    save_config(service.config)
    added = offer_voice_commands(parent, service, dlg.planned())
    undo = undo_for(service, session, out, changes)
    also = f" Added {added} voice command{'s' if added != 1 else ''}." if added else ""
    again = " Run the Keybind Builder again any time for more, like keys for voice commands."
    if out.how == LAYOUT:
        return Told(
            f"Saved {out.layout.name} with {many}, in {out.layout.parent}. In Star Citizen, "
            f"load it from Options › Keybindings › Control Profiles.{also}{again}",
            open_folder_of(out.layout),
            "Open Folder",
        )
    saved = (
        f" A copy is saved as {copy.stem.removeprefix('layout_')}: load it from Options › "
        "Keybindings › Control Profiles if the game ever loses them."
        if copy is not None
        else ""
    )
    if out.how == "queued":
        return Told(
            f"{many.capitalize()} change when Star Citizen closes.{saved}{also}{again}",
            open_folder_of(copy) if copy is not None else undo,
            "Open Folder" if copy is not None else "Undo",
        )
    kept = (
        " Your keybinds from before are saved in the game as the layout "
        "“Before_NOVA”: load it from Star Citizen's keybinding options to go back."
        if out.before
        else ""
    )
    return Told(f"Changed {many}.{also}{kept}{saved}{again}", undo)


def save_copy(session, changes) -> Path | None:
    """The builder's changes as a layout file in Controls/Mappings, named for today.
    While the game runs, changes wait for it to close; this copy can be loaded at once,
    and stays if the game writes over the keybinds."""
    import datetime

    from dudecmd.binds.session import LAYOUT
    from dudecmd.binds.writer import WriteError

    name = f"NOVA_Builder_{datetime.date.today():%Y-%m-%d}"
    try:
        return session.apply(changes, LAYOUT, "Keybind Builder copy", layout_name=name).layout
    except (WriteError, OSError):
        return None


def offer_voice_commands(parent, service, planned: list[B.Planned]) -> int:
    """Step 10: offer a voice command for each new keybind that has none. Returns how
    many were added."""
    from dudecmd.ui.widgets.confirm import confirm

    cs = service.commands
    have = {c.action_id for c in cs.commands if c.phrases}
    fresh = [p for p in planned if p.combo is not None and p.action.id not in have]
    fillers = tuple(service.config.get("recognition", {}).get("fillers") or ())
    phrases = B.voice_phrases(fresh, cs.all_phrases(), fillers)
    if not phrases:
        return 0
    n = len(phrases)
    examples = " or ".join(f"“{s}”" for s in list(phrases.values())[:2])
    if not confirm(
        parent,
        "Add Voice Commands?",
        f"One for each new keybind, named after it: say {examples} to press it. "
        f"{n} command{'s' if n != 1 else ''}. You can change the phrases on the Commands page.",
        "Add Commands",
    ):
        return 0
    for aid, phrase in phrases.items():
        cmd = cs.add(aid)
        if phrase not in cmd.phrases:
            cmd.phrases.append(phrase)
    service.commands_changed()
    return n
