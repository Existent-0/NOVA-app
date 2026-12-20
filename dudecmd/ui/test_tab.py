"""Diagnostics page: speak and see exactly what happened and how long each part took.

Every attempt shows the transcript, the match and how close it was, the runner-up, and a timeline
from releasing push-to-talk to each key event, so phrases and settings can be dialed in.
Test mode runs the full pipeline with real timing but sends nothing to the game.
"""

from __future__ import annotations

import statistics

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from dudecmd.pipeline import EXECUTE, LogEntry
from dudecmd.service import VoiceService
from dudecmd.store.config import TALK_MODES, talk_mode, talk_triggers
from dudecmd.triggers.joystick import trigger_label
from dudecmd.ui.widgets import metrics
from dudecmd.ui.widgets.common import PALETTE, LevelMeter, label
from dudecmd.ui.widgets.rows import TableRow, caps_header, set_icon

COLUMN_SAMPLES = {"Time": "00:00:00", "Match %": "100%", "First Key": "1000 ms"}
COLUMNS = ["Time", "Heard", "Matched", "Match %", "Understood In", "First Key", "Result"]
MATCH_TIP = (
    "How closely the words that were heard match your nearest saved phrase, from 0% to "
    "100%.\n100% means the exact words. A command only runs when the match reaches your "
    "sensitivity\n(Strict 90%, Normal 85%, Loose 78%, and Open Mic always 90%) and is "
    "clearly ahead of the next-closest command."
)
COLUMN_TIPS = {
    "Time": "When you let go of push-to-talk.",
    "Heard": "The words the speech model heard.",
    "Matched": "The command those words matched, or the closest one if nothing ran.",
    "Match %": MATCH_TIP,
    "Understood In": "How long it took, after you let go, to turn your speech into words "
    "and pick a command.",
    "First Key": "How long it took, after you let go, for the first key press to reach "
    "the game.\nThis is the delay you actually feel.",
    "Result": "What happened in the end: the command ran, wasn't understood, or had no keybind.",
}
STATS = (
    ("attempts", "Attempts", "Commands you've spoken since opening NOVA."),
    (
        "rate",
        "Recognized",
        "How often your speech matched a command, whether or not the game then responded.",
    ),
    (
        "median",
        "Typical Delay",
        "The usual time from letting go of push-to-talk to the first key press.",
    ),
    ("p90", "Slow End", "Nine out of ten commands reached the game at least this fast."),
    ("max", "Slowest", "The longest any command took to reach the game."),
)


def fmt_ms(v: float | None) -> str:
    return "–" if v is None else f"{v:.0f} ms"


def timeline(e: LogEntry) -> list[tuple[str, str]]:
    """(time, what) rows for the details panel."""
    rows = [("0 ms", "Push-to-talk released")]
    if e.recognized_ms is not None:
        detail = []
        if e.decode_ms is not None:
            detail.append(f"speech model {e.decode_ms:.0f} ms")
        if e.clip_s is not None:
            detail.append(f"clip {e.clip_s:.1f} s")
        rows.append((fmt_ms(e.recognized_ms), f"Heard “{e.transcript}” ({', '.join(detail)})"))
        verdict = (
            f"Matched {e.command} ({e.score:.0f}% match)"
            if e.kind == EXECUTE
            else f"Closest: {e.command} ({e.score:.0f}% match)"
        )
        rows.append((fmt_ms(e.recognized_ms), verdict))
    for t, what in e.trace:
        rows.append((f"{t:.0f} ms", what + ("  (not sent to the game)" if e.dry else "")))
    rows.append(("", e.outcome))
    if e.runner_up and e.runner_up != "-":
        rows.append(("", f"Runner-up: {e.runner_up}"))
    return rows


class EmptyTable(QTableWidget):
    """A table that shows a short muted hint while it has no rows."""

    def __init__(self, rows: int, cols: int, empty_text: str) -> None:
        super().__init__(rows, cols)
        self.empty_text = empty_text
        self.setShowGrid(False)  # rows only, like every other list in the app
        self.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().paintEvent(event)
        if self.rowCount() == 0 and self.empty_text:
            p = QPainter(self.viewport())
            p.setPen(QColor(PALETTE["muted"]))
            p.drawText(
                self.viewport().rect().adjusted(24, 0, -24, 0),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                self.empty_text,
            )
            p.end()


