"""Every note, as one list (spec 7A.2, "Many notes"): load them at start, add, rename,
delete, and show, hide, or edit them all at once."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from dudecmd.store.notes import Note, delete_note, load_notes
from dudecmd.ui.overlays.note import NoteOverlay

MAX_IMPORT = 512 * 1024  # bytes; a note, not a book


class Notes(QObject):
    changed = Signal()  # a note was added, removed, renamed, or saved
    say = Signal(str)  # a short message over the game (pinned, closed)

    def __init__(self, service, manager, folder=None, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        self.manager = manager
        self.folder = folder  # None: the app's notes folder
        self.boxes: list[NoteOverlay] = []
        self.last: NoteOverlay | None = None  # the note last opened for typing
        self._names: list[tuple[str, str]] = []
        for note in load_notes(folder) if folder else load_notes():
            self._add(note)
        self.changed.connect(self._refresh_lists)
        self._refresh_lists()

    def _add(self, note: Note) -> NoteOverlay:
        box = NoteOverlay(self.service, note, self.folder)
        box.changed.connect(self.changed)
        box.editing_changed.connect(self._editing_changed)
        box.switch_to.connect(lambda nid, b=box: self.switch(b, nid))
        box.new_requested.connect(lambda b=box: self.new_note(near=b))
        box.say.connect(self.say)
        box.delete_requested.connect(lambda b=box: self._delete_from_note(b))
        self.manager.register(box, note.name, interactive=self.on)
        self.boxes.append(box)
        if self.on:
            box.show_pinned()
        return box

    @property
    def on(self) -> bool:
        return bool((self.service.config.get("notes") or {}).get("enabled", True))

    def set_enabled(self, on: bool) -> None:
        """Notes switched off: every note goes, and Overlay Focus leaves them out.
        Switched on: the ones that weren't hidden come back."""
        mine = set(map(id, self.boxes))
        for e in self.manager.entries:
            if id(e.window) in mine:
                e.interactive = on
        if on:
            for b in self.boxes:
                b.suppressed = False
                b.show_pinned()
        else:
            for b in self.boxes:  # out of the way, but each keeps whether it's hidden
                if b.editing:
                    b.stop_editing()
                b.hide()

    def _editing_changed(self, on: bool) -> None:
        box = self.sender()
        if on and isinstance(box, NoteOverlay):
            self.last = box
        self.service.notes_editing = any(b.editing for b in self.boxes)

    # -- dictation --
    def dictate(self, words: str, at_cursor: bool) -> NoteOverlay:
        """At the cursor of the note being typed in, or as a new line in the note last
        edited (a new note when there are none)."""
        editing = [b for b in self.boxes if b.editing]
        if at_cursor and editing:
            box = next((b for b in editing if b.text.hasFocus()), None)
            box = box or (self.last if self.last in editing else editing[0])
            box.write_at_cursor(words)
            return box
        box = self.last if self.last in self.boxes else (self.boxes[-1] if self.boxes else None)
        if box is None:
            box = self.new_note(editing=False)
        self.last = box
        box.add_line(words)
        return box

    def find(self, note_id: str) -> NoteOverlay | None:
        return next((b for b in self.boxes if b.note.id == note_id), None)

    def _refresh_lists(self) -> None:
        """Each note's switcher lists every note."""
        names = [(b.note.id, b.note.name) for b in self.boxes]
        if names == self._names and all(b.switch.count() == len(names) for b in self.boxes):
            return
        self._names = names
        for b in self.boxes:
            b.set_note_list(names)

    def switch(self, box: NoteOverlay, note_id: str) -> NoteOverlay | None:
        """The switcher: open another note for typing. A hidden one takes this one's
        place (and this one goes); one already on screen opens where it is."""
        target = self.find(note_id)
        if target is None or target is box:
            return target
        if not (target.note.shown and target.isVisible()):
            g = box.geometry()
            target.setGeometry(g)
            target.note.cfg["geometry"] = [g.x(), g.y(), g.width(), g.height()]
            target.note.shown = True
            target.suppressed = False
            target.start_editing(keys=True)
            box.set_shown(False)
        else:
            target.start_editing(keys=True)
            box.stop_editing()
        self.last = target
        box.set_note_list(self._names)  # back to showing its own name
        return target

    def new_note(
        self, name: str = "", *, editing: bool = True, near: NoteOverlay | None = None
    ) -> NoteOverlay:
        n = len(self.boxes) + 1
        note = Note(name=" ".join(name.split()) or ("Note" if n == 1 else f"Note {n}"))
        opacity = (self.service.config.get("notes") or {}).get("opacity")
        if opacity is not None:
            note.look["opacity"] = max(0.3, min(1.0, float(opacity)))
        offset = 30 * (n - 1)  # each new one a little lower, so they don't stack exactly
        note.cfg["geometry"] = [80 + offset, 160 + offset, 400, 240]
        if near is not None:  # the + on a note: just below and right of it
            g = near.geometry()
            note.cfg["geometry"] = [g.x() + 30, g.y() + 30, g.width(), g.height()]
        box = self._add(note)
        box.save()
        if editing:
            box.start_editing(keys=True)  # made to type in
        self.changed.emit()
        return box

    # -- export and import (spec 7A.4) --
    def export(self, box: NoteOverlay, path, *, plain: bool = False) -> None:
        from pathlib import Path

        from dudecmd.ui.overlays.note import plain_text

        box.save()
        md = box.note.markdown
        Path(path).write_text(plain_text(md) if plain else md, encoding="utf-8")

    def import_file(self, path) -> NoteOverlay:
        """A Markdown (or plain text) file as a new note, named after the file.
        Raises OSError or ValueError for a file that can't be read or is too big."""
        from pathlib import Path

        from dudecmd.ui.overlays.note import clean_markdown

        p = Path(path)
        if p.stat().st_size > MAX_IMPORT:
            raise ValueError("That file is too big for a note.")
        md = p.read_text(encoding="utf-8-sig", errors="replace")
        box = self.new_note(p.stem)
        box.text.setMarkdown(clean_markdown(md))
        box.save()
        return box

    def _delete_from_note(self, box: NoteOverlay) -> None:
        name = box.note.name
        self.delete(box)
        self.say.emit(f"{name} deleted.")

    def delete(self, box: NoteOverlay) -> None:
        if box.editing:
            box.stop_editing()  # gives the game its keys back
        box.save_timer.stop()
        box.editing = False
        box.hide()
        self.manager.unregister(box)
        self.boxes.remove(box)
        delete_note(box.note.id, self.folder)
        box.deleteLater()
        self._editing_changed(False)
        self.changed.emit()

    # -- all at once ("show notes", "hide notes", "edit notes") --
    def show_all(self) -> None:
        """Every note up, hidden ones too, and they stay up."""
        for b in self.boxes:
            b.suppressed = bool(self.manager.away or self.manager.hidden)
            b.set_shown(True)

    def hide_all(self) -> None:
        """Every note hidden until it's shown again."""
        for b in self.boxes:
            b.set_shown(False)

    def toggle_all(self) -> None:
        """Show every note, or hide them all when any is up."""
        if any(b.note.shown for b in self.boxes):
            self.hide_all()
        else:
            self.show_all()

    def edit_all(self) -> bool:
        """Overlay Focus, for notes. Returns True when they're open for editing now."""
        if not self.boxes:
            self.new_note()
            return True
        return self.manager.toggle_focus(only=self.boxes)

    def stop_all(self) -> None:
        for b in self.boxes:
            b.stop_editing()
