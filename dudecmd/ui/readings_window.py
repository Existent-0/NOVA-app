"""Diagnostics › Game Link › Show All Readings: everything the game reports, live.

Its own window, so it can sit on another screen while you play. Nothing here is saved.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QTreeWidgetItem,
    QVBoxLayout,
)

from dudecmd.telemetry import client, situation
from dudecmd.telemetry.readings import DASH, readings
from dudecmd.ui.widgets import metrics
from dudecmd.ui.widgets.common import PALETTE, label
from dudecmd.ui.widgets.groups import COUNT_ROLE, GROUP_ROLE, GroupTree
from dudecmd.ui.widgets.rows import caps_header
from dudecmd.ui.widgets.settings_rows import Switch

REFRESH_MS = 250  # four times a second is plenty to read
KEY_ROLE = Qt.ItemDataRole.UserRole + 45  # past GROUP_ROLE and COUNT_ROLE
PRIVATE = "Show My Name and Balance"


class ReadingsWindow(QDialog):
    def __init__(self, service, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        self.setWindowTitle("All Readings")
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowSystemMenuHint
            | Qt.WindowType.WindowMinMaxButtonsHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        self.resize(620, 720)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 14)
        lay.setSpacing(10)
        lay.addWidget(label("All Readings", "title"))
        self.status = label("", "subtitle", wrap=True)
        lay.addWidget(self.status)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search readings, e.g. “pressure”")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        lay.addWidget(self.search)
        self.tree = GroupTree()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["Reading", "Now"])
        caps_header(self.tree)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        h = self.tree.header()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.tree, 1)
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.private = Switch(PRIVATE)
        self.private.toggled.connect(self.refresh)
        foot.addWidget(self.private)
        name = label(PRIVATE)
        name.setBuddy(self.private)
        foot.addWidget(name)
        foot.addStretch(1)
        lay.addLayout(foot)
        self.groups: dict[str, QTreeWidgetItem] = {}
        self.timer = QTimer(self)
        self.timer.setInterval(REFRESH_MS)
        self.timer.timeout.connect(self.refresh)
        self.refresh()
        fm = self.tree.fontMetrics()
        widest = max(
            fm.horizontalAdvance(g.child(i).text(0))
            for g in self.groups.values()
            for i in range(g.childCount())
        )
        self.tree.setColumnWidth(0, widest + 2 * metrics.PAD + 12)

    def showEvent(self, event) -> None:  # noqa: N802
        self.timer.start()
        self.refresh()
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        self.timer.stop()
        super().hideEvent(event)

    def refresh(self) -> None:
        link = self.service.game_link
        frame = situation.fresh(link)
        if link is None:
            text = "Off. Turn on Use Telemetry in Settings › General."
        elif frame is None and link.status == client.CONNECTED:
            text = "Star Citizen has stopped reporting."
        else:
            where = f"Star Citizen {link.channel_name}" if link.channel_name else ""
            text = client.status_text(link.status, where)
        if self.status.text() != text:
            self.status.setText(text)
        contract = link.contract if link is not None else None
        event = link.event_text() if link is not None and frame is not None else ""
        changed = False
        for group, rows in readings(frame, contract, event, self.private.isChecked()):
            top = self.groups.get(group)
            if top is None:
                top = QTreeWidgetItem([group])
                top.setData(0, GROUP_ROLE, group)
                top.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.tree.addTopLevelItem(top)
                top.setFirstColumnSpanned(True)
                top.setExpanded(True)
                self.groups[group] = top
            keys = [top.child(i).data(0, KEY_ROLE) for i in range(top.childCount())]
            if keys != [r.key for r in rows]:  # other weapons: another ship
                top.takeChildren()
                for r in rows:
                    it = QTreeWidgetItem([r.name, ""])
                    it.setData(0, KEY_ROLE, r.key)
                    if r.tip:
                        it.setToolTip(0, r.tip)
                        it.setToolTip(1, r.tip)
                    top.addChild(it)
                top.setData(0, COUNT_ROLE, len(rows))
                changed = True
            for i, r in enumerate(rows):
                it = top.child(i)
                if it.text(1) != r.value:
                    it.setText(1, r.value)
                    quiet = r.value == DASH
                    it.setForeground(1, QBrush(QColor(PALETTE["muted"])) if quiet else QBrush())
        if changed:
            self._filter()

    def _filter(self, _text: str = "") -> None:
        words = self.search.text().lower().split()
        for name, top in self.groups.items():
            shown = 0
            for i in range(top.childCount()):
                it = top.child(i)
                hay = f"{name} {it.text(0)}".lower()
                hit = all(w in hay for w in words)
                it.setHidden(not hit)
                shown += hit
            top.setHidden(not shown)
            top.setData(0, COUNT_ROLE, shown)
            if words:
                top.setExpanded(True)