class Stat(QFrame):
    """One number in the strip at the top: the value big, its name small under it, and
    what it means on hover. A line on its left keeps the numbers apart."""

    def __init__(self, title: str, caption: str = "") -> None:
        super().__init__()
        self.setObjectName("stat")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 0, 18, 0)
        lay.setSpacing(4)
        self.value = label("–", "statValue")
        self.name = label(title, "statName")
        lay.addStretch(1)
        lay.addWidget(self.value)
        lay.addWidget(self.name)
        lay.addStretch(1)
        if caption:
            self.setToolTip(f"{title}: {caption}")

    def set(self, text: str, color: str | None = None) -> None:
        if self.value.text() != text:
            self.value.setText(text)
        sheet = f"color: {color};" if color else ""
        if self.value.styleSheet() != sheet:  # restyling re-polishes the label
            self.value.setStyleSheet(sheet)


class CoachPanel(QFrame):
    """Tips from the attempts so far, each with a one-click fix where there is one."""

    fix = Signal(tuple)
    dismiss = Signal(str, bool)  # tip key, forever
    restore = Signal()  # bring back the tips dismissed for good

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("coachPanel")
        self.setMinimumWidth(260)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(metrics.PAD, metrics.PAD, 6, metrics.PAD)
        outer.setSpacing(10)
        # Tips scroll rather than squeeze when there are several.
        scroll = QScrollArea()
        scroll.setObjectName("coachScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("coachInner")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 10, 0)
        lay.setSpacing(10)
        self.intro = label("", "muted", wrap=True)
        lay.addWidget(self.intro)
        self.box = QVBoxLayout()
        self.box.setSpacing(14)
        lay.addLayout(self.box)
        lay.addStretch(1)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)
        self.restore_btn = QPushButton("")
        self.restore_btn.setObjectName("link")
        self.restore_btn.setToolTip("Show the tips you chose not to see again")
        self.restore_btn.clicked.connect(self.restore)
        self.restore_btn.hide()
        outer.addWidget(self.restore_btn, 0, Qt.AlignmentFlag.AlignLeft)

    def show_tips(self, tips: list, have_attempts: bool, hidden: int = 0) -> None:
        while self.box.count():
            item = self.box.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        if not have_attempts:
            self.intro.setText(
                "Say a few commands. When one keeps missing, or two sound alike, the coach "
                "suggests a fix here."
            )
        elif not tips:
            self.intro.setText("Everything sounds good so far, and there's nothing to fix.")
        else:
            self.intro.setText("")
        self.intro.setVisible(bool(self.intro.text()))
        self.restore_btn.setText(
            f"Show {hidden} Hidden Tip{'s' if hidden != 1 else ''}" if hidden else ""
        )
        self.restore_btn.setVisible(bool(hidden))
        for tip in tips:
            w = QFrame()
            w.setObjectName("tip")
            v = QVBoxLayout(w)
            v.setContentsMargins(12, 10, 12, 10)
            v.setSpacing(8)
            text = label(tip.text, wrap=True)
            # Wrap to the panel's width instead of pushing it wider.
            text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            head = QHBoxLayout()
            head.setSpacing(8)
            head.addWidget(text, 1)
            if tip.key:
                head.addWidget(self._close_button(tip.key), 0, Qt.AlignmentFlag.AlignTop)
            v.addLayout(head)
            if tip.fix:
                # The tip already says which phrase and command: keep the button short.
                short = "Add as a Phrase" if tip.fix[0] == "add_phrase" else tip.fix_label
                b = QPushButton(short)
                b.setToolTip(tip.fix_label)
                b.clicked.connect(lambda _=False, f=tip.fix: self.fix.emit(f))
                v.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
            self.box.addWidget(w)

    def _close_button(self, key: str) -> QPushButton:
        """The × in a tip's corner hides it for good, in one click. "Show Hidden Tips" at
        the bottom brings them back."""
        b = QPushButton("✕")
        b.setObjectName("tipClose")
        b.setFixedSize(24, 24)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip("Hide this tip")
        b.setAccessibleName("Hide this tip")
        b.clicked.connect(lambda _=False, k=key: self.dismiss.emit(k, True))
        return b


