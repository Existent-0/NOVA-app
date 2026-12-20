"""The Contract Board (spec 7.5, 7.6, D6 and D7). Overlay only (Q9).

The board is an overlay you can click (PanelOverlay): opened by its hotkey, "show
contracts", or Overlay Focus. Five views: Stops ("what do I do where?", with PICK UP and
DROP OFF under each place), Plan (the stops in the fastest order, with travel times; see
dudecmd/routes), Routes (From → To, the same cargo merged), Contracts, Cargo.
Contracts with nothing to haul are listed under Other Contracts in every view. Cross off a
leg with its box, drag a stop by its grip (or use its menu), fill in a field the game
didn't log ("not logged") or a "~" guess, hide or remove a contract.

Pinned, it stays on screen while you play, click-through like a pinned note, so you see
every stop at once without opening it.
"""

from __future__ import annotations

import time
from html import escape

from PySide6.QtCore import QEvent, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QCompleter,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from dudecmd.contracts.board import (
    Step,
    by_cargo,
    by_route,
    by_stop,
    move_stop,
    one_place,
    others,
    pin_positions,
    short_name,
    use_order,
)
from dudecmd.contracts.gamedata import GameData
from dudecmd.contracts.model import ContractStore
from dudecmd.ui.overlays.panel import GRIP, PanelOverlay
from dudecmd.ui.widgets.common import PALETTE, ShrinkTitle, join_segments, label

VIEWS = (
    ("stop", "Stops"),
    ("plan", "Plan"),
    ("route", "Routes"),
    ("contract", "Contracts"),
    ("cargo", "Cargo"),
)
GOAL_NAMES = (("time", "Least time"), ("distance", "Least distance"), ("jumps", "Fewest jumps"))
WHAT = {"pickup": "Pick up", "dropoff": "Drop off"}
FRESH_S = 8  # a contract just read from a mobiGlas page stands out this long
# Each section says what it is in words; the color and arrow only help it stand out.
SECTION = {"pickup": ("↑", "PICK UP", "info"), "dropoff": ("↓", "DROP OFF", "success")}


def _muted(text: str) -> str:
    return f'<span style="color:{PALETTE["muted"]}">{escape(text)}</span>'


def _field(value, sure: str) -> str:
    """A field as it should read: sure plainly, a guess muted with "~", and one the game
    didn't log says so. Nothing unsure looks sure."""
    if sure == "unknown" or value in (None, ""):
        return _muted("not logged")
    if sure == "guess":
        return _muted(f"~{value}")
    return escape(str(value))


def _amount(leg, *, fresh: bool = False, reads: bool = False) -> str:
    """ "7 SCU Waste", "~Stims · SCU not logged", or "Cargo and SCU not logged".
    `reads`: mobiGlas pages are read, so a gap says how to fill it. `fresh`: just read
    from one, so it stands out for a moment."""
    if leg is None:
        return ""
    gaps = [f for f in ("cargo", "scu") if leg.sureness(f) == "unknown" or not getattr(leg, f)]
    if not gaps:
        text = (
            f"{_field(leg.scu, leg.sureness('scu'))} SCU {_field(leg.cargo, leg.sureness('cargo'))}"
        )
        if fresh:
            text = f'<span style="color:{PALETTE["success"]}"><b>{text}</b></span> ' + _muted(
                "· read from mobiGlas"
            )
        return text
    if len(gaps) == 2:
        return _muted("Open in mobiGlas for cargo and SCU" if reads else "Cargo and SCU not logged")
    if gaps == ["scu"]:
        gap = "· open in mobiGlas for SCU" if reads else "· SCU not logged"
        return f"{_field(leg.cargo, leg.sureness('cargo'))} {_muted(gap)}"
    gap = "· open in mobiGlas for cargo" if reads else "· cargo not logged"
    return f"{_field(leg.scu, leg.sureness('scu'))} SCU {_muted(gap)}"


def _muted_html(html: str) -> str:
    """Already-escaped text, muted."""
    return f'<span style="color:{PALETTE["muted"]}">{html}</span>'


def _section(what: str) -> QLabel:
    arrow, words, color = SECTION[what]
    w = QLabel(
        f'<span style="color:{PALETTE[color]}; font-weight:700; letter-spacing:1px">'
        f"{arrow} {words}</span>"
    )
    w.setObjectName("boardSection")
    w.setTextFormat(Qt.TextFormat.RichText)
    w.setContentsMargins(28, 4, 0, 0)
    w.setAccessibleName(words.title())
    return w


def contracts_cfg(config: dict) -> dict:
    return config.setdefault("contracts", {})


