"""The banner after a game update that moved keybinds: one click puts the keys back in the
game and moves the commands over. What moved where is worked out in binds/moved.py."""

from __future__ import annotations

import html
import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
)

from dudecmd.binds import moved
from dudecmd.ui.widgets.common import run_in_thread

log = logging.getLogger(__name__)
SUMMARY = "Keybinds moved by a game update"


def _n(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def offer_text(fix: moved.Fix) -> str:
    n = len({*fix.moves.values(), *(f"{c.action_map}/{c.action}" for c in fix.changes)})
    return f"A game update moved {_n(n, 'keybind')} you use."


def done_text(fix: moved.Fix, waiting: bool) -> str:
    said = []
    if fix.commands:
        said.append(f"{_n(fix.commands, 'command')} moved.")
    if fix.changes:
        keys = _n(len(fix.changes), "key")
        said.append(f"{keys} added when Star Citizen closes." if waiting else f"{keys} added.")
    return " ".join(said)


def details_html(fix: moved.Fix) -> str:
    parts = []

    def section(title: str, rows: list[str]) -> None:
        if rows:
            parts.append(f"<p style='margin:12px 0 4px 0'><b>{title}</b></p>")
            parts.extend(f"<p style='margin:0 0 3px 0'>{r}</p>" for r in rows)

    def row(k: moved.Key, more: str = "") -> str:
        return f"{html.escape(k.label)}: {html.escape(k.keys)}{html.escape(more)}"

    section("Your keys, put back", [row(k) for k in fix.back])
    section("New keys, so your commands can run", [row(k) for k in fix.fresh])
    section(
        "Not put back, because the key is in use",
        [row(k, f" is now {k.note}") for k in fix.taken],
    )
    if fix.commands:
        section("Commands", [f"{_n(fix.commands, 'command')} moved to the new keybinds."])
    return "".join(parts)


class DetailsDialog(QDialog):
    def __init__(self, fix: moved.Fix, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Moved Keybinds")
        self.resize(520, 360)
        lay = QVBoxLayout(self)
        view = QTextBrowser()
        view.setHtml(details_html(fix))
        lay.addWidget(view, 1)
        box = QDialogButtonBox()
        fix_btn = box.addButton("Fix Them", QDialogButtonBox.ButtonRole.AcceptRole)
        fix_btn.setObjectName("primary")
        box.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)


class MovedBanner(QFrame):
    def __init__(self, window) -> None:
        super().__init__()
        self.window_ = window
        self.service = window.service
        self.fix: moved.Fix | None = None
        self._session = None
        self._later = False  # Not Now: quiet until the next start
        self._look = 0
        self.setObjectName("updateBanner")
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 6, 10, 6)
        h.setSpacing(8)
        self.text = QLabel()
        self.text.setObjectName("updateText")
        h.addWidget(self.text, 1)
        self.fix_btn = QPushButton("Fix Them")
        self.fix_btn.setObjectName("primary")
        self.details_btn = QPushButton("Details")
        self.later_btn = QPushButton("Not Now")
        for b, slot in (
            (self.details_btn, self._details),
            (self.fix_btn, self.apply),
            (self.later_btn, self._not_now),
        ):
            if b is not self.fix_btn:
                b.setObjectName("bannerButton")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, s=slot: s())
            h.addWidget(b)
        self.hide()
        self._set = self.service.commands
        self.service.change_hooks.append(self._commands_changed)

    def _commands_changed(self) -> None:
        if self.service.commands is not self._set:  # another command set was opened
            self._set = self.service.commands
            self.look()

    # -- looking --
    def look(self) -> None:
        """After an import, or when another command set opens. The slow part runs off the
        UI thread, and only when the quick check finds something."""
        from pathlib import Path

        from dudecmd.importer.channel import ACTIONMAPS_REL, take_before

        service = self.service
        channel = service.config.get("active_channel")
        ids = [a.id for a in service.index.actions]
        before = service.before_update()
        self._look += 1
        turn, commands, index = self._look, service.commands, service.index
        if self._later or not channel or not ids:
            self._show(None)
            return

        def work():
            from dudecmd.ui.suggest_dialog import session_for

            if not moved.worth_a_look(commands, ids, before, Path(channel) / ACTIONMAPS_REL):
                return None
            session = session_for(service)
            return (session, moved.find(session, ids, commands, before)) if session else None

        def done(found, err):
            if turn != self._look or index is not service.index:
                return  # a newer look is on its way
            if err is not None:
                log.warning("Couldn't check for moved keybinds: %s", err)
                return
            self._session, fix = found or (None, None)
            if fix is not None and not fix and not fix.taken:
                take_before(before)  # nothing left to fix from it
            self._show(fix)

        run_in_thread(work, done)

    def _show(self, fix: moved.Fix | None) -> None:
        self.fix = fix if fix else None
        if self.fix is None:
            self.hide()
            return
        self.text.setText(offer_text(self.fix))
        self.show()

    # -- buttons --
    def _not_now(self) -> None:
        self._later = True
        self.hide()

    def _details(self) -> None:
        if self.fix is not None and DetailsDialog(self.fix, self.window_).exec():
            self.apply()

    def apply(self) -> None:
        """Fix Them. The keys go first: if they can't be written, nothing else changes."""
        from dudecmd.binds.session import DIRECT
        from dudecmd.binds.writer import WriteError
        from dudecmd.importer.channel import put_before, take_before
        from dudecmd.store.config import save_config
        from dudecmd.ui.suggest_dialog import undo_for

        fix, session, service = self.fix, self._session, self.service
        if fix is None or session is None:
            return
        out = None
        if fix.changes:
            try:
                out = session.apply(fix.changes, DIRECT, SUMMARY)
            except (WriteError, OSError) as exc:
                self.window_.show_undoable(f"Couldn't put your keys back. {exc}")
                return
            save_config(service.config)  # the queue, and the layout from before
        before = service.before_update()
        kept = take_before(before)
        if fix.commands:
            moved.apply_commands(service.commands, fix.moves)
            service.commands_changed()
            self.window_.commands_tab.reload()
            self.window_.sequences_tab.reload()
        after = service.commands.to_json()
        self._show(None)
        undo_keys = undo_for(service, session, out, fix.changes) if out is not None else None

        def undo() -> str:
            said = undo_keys() if undo_keys is not None else ""
            if said.startswith("Couldn't"):
                return said
            if kept is not None:
                put_before(before, kept)
            if fix.commands and service.commands.to_json() == after:
                self.window_.history.undo()
            self.look()
            return "Put back as it was."

        waiting = out is not None and out.how == "queued"
        self.window_.show_undoable(done_text(fix, waiting), undo)
