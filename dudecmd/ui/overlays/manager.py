"""One registry for every overlay (spec 3.5, O1), and what works on all of them at once:
Hide All (O4), Arrange All with snapping (O2), and screens that come and go (O6).

Each overlay stays its own window. The manager only knows about them: their names, whether
they take clicks, and where they sit. Nothing here runs at rest; it acts on a hotkey, a
phrase, a button, or a screen change.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QObject, QRect, QTimer, Signal
from PySide6.QtGui import QGuiApplication

GAME_CHECK_MS = 500  # how often to look whether Star Citizen is in front
SNAP = 8  # px: edges this close to another edge, or a screen's, line up with it


@dataclass
class Entry:
    window: object  # an Overlay (or anything with the same few methods)
    name: str  # what the player calls it: "Command Overlay", "Mining Signatures"
    interactive: bool = False  # takes clicks when Overlay Focus is on (notes, the board)
    arranged: bool = True  # has its own box in Arrange All and in layouts


class OverlayManager(QObject):
    hidden_changed = Signal(bool)
    arranged = Signal()  # Arrange All ended and every position was saved

    def __init__(self, service, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        self.entries: list[Entry] = []
        self.hidden = False
        self._were_showing: list[object] = []
        self.arranging_all = False
        self._arranging: list = []  # the overlays being arranged: every one, or a few
        self.bar = None
        self.away = False  # Star Citizen isn't in front: pinned overlays are put away
        self._game = QTimer(self)
        self._game.setInterval(GAME_CHECK_MS)
        self._game.timeout.connect(self._check_game)
        app = QGuiApplication.instance()
        if app is not None:
            app.screenRemoved.connect(lambda _s: self.refit())
            app.screenAdded.connect(lambda _s: self.refit())
            app.primaryScreenChanged.connect(lambda _s: self.refit())

    # -- O1: the registry --
    def register(
        self, window, name: str, *, interactive: bool = False, arranged: bool = True
    ) -> None:
        """arranged=False: part of another overlay (UEX Lookup's small size), so it has
        no box of its own in Arrange All or a layout. Hide All still hides it."""
        self.entries.append(Entry(window, name, interactive, arranged))
        window.manager = self
        window.overlay_name = name
        self._sync_ids()

    def unregister(self, window) -> None:
        self.entries = [e for e in self.entries if e.window is not window]
        self._sync_ids()

    def windows(self) -> list:
        return [e.window for e in self.entries]

    def interactive(self) -> list:
        return [e.window for e in self.entries if e.interactive]

    def arrangeable(self) -> list:
        return [e.window for e in self.entries if e.arranged]

    def _riders(self) -> list:
        return [e.window for e in self.entries if not e.arranged]

    def name_of(self, window) -> str:
        return next((e.name for e in self.entries if e.window is window), "")

    def _sync_ids(self) -> None:
        """The screen reader paints over every overlay, so it never reads its own results
        back. A new overlay is covered as soon as it's registered."""
        self.service.overlay_windows = tuple(int(w.winId()) for w in self.windows())

    # -- pinned overlays show over the game only --
    def watch_game(self, on: bool = True) -> None:
        """Pinned overlays (notes, the Contract Board, UEX Lookup's pin) stay on screen
        only while Star Citizen is in front: alt-tab away and they go, come back and
        they're there again. Opening or arranging an overlay counts as in the game."""
        if on:
            self._game.start()
            self._check_game()
        else:
            self._game.stop()
            self._set_away(False)

    def _pinnable(self) -> list:
        return [w for w in self.windows() if hasattr(w, "show_pinned")]

    def _check_game(self) -> None:
        from dudecmd import system

        try:
            front = system.game_focused()
        except Exception:  # can't tell: keep them up
            front = None
        here = front is not False or self.arranging_all or self.anything_editing()
        self._set_away(not here)

    def _set_away(self, away: bool) -> None:
        changed = away != self.away
        self.away = away
        for w in self._pinnable():
            if getattr(w, "editing", False) or getattr(w, "arranging", False):
                continue
            if away:
                if not w.suppressed or w.isVisible():  # one closed while away goes too
                    w.suppressed = True
                    w.hide()
            elif changed:
                w.suppressed = self.hidden
                if not self.hidden:
                    w.show_pinned()

    # -- O4: Hide All --
    def set_hidden(self, on: bool) -> None:
        if on == self.hidden:
            return
        self.hidden = on
        if on:
            self._were_showing = [w for w in self.windows() if w.isVisible()]
            for w in self.windows():
                w.suppressed = True
                if not w.arranging:
                    w.hide()
        else:
            for w in self.windows():
                w.suppressed = self.away and w in self._pinnable()
            for w in self._were_showing:
                if w.suppressed:
                    continue  # pinned, but the game isn't in front: back with the game
                if getattr(w, "status", "idle") != "idle" or getattr(w, "keeps_showing", False):
                    w.show()
            self._were_showing = []
        self.hidden_changed.emit(on)

    def toggle_hidden(self) -> bool:
        self.set_hidden(not self.hidden)
        return self.hidden

    # -- O3: Overlay Focus --
    def anything_editing(self) -> bool:
        """Any overlay open for clicks, UEX Lookup included (it has its own key and
        isn't part of Overlay Focus)."""
        return any(getattr(w, "editing", False) for w in self.windows())

    def toggle_focus(self, only: list | None = None) -> bool:
        """One key for every overlay you can click: all of them take the mouse and keys,
        or all go back to click-through and the game gets focus again. Returns True when
        they're clickable now. `only`: just these ("edit notes" opens notes, not the
        Contract Board)."""
        boxes = self.interactive() if only is None else list(only)
        if not boxes:
            return False
        if any(getattr(w, "editing", False) for w in boxes):
            for w in boxes:
                w.stop_editing()
            return False
        if self.hidden:
            self.set_hidden(False)
        for w in boxes:
            w.start_editing()
        return True

    # -- O2: Arrange All --
    def arrange_all(self, only: list | None = None) -> None:
        """only: just these (one overlay's Arrange button in Settings), with the same
        bar and snapping as Arrange All."""
        if self.arranging_all:
            return
        boxes = self.arrangeable() if only is None else [w for w in only if w in self.windows()]
        if not boxes:
            self.arranged.emit()
            return
        self.arranging_all = True
        self._arranging = boxes
        for w in self._riders():
            w.hide()  # placed with the overlay it belongs to
        for w in boxes:
            w.arrange(bar=False)
        from dudecmd.ui.overlays.arrange_all import ArrangeAllBar

        if self.bar is None:
            self.bar = ArrangeAllBar(self)
            self.bar.done.connect(self.end_arrange_all)
        self.bar.say(len(boxes))
        self.bar.place()
        self.bar.show()
        self.bar.raise_()
        self.bar.activateWindow()
        self.moved()

    def end_arrange_all(self) -> None:
        if not self.arranging_all:
            return
        self.arranging_all = False
        if self.bar is not None:
            self.bar.hide()
        boxes, self._arranging = self._arranging, []
        for w in boxes:
            w.end_arrange(quiet=True)
        for w in self._riders():
            w.show_when_closed()
        self.arranged.emit()

    def snap(self, window, r: QRect, edge: str) -> QRect:
        """Line up the edges being moved with nearby edges of the other overlays and of
        the screen. edge: "" moves the whole box; otherwise the l/r/t/b being dragged."""
        xs, ys = self._lines(window, r)
        moving = edge or "lrtb"
        dx = _nearest([r.left(), r.right() + 1], xs) if "l" in moving or "r" in moving else 0
        dy = _nearest([r.top(), r.bottom() + 1], ys) if "t" in moving or "b" in moving else 0
        if not edge:
            return r.translated(dx, dy)
        out = QRect(r)
        if "l" in edge:
            d = _nearest([r.left()], xs)
            out.setLeft(r.left() + d)
        if "r" in edge:
            d = _nearest([r.right() + 1], xs)
            out.setRight(r.right() + d)
        if "t" in edge:
            d = _nearest([r.top()], ys)
            out.setTop(r.top() + d)
        if "b" in edge:
            d = _nearest([r.bottom() + 1], ys)
            out.setBottom(r.bottom() + d)
        return out

    def _lines(self, window, r: QRect) -> tuple[list[int], list[int]]:
        xs, ys = [], []
        for w in self.arrangeable():
            if w is window or not w.isVisible():
                continue
            g = w.geometry()
            xs += [g.left(), g.right() + 1]
            ys += [g.top(), g.bottom() + 1]
        screen = QGuiApplication.screenAt(r.center()) or QGuiApplication.primaryScreen()
        if screen is not None:
            a = screen.availableGeometry()
            xs += [a.left(), a.right() + 1]
            ys += [a.top(), a.bottom() + 1]
        return xs, ys

    def overlapping(self, window) -> bool:
        g = window.geometry()
        return any(
            w is not window and w.isVisible() and w.geometry().intersects(g)
            for w in self.arrangeable()
        )

    def moved(self) -> None:
        """After any move in Arrange All: mark the boxes that sit on top of another."""
        for w in self.arrangeable():
            over = self.arranging_all and self.overlapping(w)
            if getattr(w, "overlap", False) != over:
                w.overlap = over
                w.update()

    # -- O5: layouts --
    def layouts(self) -> dict[str, dict]:
        return self.service.config.setdefault("overlay_layouts", {})

    def save_layout(self, name: str) -> str:
        """Keep where every overlay sits and whether the Command Overlay shows, under a
        name. Nothing else: a layout never changes how an overlay looks."""
        name = " ".join(name.split())
        if not name:
            raise ValueError("A layout needs a name.")
        saved = {}
        for w in self.arrangeable():
            g = w.saved_geometry()
            saved[w.key] = {"geometry": [g.x(), g.y(), g.width(), g.height()]}
            if hasattr(w, "set_shown"):  # notes keep whether they're hidden, per layout
                saved[w.key]["shown"] = bool(w.note.shown)
        saved["overlay"] = {**saved.get("overlay", {}), "enabled": self._command_shows()}
        self.layouts()[name] = saved
        self._save()
        return name

    def apply_layout(self, name: str) -> bool:
        layout = self.layouts().get(name)
        if layout is None:
            return False
        for w in self.arrangeable():
            part = layout.get(w.key) or {}
            if "geometry" in part:
                w.cfg["geometry"] = list(part["geometry"])
                if w.isVisible() or w.arranging:
                    w.setGeometry(w.saved_geometry())
            if "shown" in part and hasattr(w, "set_shown"):
                w.set_shown(bool(part["shown"]))  # saves, and shows or hides it
        if "enabled" in (layout.get("overlay") or {}):
            self.service.config.setdefault("overlay", {})["enabled"] = layout["overlay"]["enabled"]
            for w in self.windows():
                if w.key == "overlay":
                    w.settings_changed()
        self.service.config["overlay_layout"] = name
        self._save()
        return True

    def delete_layout(self, name: str) -> None:
        self.layouts().pop(name, None)
        if self.service.config.get("overlay_layout") == name:
            self.service.config.pop("overlay_layout", None)
        self._save()

    def _command_shows(self) -> bool:
        return bool((self.service.config.get("overlay") or {}).get("enabled"))

    def _save(self) -> None:
        from dudecmd.store.config import save_config

        save_config(self.service.config)
        pipeline = getattr(self.service, "pipeline", None)
        if pipeline is not None:  # "<name> layout" follows the names
            pipeline.reload_phrases()

    # -- O6: screens --
    def refit(self) -> None:
        """A screen went away or came back: anything showing off-screen moves onto the
        main screen instead of vanishing. Hidden ones are fitted when they next show."""
        for w in self.windows():
            if w.isVisible():
                w.setGeometry(w.fit(w.geometry()))


def _nearest(edges: list[int], lines: list[int]) -> int:
    """The smallest shift (within SNAP) that puts one of `edges` on one of `lines`."""
    best = 0
    for e in edges:
        for line in lines:
            d = line - e
            if abs(d) <= SNAP and (best == 0 or abs(d) < abs(best)):
                best = d
    return best