class ContractBoard(PanelOverlay):
    changed = Signal()  # the player changed something

    MIN_W, MIN_H = 380, 200
    DEFAULT = QRect(80, 120, 480, 420)

    def __init__(
        self, service, store: ContractStore, game=None, parent=None, route_data=None
    ) -> None:
        super().__init__(service, "contracts", "Contract Board", parent)
        self.store = store
        self.game = game or (lambda: GameData.empty())  # called when a list is needed
        # Places and distances from UEX for the Plan view (route_data.RouteData).
        self.route_data = None
        self.set_route_data(route_data)
        # Where the player is, once the game reports it (telemetry). None: not known, so
        # the Plan view starts from the player's own Start From.
        self.here: str | None = None
        self.plan = None  # the last Plan shown
        self._capacity_timer = QTimer(self)
        self._capacity_timer.setSingleShot(True)
        self._capacity_timer.setInterval(700)
        self._capacity_timer.timeout.connect(self._capacity_settled)
        self.view = str(self.cfg.get("view") or "stop")
        self._moving: tuple[str, int] | None = None  # (place, start y) while dragging
        self.fresh: dict[str, float] = {}  # contract id -> until when it stands out
        self.setAccessibleName("Contract Board")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(GRIP, GRIP, GRIP, GRIP)
        lay.setSpacing(4)
        self.bar = QFrame()
        self.bar.setObjectName("noteBar")
        bl = QHBoxLayout(self.bar)
        bl.setContentsMargins(6, 2, 2, 2)
        bl.setSpacing(2)
        title = self.title = ShrinkTitle("Contract Board")
        title.setObjectName("noteTitle")
        title.setContentsMargins(0, 0, 8, 0)  # never right up against the tabs
        title.setCursor(Qt.CursorShape.SizeAllCursor)
        bl.addWidget(title, 1)
        self.views = QButtonGroup(self)
        self.view_buttons: dict[str, QPushButton] = {}
        for i, (key, text) in enumerate(VIEWS):
            b = QPushButton(text)
            b.setObjectName("segment")
            b.setProperty(
                "edge", "first" if i == 0 else "last" if i == len(VIEWS) - 1 else "middle"
            )
            b.setCheckable(True)
            b.setChecked(key == self.view)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            b.clicked.connect(lambda _=False, k=key: self.set_view(k))
            self.views.addButton(b)
            self.view_buttons[key] = b
            bl.addWidget(b)
        join_segments(self.views)
        bl.addSpacing(6)
        self.pin = QPushButton()
        self.pin.setObjectName("noteTool")
        self.pin.setFixedSize(28, 26)
        self.pin.setCheckable(True)
        self.pin.setChecked(self.pinned)
        self.pin.toggled.connect(self.set_pinned)
        bl.addWidget(self.pin)
        self._show_pin()
        bl.addWidget(self.opacity_button())
        close = QPushButton("✕")
        close.setObjectName("noteTool")
        close.setFixedSize(28, 26)
        close.setToolTip("Close (Esc)")
        close.setAccessibleName("Close the Contract Board")
        close.clicked.connect(self.stop_editing)
        bl.addWidget(close)
        lay.addWidget(self.bar)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("boardScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.viewport().setAutoFillBackground(False)
        lay.addWidget(self.scroll, 1)
        self.footer = QLabel()
        self.footer.setObjectName("muted")
        self.footer.setTextFormat(Qt.TextFormat.RichText)
        self.footer.setWordWrap(True)
        self.footer.linkActivated.connect(self._footer_link)
        lay.addWidget(self.footer)

        self.drag_by(self.bar, title)
        self._set_interactive(False)
        self.setGeometry(self.saved_geometry())
        self.refresh()

    # -- the panel's side --
    @property
    def cfg(self) -> dict:
        return contracts_cfg(self.service.config).setdefault("board", {})

    @property
    def status(self) -> str:
        """Hide All brings back a pinned board."""
        return "pinned" if self.pinned and not self.editing else "idle"

    @property
    def pinned(self) -> bool:
        return bool(contracts_cfg(self.service.config).get("pinned"))

    def set_pinned(self, on: bool) -> None:
        contracts_cfg(self.service.config)["pinned"] = bool(on)
        self._show_pin()
        self._save_config()
        if not self.editing and not self.arranging:
            self.show_when_closed()

    def _show_pin(self) -> None:
        from dudecmd.ui.overlays.note import show_pin_state

        on = self.pinned
        if self.pin.isChecked() != on:
            self.pin.blockSignals(True)
            self.pin.setChecked(on)
            self.pin.blockSignals(False)
        show_pin_state(self.pin, on, PALETTE["text"])
        tip = (
            "Pinned: stays on screen while you play"
            if on
            else "Not pinned: hides when you close it"
        )
        self.pin.setToolTip(tip)
        self.pin.setAccessibleName(tip)

    def show_when_closed(self) -> None:
        """Closed: on screen while pinned (click-through), hidden otherwise."""
        self._show_pin()
        if self.pinned and not self.suppressed:
            self.setGeometry(self.saved_geometry())
            self.show()
        else:
            self.hide()

    def show_pinned(self) -> None:
        """At start, and after Settings: a pinned board comes back on its own."""
        if not self.editing and not self.arranging:
            self.show_when_closed()

    def opened(self) -> None:
        self.refresh()
        self.view_buttons[self.view].setFocus()

    def closing(self) -> None:
        self._save()

    def geometry_kept(self) -> None:
        self._save_config()

    # -- contents --
    def set_view(self, view: str) -> None:
        self.view = view
        self.cfg["view"] = view
        self.view_buttons[view].setChecked(True)
        self._save_config()
        self.refresh()
        self._active()

    def refresh(self) -> None:
        body = QWidget()
        body.setObjectName("boardBody")
        v = QVBoxLayout(body)
        v.setContentsMargins(4, 4, 4, 4)
        v.setSpacing(8)
        contracts = self._contracts = self.store.board()
        if not contracts:
            v.addWidget(self._empty())
        elif self.view == "contract":
            for c in contracts:
                v.addWidget(self._contract_row(c))
        elif self.view == "cargo":
            for line in by_cargo(contracts):
                v.addWidget(self._cargo_row(line))
        elif self.view == "route":
            for route in by_route(contracts):
                v.addWidget(self._route_row(route))
        elif self.view == "plan":
            self._plan_view(v, contracts)
        else:
            self._stops = by_stop(contracts, self.store.stop_order)
            self._stop_rows = []
            for stop in self._stops:
                row = self._stop_row(stop)
                self._stop_rows.append((stop.place, row))
                v.addWidget(row)
        rest = others(contracts) if self.view != "contract" else []
        if rest:  # nothing to haul: no stops or routes, but they're held all the same
            v.addWidget(self._others(rest))
        v.addStretch(1)
        # The old contents may hold the box or button being clicked right now: delete
        # them once the click is over. setWidget alone deletes at once, inside the click,
        # and Qt crashes.
        old = self.scroll.takeWidget()
        self.scroll.setWidget(body)
        if old is not None:
            old.hide()
            old.deleteLater()
        self._footer(contracts)

    def _empty(self) -> QLabel:
        if not self.service.config.get("active_channel"):
            text = "Choose your game folder in Settings › General first."
        else:
            text = "No contracts yet. Accept one in game and it shows here."
        w = label(text, "muted", wrap=True)
        return w

    # -- a contract read from a mobiGlas page --
    def mark_read(self, contract_id: str) -> None:
        """Make it stand out for FRESH_S; the caller refreshes the board."""
        self.fresh[contract_id] = time.monotonic() + FRESH_S
        QTimer.singleShot(FRESH_S * 1000 + 100, self, self._fresh_over)

    def _fresh_over(self) -> None:
        now = time.monotonic()
        gone = [cid for cid, until in self.fresh.items() if until <= now]
        for cid in gone:
            del self.fresh[cid]
        if gone:
            self.refresh()

    def _reads(self) -> bool:
        on = getattr(self.service, "contract_reading_on", None)
        return bool(on and on())

    def _amt(self, leg) -> str:
        if leg is None:
            return ""
        cid = leg.id.rsplit(":", 1)[0]
        fresh = self.fresh.get(cid, 0) > time.monotonic()
        return _amount(leg, fresh=fresh, reads=self._reads())

    def _footer(self, contracts) -> None:
        hidden = [c for c in self.store.active.values() if c.hidden]
        parts = []
        if contracts:
            n = len(contracts)
            parts.append(
                f"{n} contract{'s' if n != 1 else ''} · "
                f'<a href="clear" style="color:{PALETTE["accent_light"]}">Clear&nbsp;Board</a>'
            )
        no_scu = any(lg.scu is None for c in contracts for lg in c.legs if not lg.done)
        tip = ""
        # Rows say "open in mobiGlas" when pages are read; the tip is for when they aren't.
        if no_scu and self.cfg.get("scu_tip", True) and not self._reads():
            tip = (
                "<br>Missing SCU? Track the contract in mobiGlas, and the game usually "
                f'logs it. <a href="tip" style="color:{PALETTE["accent_light"]}">Hide&nbsp;Tip</a>'
            )
        if hidden:
            parts.append(
                f'{len(hidden)} hidden · <a href="unhide" '
                f'style="color:{PALETTE["accent_light"]}">Show Them</a>'
            )
        self.footer.setText("  ·  ".join(parts) + tip)
        self.footer.setVisible(bool(parts or tip))

    # By Stop
    def _stop_row(self, stop) -> QWidget:
        row = QFrame()
        row.setObjectName("boardRow")
        v = QVBoxLayout(row)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        head = QHBoxLayout()
        grip = QPushButton("⠿")
        grip.setObjectName("noteTool")
        grip.setFixedSize(24, 24)
        grip.setToolTip("Drag to reorder, or click for a menu")
        grip.setAccessibleName(f"Move {stop.place or 'this stop'}")
        grip.setCursor(Qt.CursorShape.SizeVerCursor)
        grip.setProperty("place", stop.place)
        grip.installEventFilter(self)
        head.addWidget(grip)
        name = QLabel()
        name.setObjectName("boardPlace")
        name.setTextFormat(Qt.TextFormat.RichText)
        name.setText(f"<b>{escape(stop.place)}</b>" if stop.place else _muted("Place not logged"))
        head.addWidget(name, 1)
        v.addLayout(head)
        for what in ("pickup", "dropoff"):
            steps = [s for s in stop.steps if s.what == what]
            if not steps:
                continue
            v.addWidget(_section(what))
            for step in sorted(steps, key=lambda x: x.done):  # what's left first
                v.addLayout(self._step_line(step))
        return row

    def _step_line(self, step) -> QHBoxLayout:
        h = QHBoxLayout()
        h.setContentsMargins(28, 0, 0, 0)
        tick = QCheckBox()
        tick.setChecked(step.done)
        tick.setAccessibleName(f"{WHAT[step.what]} {step.cargo} done")
        tick.toggled.connect(lambda on, lid=step.leg_id: self.cross_off(lid, on))
        h.addWidget(tick)
        leg = self._leg(step.leg_id)
        text = self._amt(leg)
        other = ""
        if leg is not None:  # where it goes from here, or came from
            if step.what == "pickup" and leg.dropoff:
                other = f"to {leg.dropoff}"
            elif step.what == "dropoff" and leg.pickup:
                other = f"from {leg.pickup}"
        c = self.store.active.get(step.leg_id.rsplit(":", 1)[0])
        name = short_name(c, self._contracts) if c is not None else step.contract
        text += " " + _muted("· " + " · ".join(x for x in (other, name) if x))
        if step.done:
            text = f"<s>{text}</s>"
        line = QLabel(text)
        line.setTextFormat(Qt.TextFormat.RichText)
        line.setWordWrap(True)
        h.addWidget(line, 1)
        return h

    # Plan
    @property
    def route_cfg(self) -> dict:
        return contracts_cfg(self.service.config).setdefault("route", {})

    def set_here(self, place: str | None) -> None:
        """Where the player is, from the game (telemetry). The plan starts there, and
        Start From steps aside until it's None again."""
        if place == self.here:
            return
        self.here = place or None
        if self.view == "plan":
            self.refresh()

    def set_route_data(self, data) -> None:
        self.route_data = data
        if data is not None:
            data.ready.connect(self._route_ready)

    def _route_ready(self) -> None:
        if self.view == "plan":
            self.refresh()

    def make_plan(self, contracts=None):
        """The plan for what's on the board now, from the Plan view's choices."""
        from dudecmd.routes.plan import make_plan

        contracts = self.store.board() if contracts is None else contracts
        cfg = self.route_cfg
        data = self.route_data
        game = self.game()
        return make_plan(
            contracts,
            game=game,
            index=data.index if data is not None else None,
            net=data.net if data is not None else None,
            start=str(cfg.get("start") or ""),
            here=self.here,
            capacity=int(cfg.get("capacity") or 0) or None,
            drive=cfg.get("drive"),
            goal=str(cfg.get("goal") or "time"),
            pinned=pin_positions(contracts, self.store.stop_order, self.store.pinned),
        )

    def _plan_view(self, v: QVBoxLayout, contracts) -> None:
        from dudecmd.routes.plan import total_text

        if self.route_data is not None:
            places = sorted(
                {p for c in contracts for lg in c.legs for p in (lg.pickup, lg.dropoff) if p}
                | ({self.here or str(self.route_cfg.get("start") or "")} - {""})
            )
            self.route_data.want(places, self.game())
        plan = self.plan = self.make_plan(contracts)
        v.addWidget(self._plan_controls(contracts))
        if not plan.stops:
            v.addWidget(label("Nothing to plan yet: no drop-offs are logged.", "muted", wrap=True))
            return
        for text in plan.warnings:
            w = QLabel(f'<span style="color:{PALETTE["warning"]}">{escape(text)}</span>')
            w.setTextFormat(Qt.TextFormat.RichText)
            w.setWordWrap(True)
            v.addWidget(w)
        for i, stop in enumerate(plan.stops, 1):
            v.addWidget(self._plan_row(i, stop, plan))
        total = QLabel(
            f"<b>{escape(total_text(plan))}</b> "
            + _muted(f"· {plan.drive} drive" if plan.stops else "")
        )
        total.setObjectName("planTotal")
        total.setTextFormat(Qt.TextFormat.RichText)
        total.setWordWrap(True)
        v.addWidget(total)
        for note in [*plan.notes, self._uex_note()]:
            if note:
                v.addWidget(label(note, "muted", wrap=True))
        buttons = QHBoxLayout()
        use = QPushButton("Use This Order")
        use.setObjectName("primary")
        use.setToolTip("Put the board's stops in this order")
        mine = [
            s.place for s in by_stop(contracts, self.store.stop_order) if s.place and not s.done
        ]
        use.setEnabled(mine != plan.places or bool(self.store.pinned))
        use.clicked.connect(self.use_this_order)
        buttons.addWidget(use)
        if self.store.pinned:
            unpin = QPushButton("Unpin Moved Stops")
            unpin.setObjectName("rowLink")
            unpin.setToolTip("Let the plan order the stops you moved too")
            unpin.clicked.connect(self.unpin_stops)
            buttons.addWidget(unpin)
        buttons.addStretch(1)
        v.addLayout(buttons)

    def _uex_note(self) -> str:
        data = self.route_data
        if data is None:
            return ""
        if not data.on:
            return "Turn on UEX Lookup in Settings for real distances and times."
        if data.busy:
            return "Getting distances from UEX. The order may still change."
        if data.missing:
            return "UEX can't be reached right now, so some distances are guesses."
        return ""

    def _plan_controls(self, contracts) -> QWidget:
        box = QWidget()
        box.setObjectName("planControls")
        g = QGridLayout(box)
        g.setContentsMargins(0, 0, 0, 4)
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(6)
        cfg = self.route_cfg

        start = QComboBox()
        start.setObjectName("planStart")
        start.setEditable(True)
        start.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        start.setAccessibleName("Start from")
        start.lineEdit().setPlaceholderText("Anywhere: type a place…")
        names = self._start_places(contracts)
        start.addItem("Anywhere", "")
        for name in names:
            start.addItem(name, name)
        done = QCompleter(names, start)
        done.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        done.setFilterMode(Qt.MatchFlag.MatchContains)
        start.setCompleter(done)
        if self.here:
            start.setEditText(self.here)
            start.setEnabled(False)
            start.setToolTip("Where the game says you are")
        else:
            now = str(cfg.get("start") or "")
            i = start.findData(now)
            if i >= 0:
                start.setCurrentIndex(i)
            else:
                start.setEditText(now)
            start.setToolTip(
                "Where you set off from: a place, a planet, a moon, or a Lagrange point"
            )
        start.activated.connect(lambda _i, b=start: self.set_start(b.currentData() or ""))
        start.lineEdit().editingFinished.connect(lambda b=start: self._typed_start(b))
        g.addWidget(label("Start from", "muted"), 0, 0)
        g.addWidget(start, 0, 1)

        hold = QSpinBox()
        hold.setObjectName("planHold")
        hold.setRange(0, 100_000)
        hold.setSuffix(" SCU")
        hold.setSpecialValueText("Not set")
        hold.setValue(int(cfg.get("capacity") or 0))
        hold.setAccessibleName("Ship holds, in SCU")
        hold.setToolTip("Your ship's cargo space. The plan never carries more at once")
        hold.valueChanged.connect(self._capacity_typed)
        self._hold = hold
        g.addWidget(label("Ship holds", "muted"), 1, 0)
        g.addWidget(hold, 1, 1, Qt.AlignmentFlag.AlignLeft)

        from dudecmd.routes.travel import table

        t = table()
        drive = QComboBox()
        drive.setObjectName("planDrive")
        drive.setAccessibleName("Quantum drive")
        drive.setToolTip("Your quantum drive, for the travel times")
        for d in sorted(t.drives.values(), key=lambda d: (d.size, d.name)):
            drive.addItem(f"{d.name} (size {d.size})", d.name)
        drive.setCurrentIndex(max(0, drive.findData(t.drive(cfg.get("drive")).name)))
        drive.activated.connect(lambda _i, b=drive: self.set_route("drive", b.currentData()))
        g.addWidget(label("Drive", "muted"), 2, 0)
        g.addWidget(drive, 2, 1)

        goal = QComboBox()
        goal.setObjectName("planGoal")
        goal.setAccessibleName("Order by")
        for key, text in GOAL_NAMES:
            goal.addItem(text, key)
        goal.setCurrentIndex(max(0, goal.findData(str(cfg.get("goal") or "time"))))
        goal.activated.connect(lambda _i, b=goal: self.set_route("goal", b.currentData()))
        g.addWidget(label("Order by", "muted"), 3, 0)
        g.addWidget(goal, 3, 1)
        g.setColumnStretch(1, 1)
        for box_ in (start, drive, goal):  # narrow panels: the boxes shrink, never the view
            box_.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            box_.setMinimumContentsLength(8)
        return box

    def _start_places(self, contracts) -> list[str]:
        """The board's places first, then every place the game names on its own (not
        "the clinic inside..." and the like) and every planet, moon, and Lagrange point,
        so a run can start from "Crusader" as well as from Orison."""
        from dudecmd.routes.places import body_names, core

        board = sorted(
            {p for c in contracts for lg in c.legs for p in (lg.pickup, lg.dropoff) if p},
            key=str.casefold,
        )
        game = self.game()
        rest = sorted(
            (
                p
                for p in (game.places if game is not None else {})
                if core(p) == p.strip() and p[:1].isupper() and p not in board
            ),
            key=str.casefold,
        )
        data = self.route_data
        if data is not None and data.index is not None:
            rest = sorted(
                dict.fromkeys([*rest, *(b for b in body_names(data.index) if b not in board)]),
                key=str.casefold,
            )
        return board + rest

    def _typed_start(self, box: QComboBox) -> None:
        text = box.currentText().strip()
        if text == "Anywhere":
            text = ""
        if text != str(self.route_cfg.get("start") or ""):
            self.set_start(text)

    def set_start(self, place: str) -> None:
        self.set_route("start", place.strip())

    def set_route(self, key: str, value) -> None:
        if self.route_cfg.get(key) == value:
            return
        self.route_cfg[key] = value
        self._save_config()
        QTimer.singleShot(0, self, self._replan)  # not inside the box's own signal

    def _replan(self) -> None:
        if self.view == "plan":
            self.refresh()
        self._active()

    def _capacity_typed(self, _value: int) -> None:
        self._capacity_timer.start()  # plan once the number stops changing

    def _capacity_settled(self) -> None:
        hold = getattr(self, "_hold", None)
        try:
            value = hold.value() if hold is not None else 0
        except RuntimeError:  # rebuilt meanwhile
            return
        self.set_route("capacity", int(value))

    def _plan_row(self, number: int, stop, plan) -> QWidget:
        from dudecmd.routes.travel import short

        row = QFrame()
        row.setObjectName("boardRow")
        v = QVBoxLayout(row)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        head = QHBoxLayout()
        num = QLabel(f'<span style="color:{PALETTE["accent_light"]}"><b>{number}</b></span>')
        num.setTextFormat(Qt.TextFormat.RichText)
        num.setFixedWidth(24)
        num.setAlignment(Qt.AlignmentFlag.AlignCenter)
        head.addWidget(num)
        role = {"dropoff": " (drop off)", "pickup": " (pick up)"}.get(stop.role, "")
        text = f"<b>{escape(stop.place)}</b>" + (_muted(role) if role else "")
        if stop.pinned:
            text += " " + _muted("· pinned")
        name = QLabel(text)
        name.setObjectName("boardPlace")
        name.setTextFormat(Qt.TextFormat.RichText)
        name.setWordWrap(True)
        if stop.pinned:
            name.setToolTip("You moved this stop, so the plan keeps it here")
        head.addWidget(name, 1)
        facts = []
        if stop.hop is not None and not stop.hop.same_place:
            hop = short(stop.hop_s)
            facts.append(hop if stop.hop.known else f"~{hop}")
        if plan.capacity:
            over = stop.load > plan.capacity
            load = f"{stop.load} / {plan.capacity} SCU"
            facts.append(
                f'<span style="color:{PALETTE["warning"]}">{load}</span>' if over else load
            )
        elif stop.load > 0:
            facts.append(f"{stop.load} SCU aboard")
        if facts:
            info = QLabel(_muted_html(" · ".join(facts)))
            info.setTextFormat(Qt.TextFormat.RichText)
            if stop.hop is not None and not stop.hop.known:
                info.setToolTip("UEX has no distance for this hop yet, so the time is a guess")
            head.addWidget(info)
        v.addLayout(head)
        if stop.hop is not None and stop.hop.via:
            via = label("", "muted")
            via.setText(_muted("through " + " and ".join(stop.hop.via)))
            via.setTextFormat(Qt.TextFormat.RichText)
            via.setContentsMargins(28, 0, 0, 0)
            v.addWidget(via)
        for what, steps in (("dropoff", stop.drops), ("pickup", stop.picks)):
            if not steps:
                continue
            v.addWidget(_section(what))
            for s in steps:
                c = self.store.active.get(s.contract)
                title = c.title if c is not None else ""
                leg = self._leg(s.leg_id)
                unsure = [
                    f for f in ("cargo", "scu") if leg is not None and leg.sureness(f) != "sure"
                ]
                v.addLayout(
                    self._step_line(Step(what, s.cargo, s.scu, title, s.leg_id, False, unsure))
                )
        return row

    def use_this_order(self) -> None:
        """The plan becomes the board's stop order, and nothing stays pinned."""
        plan = self.plan or self.make_plan()
        self.store.stop_order = use_order(self.store.stop_order, plan.places)
        self.store.pinned = []
        self._save()
        self.refresh()
        self._active()

    def unpin_stops(self) -> None:
        self.store.pinned = []
        self._save()
        self.refresh()
        self._active()

    # Routes
    def _route_row(self, route) -> QWidget:
        row = QFrame()
        row.setObjectName("boardRow")
        v = QVBoxLayout(row)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        frm = escape(route.frm) if route.frm else _muted("Pickup not logged")
        to = escape(route.to) if route.to else _muted("Drop-off not logged")
        arrow = f'<span style="color:{PALETTE["accent_light"]}">  →  </span>'
        head = QLabel(f"<b>{frm}</b>{arrow}<b>{to}</b>")
        head.setObjectName("boardPlace")
        head.setTextFormat(Qt.TextFormat.RichText)
        head.setWordWrap(True)
        v.addWidget(head)
        for line in route.lines:
            h = QHBoxLayout()
            h.setContentsMargins(12, 0, 0, 0)
            tick = QCheckBox()
            tick.setChecked(line.done)
            tick.setAccessibleName(f"{line.cargo or 'Cargo'} done")
            tick.toggled.connect(lambda on, ids=tuple(line.leg_ids): self.cross_off_all(ids, on))
            h.addWidget(tick)
            one = self._leg(line.leg_ids[0]) if len(line.leg_ids) == 1 else None
            if one is not None:
                text = self._amt(one)
            else:
                scu = f"{line.scu} SCU " if line.scu is not None else ""
                cargo = escape(line.cargo) if line.cargo else ""
                gaps = [w for w, ok in (("cargo", cargo), ("SCU", scu)) if not ok]
                text = f"{scu}{cargo}".strip()
                if gaps:
                    text = (text + " · " if text else "") + _muted("Not logged: " + ", ".join(gaps))
            if line.contracts > 1:
                text += "  " + _muted(f"{line.contracts} contracts")
            w = QLabel(f"<s>{text}</s>" if line.done else text)
            w.setTextFormat(Qt.TextFormat.RichText)
            w.setWordWrap(True)
            h.addWidget(w, 1)
            v.addLayout(h)
        return row

    # Contracts with nothing to haul
    def _others(self, contracts) -> QWidget:
        box = QFrame()
        box.setObjectName("boardRow")
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 6, 0, 0)
        v.setSpacing(4)
        head = QLabel(
            f'<span style="color:{PALETTE["muted"]}; font-weight:700; letter-spacing:1px">'
            "OTHER CONTRACTS</span>"
        )
        head.setTextFormat(Qt.TextFormat.RichText)
        v.addWidget(head)
        for c in contracts:
            title = escape(c.title or "Contract")
            lines = "".join(f"<br>{_muted('• ' + o)}" for o in c.objectives[-4:])
            w = QLabel(f"<b>{title}</b>{lines}")
            w.setTextFormat(Qt.TextFormat.RichText)
            w.setWordWrap(True)
            w.setContentsMargins(12, 0, 0, 0)
            v.addWidget(w)
        return box

    # By Contract
    def _contract_row(self, c) -> QWidget:
        row = QFrame()
        row.setObjectName("boardRow")
        v = QVBoxLayout(row)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        head = QHBoxLayout()
        title = escape(c.title or "Contract")
        if c.shared:
            title += f"  {_muted('Shared')}"
        name = QLabel(f"<b>{title}</b>")
        name.setTextFormat(Qt.TextFormat.RichText)
        head.addWidget(name, 1)
        for text, fn in (("Hide", self.hide_contract), ("Remove", self.remove_contract)):
            b = QPushButton(text)
            b.setObjectName("boardAction")
            b.setAccessibleName(f"{text} {c.title}")
            b.clicked.connect(lambda _=False, cid=c.id, f=fn: f(cid))
            head.addWidget(b)
        v.addLayout(head)
        short = one_place(c)
        if short:
            v.addWidget(label(short, "muted"))
        for o in c.objectives[-4:] if not c.legs else []:
            v.addWidget(label("• " + o, "muted", wrap=True))
        for lg in sorted(c.legs, key=lambda lg: lg.order):
            h = QHBoxLayout()
            h.setContentsMargins(12, 0, 0, 0)
            tick = QCheckBox()
            tick.setChecked(lg.done)
            tick.setAccessibleName(f"{lg.cargo} done")
            tick.toggled.connect(lambda on, lid=lg.id: self.cross_off(lid, on))
            h.addWidget(tick)
            frm = _field(lg.pickup, lg.sureness("pickup")) + " → " if lg.pickup else ""
            to = _field(lg.dropoff, lg.sureness("dropoff"))
            text = f"{self._amt(lg)}  ·  {frm}{to}"
            line = QLabel(f"<s>{text}</s>" if lg.done else text)
            line.setTextFormat(Qt.TextFormat.RichText)
            line.setWordWrap(True)
            h.addWidget(line, 1)
            v.addLayout(h)
        return row

    # By Cargo
    def _cargo_row(self, line) -> QWidget:
        frm = escape(", ".join(line.froms)) + " → " if line.froms else ""
        to = escape(", ".join(line.tos)) if line.tos else _muted("Drop-off not logged")
        if not line.cargo:
            cargo = _muted("Cargo not logged")
        elif line.guess:
            cargo = _muted(f"~{line.cargo}")
        else:
            cargo = f"<b>{escape(line.cargo)}</b>"
        gap = "· open in mobiGlas for SCU" if self._reads() else "· SCU not logged"
        scu = f"{line.scu} SCU" if line.scu is not None else _muted(gap)
        now = time.monotonic()
        if any(self.fresh.get(i.rsplit(":", 1)[0], 0) > now for i in line.leg_ids):
            cargo = f'<span style="color:{PALETTE["success"]}"><b>{escape(line.cargo)}</b></span>'
            scu = f'<span style="color:{PALETTE["success"]}"><b>{scu}</b></span>'
            to += " " + _muted("· read from mobiGlas")
        w = QLabel(f"{cargo}  {scu}  ·  {frm}{to}")
        w.setTextFormat(Qt.TextFormat.RichText)
        w.setWordWrap(True)
        return w

    # -- changes the player makes --
    def _leg(self, leg_id: str):
        cid = leg_id.rsplit(":", 1)[0]
        c = self.store.active.get(cid)
        return next((lg for lg in c.legs if lg.id == leg_id), None) if c else None

    def cross_off(self, leg_id: str, done: bool) -> None:
        leg = self._leg(leg_id)
        if leg is None or leg.done == done:
            return
        leg.done = done
        self._save()
        self.refresh()
        self._active()

    def cross_off_all(self, leg_ids, done: bool) -> None:
        """A merged Routes line: every leg in it at once."""
        changed = False
        for lid in leg_ids:
            leg = self._leg(lid)
            if leg is not None and leg.done != done:
                leg.done = done
                changed = True
        if changed:
            self._save()
            self.refresh()
        self._active()

    def clear_board(self) -> None:
        from datetime import UTC, datetime

        self.store.clear("cleared", datetime.now(UTC).isoformat())
        self._save()
        self.refresh()
        self._active()

    def hide_contract(self, contract_id: str) -> None:
        c = self.store.active.get(contract_id)
        if c is not None:
            c.hidden = True
            self._save()
            self.refresh()

    def remove_contract(self, contract_id: str, ask: bool = True) -> bool:
        """Off the board for good. Asked inside the board, so the question can't hide
        behind it. True when it was removed now (without asking)."""
        c = self.store.active.get(contract_id)
        if c is None:
            return False

        def remove() -> None:
            self.store.remove(contract_id)
            self._save()
            self.refresh()

        if not ask:
            remove()
            return True
        self.ask(
            f"Remove {c.title or 'this contract'} from the board? It's still active in "
            "the game; this only takes it off the board.",
            "Remove",
            remove,
        )
        return False

    def _footer_link(self, link: str) -> None:
        if link == "clear":
            self.ask(
                "Clear every contract off the board? They stay in the game. The board fills "
                "again as you accept contracts.",
                "Clear Board",
                self.clear_board,
            )
        if link == "tip":
            self.cfg["scu_tip"] = False
            self._save_config()
            self.refresh()
        if link == "unhide":
            for c in self.store.active.values():
                c.hidden = False
            self._save()
            self.refresh()

    # -- reordering stops --
    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt override
        place = obj.property("place") if isinstance(obj, QPushButton) else None
        if place is None:
            return super().eventFilter(obj, event)
        t = event.type()
        if t == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self._moving = (place, QCursor.pos().y())
            return True
        if t == QEvent.Type.MouseMove and self._moving is not None:
            self._active()
            return True
        if t == QEvent.Type.MouseButtonRelease and self._moving is not None:
            place, y0 = self._moving
            self._moving = None
            if abs(QCursor.pos().y() - y0) < 6:
                self._stop_menu(obj, place)
            else:
                self.move_to(place, self._index_at(QCursor.pos().y()))
            return True
        return super().eventFilter(obj, event)

    def _index_at(self, global_y: int) -> int:
        for i, (_place, row) in enumerate(self._stop_rows):
            mid = row.mapToGlobal(row.rect().center()).y()
            if global_y < mid:
                return i
        return len(self._stop_rows)

    def _stop_menu(self, button, place: str) -> None:
        i = [p for p, _r in self._stop_rows].index(place)
        m = QMenu(self)
        m.addAction("Move to Top").triggered.connect(lambda: self.move_to(place, 0))
        up = m.addAction("Move Up")
        up.setEnabled(i > 0)
        up.triggered.connect(lambda: self.move_to(place, i - 1))
        down = m.addAction("Move Down")
        down.setEnabled(i < len(self._stop_rows) - 1)
        down.triggered.connect(lambda: self.move_to(place, i + 2))
        m.exec(button.mapToGlobal(button.rect().bottomLeft()))
        m.deleteLater()  # made on every open: don't keep them all
        self._active()

    def move_to(self, place: str, index: int) -> None:
        """Put a stop at `index` (counted before it's taken out, like a drop position)."""
        places = [p for p, _r in self._stop_rows]
        if place in places and places.index(place) < index:
            index -= 1
        self.store.stop_order = move_stop(self.store.stop_order, self._stops, place, index)
        if place not in self.store.pinned:  # the Plan view keeps it where it was put
            self.store.pinned.append(place)
        self._save()
        self.refresh()
        self._active()

    # -- saving --
    def _save(self) -> None:
        try:
            self.store.save()
        except OSError:
            pass  # the next change tries again
        self.changed.emit()

    def _save_config(self) -> None:
        from dudecmd.store.config import save_config

        try:
            save_config(self.service.config)
        except OSError:
            pass