class TestTab(QWidget):
    phrases_changed = Signal()  # the coach added a phrase
    test_mode_changed = Signal(bool)  # True: keys aren't sent to the game

    def __init__(self, service: VoiceService, bridge, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        self.entries: list[LogEntry] = []
        self.dismissed_now: set[str] = set()  # coach tips hidden until the next start
        self.stick_tips: list = []  # the stick Setup Check, refreshed when the page shows
        self.stick_hub = None  # tests give a fake; None: the app's shared SDL thread
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        from dudecmd.ui.widgets.chrome import PaneHead
        from dudecmd.ui.widgets.dock import DockSplitter, LineSplitter, SideDock
        from dudecmd.ui.widgets.settings_rows import Switch

        main = QWidget()
        ml = QVBoxLayout(main)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(0)

        # The strip: talk, the microphone, and the numbers so far.
        strip = QFrame()
        strip.setObjectName("paneBar")
        sl = QHBoxLayout(strip)
        sl.setContentsMargins(metrics.PAD, 14, metrics.PAD, 14)
        sl.setSpacing(metrics.PAD)
        self.talk = QPushButton("Hold to Talk")
        self.talk.setObjectName("talk")
        set_icon(self.talk, "mic")
        self.talk.setToolTip("Works just like your push-to-talk key.")
        self.talk.pressed.connect(self._talk_down)
        self.talk.released.connect(self._talk_up)
        self.talk.setFixedHeight(36)
        self.talk.setMinimumWidth(
            self.talk.fontMetrics().horizontalAdvance("Listening…") + 64
        )  # as wide while held as before, so nothing moves
        sl.addWidget(self.talk, 0, Qt.AlignmentFlag.AlignVCenter)
        meter_box = QVBoxLayout()
        meter_box.setSpacing(6)
        self.meter = LevelMeter(lambda: self.service.mic.buffer.level if self.service.mic else 0)
        self.meter.setFixedHeight(8)
        self.meter.setToolTip("Microphone level")
        meter_box.addStretch(1)
        meter_box.addWidget(self.meter)
        self.mic_name = label("", "statName")
        meter_box.addWidget(self.mic_name)
        self.open_mic = label("", wrap=True)
        self.open_mic.setVisible(False)
        meter_box.addWidget(self.open_mic)
        meter_box.addStretch(1)
        mic = QWidget()
        mic.setLayout(meter_box)
        mic.setMaximumWidth(300)
        mic.setMinimumWidth(140)
        sl.addWidget(mic, 1)
        sl.addStretch(0)
        self.stat: dict[str, Stat] = {}
        stats = QHBoxLayout()
        stats.setSpacing(0)
        for key, title, caption in STATS:
            self.stat[key] = Stat(title, caption)
            stats.addWidget(self.stat[key])
        self.s_attempts, self.s_rate = self.stat["attempts"], self.stat["rate"]
        self.s_median, self.s_p90, self.s_max = (
            self.stat["median"],
            self.stat["p90"],
            self.stat["max"],
        )
        sl.addLayout(stats)
        ml.addWidget(strip)

        # Test Mode and Clear Results, over the attempts they apply to.
        head = PaneHead()
        self.test_mode = Switch("Test Mode")
        self.test_mode.setToolTip(
            "Everything runs with real timing, but no keys reach the game. Turn it off to "
            "try your commands in Star Citizen."
        )
        self.test_mode.toggled.connect(self._mode)
        self.test_mode.toggled.connect(self.test_mode_changed)
        head.add(self.test_mode)
        name = label("Test Mode", "dockTitle")
        name.setBuddy(self.test_mode)
        head.add(name)
        head.add(label("Don't send commands to the game", "muted"))
        head.stretch()
        clear = QPushButton("Clear Results")
        clear.clicked.connect(self.clear)
        clear.setMinimumHeight(metrics.CTL)
        head.add(clear)
        ml.addWidget(head)
        # How to use the page, until there's something to look at.
        self.hint = label("", "muted", wrap=True)
        self.hint.setContentsMargins(metrics.PAD, 10, metrics.PAD, 10)
        ml.addWidget(self.hint)

        split = LineSplitter(Qt.Orientation.Vertical)
        self.table = EmptyTable(
            0, len(COLUMNS), "Say a command and each attempt will show up here."
        )
        self.table.setProperty("flat", True)
        row_h = max(metrics.ROW, self.table.fontMetrics().height() + 10)
        self.table.verticalHeader().setDefaultSectionSize(row_h)
        self.table.verticalHeader().setMinimumSectionSize(row_h)
        self.table.setItemDelegate(TableRow(self.table))
        self.table.setItemDelegateForColumn(0, TableRow(self.table, edge=True))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        caps_header(self.table)
        for i, name in enumerate(COLUMNS):
            self.table.horizontalHeaderItem(i).setToolTip(COLUMN_TIPS[name])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)  # drag to resize
        h.setStretchLastSection(True)
        self._fit_columns()
        self.table.itemSelectionChanged.connect(self._details)
        split.addWidget(self.table)

        self.detail = EmptyTable(0, 2, "Pick an attempt above to see its timeline.")
        self.detail.setProperty("flat", True)
        row_h = max(metrics.ROW, self.detail.fontMetrics().height() + 10)
        self.detail.verticalHeader().setDefaultSectionSize(row_h)
        self.detail.verticalHeader().setMinimumSectionSize(row_h)
        self.detail.setItemDelegate(TableRow(self.detail))
        self.detail.setItemDelegateForColumn(0, TableRow(self.detail, edge=True))
        self.detail.setHorizontalHeaderLabels(["When", "What Happened"])
        caps_header(self.detail)
        self.detail.verticalHeader().setVisible(False)
        self.detail.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.detail.setColumnWidth(0, self.detail.fontMetrics().horizontalAdvance("10,000 ms") + 40)
        self.detail.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        split.addWidget(self.detail)
        split.setSizes([360, 200])
        ml.addWidget(split, 1)

        body = DockSplitter()
        from dudecmd.ui.game_link_panel import GameLinkPanel

        self.game_link = GameLinkPanel(service)
        self.game_link_dock = SideDock(self.game_link, "Game Link", "left")
        body.add_dock(self.game_link_dock, 300)
        body.addWidget(main)
        self.coach = CoachPanel()
        self.coach.fix.connect(self._apply_fix)
        self.coach.dismiss.connect(self._dismiss)
        self.coach.restore.connect(self._restore_tips)
        ui = service.config["ui"]
        self.coach_dock = SideDock(self.coach, "Phrase Coach", "right")
        self.coach_dock.toggled.connect(lambda on: ui.__setitem__("coach_hidden", not on))
        body.add_dock(self.coach_dock, 340)
        main_at = body.indexOf(main)
        for i in range(body.count()):
            body.setStretchFactor(i, 1 if i == main_at else 0)
        if ui.get("coach_hidden"):
            self.coach_dock.set_shown(False)
        body.setSizes([300, 900, 340])
        outer.addWidget(body, 1)

        bridge.entry.connect(self.add)
        self.refresh_hint()
        self._stats()
        self._coach()

    def refresh_hint(self) -> None:
        p = self.service.config["push_to_talk"]
        kind = talk_mode(self.service.config)
        mode = "" if kind == "ptt" else TALK_MODES[kind]
        keys = ", ".join(trigger_label(t) for t in talk_triggers(self.service.config))
        which = "override key" if mode == "Voice Activated" else "push-to-talk key"
        text = (
            f"Hold your {which} ({keys}) or the button above and say a command. "
            if keys
            else "Hold the button above and say a command. "
        )
        text += (
            "Each attempt shows what was heard, which command it matched, and how long every "
            "step took."
        )
        if mode:
            text += f" {mode} is on, so the commands it runs are listed here" + (
                ", along with anything it heard but didn't run."
                if p.get("open_mic_history")
                else ". Nothing else it hears is shown or kept."
            )
        self.hint.setText(text)
        mic = self.service.mic.opened_name if self.service.mic else "No microphone open"
        self.mic_name.setText(mic)

    def _mode(self, on: bool) -> None:
        if self.service.pipeline is not None:
            self.service.pipeline.dry_run = on

    def _talk_down(self) -> None:
        if self.service.pipeline is None:
            self.hint.setText("The speech model is still loading…")
            return
        self.talk.setText("Listening…")
        self.service._ptt_down()

    def _talk_up(self) -> None:
        self.talk.setText("Hold to Talk")
        if self.service.pipeline is not None:
            self.service._ptt_up()

    def _show_hint(self) -> None:
        self.hint.setVisible(not self.entries)

    def clear(self) -> None:
        self.entries.clear()
        self._show_hint()
        self.table.setRowCount(0)
        self.detail.setRowCount(0)
        self._stats()
        self._coach()

    def show_open_mic(self) -> None:
        status = self.service.open_mic_status()
        self.open_mic.setVisible(status is not None)
        if status is None:
            return
        listening = status.startswith("Listening")
        color = PALETTE["success"] if listening else PALETTE["warning"]
        self.open_mic.setText(f"<span style='color:{color}'>Open Mic: {status}</span>")

    def add(self, e: LogEntry) -> None:
        self.entries.append(e)
        self._show_hint()
        self.table.insertRow(0)
        color = (
            PALETTE["success"]
            if e.ok
            else (PALETTE["warning"] if e.kind != EXECUTE else PALETTE["error"])
        )
        cells = [
            e.time,
            e.transcript or "(nothing)",
            e.command,
            f"{e.score:.0f}%",
            fmt_ms(e.recognized_ms),
            fmt_ms(e.latency_ms),
            e.outcome,
        ]
        for i, text in enumerate(cells):
            it = QTableWidgetItem(text)
            if i == 6:
                it.setForeground(QBrush(QColor(color)))
            it.setToolTip(text)
            self.table.setItem(0, i, it)
        self.table.selectRow(0)
        self._stats()
        self._coach()

    def _stats(self) -> None:
        n = len(self.entries)
        ok = [e for e in self.entries if e.ok]
        lat = sorted(e.latency_ms for e in ok if e.latency_ms is not None)
        self.s_attempts.set(str(n))
        if n:
            # Recognition only: did the words match a command? A match that couldn't run
            # (no keybind, game not in front) still counts as recognized.
            heard = sum(1 for e in self.entries if e.accepted or e.ok)
            rate = 100 * heard / n
            color = (
                PALETTE["success"]
                if rate >= 80
                else (PALETTE["warning"] if rate >= 50 else PALETTE["error"])
            )
            self.s_rate.set(f"{rate:.0f}%", color)
        else:
            self.s_rate.set("–")
        if lat:
            med = statistics.median(lat)
            p90 = lat[min(len(lat) - 1, int(round(0.9 * (len(lat) - 1))))]
            self.s_median.set(fmt_ms(med), self._lat_color(med))
            self.s_p90.set(fmt_ms(p90), self._lat_color(p90))
            self.s_max.set(fmt_ms(lat[-1]), self._lat_color(lat[-1]))
        else:
            for s in (self.s_median, self.s_p90, self.s_max):
                s.set("–")

    # -- phrase coach --
    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        from PySide6.QtCore import QTimer

        QTimer.singleShot(0, self.check_sticks)

    def check_sticks(self) -> None:
        """The stick Setup Check (B11): only reads, and says nothing without sticks."""
        from pathlib import Path

        from dudecmd import system
        from dudecmd.binds import stick_check as SC
        from dudecmd.binds.devices import game_sticks, sdl_ids
        from dudecmd.importer.channel import ACTIONMAPS_REL
        from dudecmd.matching.coach import Tip

        channel = self.service.config.get("active_channel")
        game = game_sticks(Path(channel) / ACTIONMAPS_REL) if channel else []
        hub = self.stick_hub
        if hub is None:
            from dudecmd.triggers.joystick import JoystickHub

            hub = JoystickHub.shared()
            hub.ensure_started()
        seen = [SC.SeenStick(g, n, a) for g, _o, n, a in hub.table.with_axes(pads=False)]
        if not game and not seen:
            found = []
        else:
            found = SC.check(game, seen, system.gremlin_running())
        if (
            not found
            and system.IS_WINDOWS
            and seen
            and not any(SC.is_vjoy(s.name, sdl_ids(s.guid)) for s in seen)
        ):  # B8: sticks, and no Gremlin setup yet
            found = [SC.Finding("sticks:doubling", SC.DOUBLING_TIP)]
        tips = [Tip(f.text, ("stick_guide", "", ""), "Show Me How", key=f.key) for f in found]
        if tips != self.stick_tips:
            self.stick_tips = tips
            self._coach()

    def _coach(self) -> None:
        from dudecmd.matching.coach import coach

        cs = self.service.commands
        forever = self.service.config["ui"].get("coach_dismissed", [])
        gone = self.dismissed_now | set(forever)
        sticks = [t for t in self.stick_tips if t.key not in gone]
        tips = sticks + coach(
            self.entries,
            cs.all_phrases(),
            self.service.target_label,
            tuple(self.service.config["recognition"]["fillers"]),
            dismissed=self.dismissed_now | set(forever),
            light=self.service.config["recognition"].get("tier") == "light",
        )
        self.coach.show_tips(tips, bool(self.entries), len(forever))

    def _dismiss(self, key: str, forever: bool) -> None:
        if forever:
            keep = self.service.config["ui"].setdefault("coach_dismissed", [])
            if key not in keep:
                keep.append(key)
        else:
            self.dismissed_now.add(key)
        self._coach()

    def _restore_tips(self) -> None:
        self.service.config["ui"]["coach_dismissed"] = []
        self._coach()

    def _fit_columns(self) -> None:
        """Never narrower than the heading or a typical value, whatever the text size."""
        from PySide6.QtGui import QFont, QFontMetrics

        bold = QFont(self.table.horizontalHeader().font())
        bold.setBold(True)
        head, cell = QFontMetrics(bold), self.table.fontMetrics()
        for i, w in enumerate((76, 190, 190, 72, 110, 84)):
            sample = COLUMN_SAMPLES.get(COLUMNS[i], "")
            title = COLUMNS[i].upper()  # headings are shown in capitals
            need = max(head.horizontalAdvance(title) + 12, cell.horizontalAdvance(sample)) + 28
            self.table.setColumnWidth(i, max(w, need))

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if hasattr(self, "table") and event.type() in (
            QEvent.Type.FontChange,
            QEvent.Type.StyleChange,
        ):
            self._fit_columns()

    def _apply_fix(self, fix: tuple) -> None:
        kind, cid, phrase = fix
        if kind == "stick_guide":
            from dudecmd.ui.stick_guide import show_stick_guide

            done = show_stick_guide(self, service=self.service)
            self.check_sticks()
            win = self.window()
            if done and hasattr(win, "keybind_builder"):  # finished: on to binding
                win.keybind_builder()
            return
        if kind != "add_phrase":
            return
        cs = self.service.commands
        target = cs.get(cid) or cs.sequence(cid)
        if target is None or phrase in target.phrases:
            return
        target.phrases.append(phrase)
        self.service.commands_changed()
        self.phrases_changed.emit()
        self._coach()

    @staticmethod
    def _lat_color(ms: float) -> str:
        return (
            PALETTE["success"]
            if ms <= 600
            else (PALETTE["warning"] if ms <= 900 else PALETTE["error"])
        )

    def _details(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        e = self.entries[len(self.entries) - 1 - rows[0].row()]
        tl = timeline(e)
        self.detail.setRowCount(len(tl))
        for i, (t, what) in enumerate(tl):
            self.detail.setItem(i, 0, QTableWidgetItem(t))
            self.detail.setItem(i, 1, QTableWidgetItem(what))
