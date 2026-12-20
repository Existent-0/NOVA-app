"""Notes over the game (spec Epic E): saving, the two states, the pin, formatting, and
working with the overlay manager."""

from __future__ import annotations

import json

import numpy as np
import pytest
from PySide6.QtCore import QMimeData, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QKeySequence, QTextCursor
from PySide6.QtTest import QTest
from test_ui import qapp, service  # noqa: F401
from test_voice import index  # noqa: F401

from dudecmd.store.notes import Note, delete_note, load_notes, save_note


@pytest.fixture
def focus_calls(monkeypatch):
    from dudecmd import system

    calls = []
    monkeypatch.setattr(system, "active_window", lambda: 4242)
    monkeypatch.setattr(system, "focus_window", lambda h: calls.append(h) or True)
    return calls


def _box(service, tmp_path, **kw):  # noqa: F811
    from dudecmd.ui.overlays.note import NoteOverlay

    note = Note(name="Route", **kw)
    note.cfg["geometry"] = [100, 100, 360, 260]
    return NoteOverlay(service, note, tmp_path)


# -- the store --
def test_notes_save_with_a_markdown_copy_and_load_back(tmp_path):
    n = Note(name="Shopping", shown=False, html="<p>x</p>", markdown="- medpens\n")
    n.cfg["geometry"] = [1, 2, 300, 200]
    save_note(n, tmp_path)
    assert (tmp_path / f"{n.id}.md").read_text(encoding="utf-8") == "- medpens\n"
    (tmp_path / "broken.json").write_text("{nope", encoding="utf-8")
    [back] = load_notes(tmp_path)
    assert back.name == "Shopping" and not back.shown and back.cfg["geometry"] == [1, 2, 300, 200]
    assert back.look["font"]  # older files get the default look
    delete_note(n.id, tmp_path)
    assert not list(tmp_path.glob(f"{n.id}.*"))


# -- the two states, and staying up --
def test_editing_takes_input_and_closing_gives_focus_back(service, qapp, tmp_path, focus_calls):  # noqa: F811
    box = _box(service, tmp_path)
    assert box.windowFlags() & Qt.WindowType.WindowTransparentForInput  # closed: click-through
    box.start_editing(keys=True)
    assert box.editing and not box.text.isReadOnly() and not box.bar.isHidden()
    assert not box.windowFlags() & Qt.WindowType.WindowTransparentForInput
    assert not hasattr(box, "idle")  # no timer: it stays open until you close it
    box.stop_editing()
    assert focus_calls == [4242]  # back to the window that was in front
    assert box.text.isReadOnly() and box.windowFlags() & Qt.WindowType.WindowTransparentForInput


def test_pin_close_and_esc(service, qapp, tmp_path, focus_calls):  # noqa: F811
    """Pinned (the start): Esc leaves it on screen. Not pinned: Esc puts it away. ✕
    puts any note away. Pin and Close each say so over the game."""
    box = _box(service, tmp_path)
    box.text.setPlainText("Lorville, then Everus")  # a blank note would close anyway
    said = []
    box.say.connect(said.append)
    assert box.note.pin and box.pin.isChecked()
    box.start_editing()
    box.stop_editing()
    assert box.isVisible() and box.note.shown  # pinned: stays up

    box.start_editing()
    box.pin.click()  # unpin
    assert not box.note.pin and said[-1].startswith("Note unpinned")
    box.stop_editing()  # Esc
    assert not box.isVisible() and not box.note.shown
    saved = json.loads((tmp_path / f"{box.note.id}.json").read_text(encoding="utf-8"))
    assert saved["pin"] is False and saved["shown"] is False

    box.start_editing()  # opened to type in: it's up again
    box.pin.click()  # pin
    assert box.note.pin and said[-1].startswith("Note pinned")
    box.close_btn.click()  # ✕, pinned or not
    assert not box.editing and not box.isVisible() and not box.note.shown
    assert said[-1].startswith("Note closed")


def test_the_note_bar_has_an_opacity_slider(service, qapp, tmp_path):  # noqa: F811
    box = _box(service, tmp_path)
    assert box.opacity.value() == 85
    box.opacity.setValue(50)
    assert box.note.look["opacity"] == 0.5
    box.note.look["opacity"] = 0.7  # from Settings or Note Look
    box.settings_changed()
    assert box.opacity.value() == 70


def test_switch_notes_and_make_new_ones_from_the_bar(service, qapp, tmp_path, focus_calls):  # noqa: F811
    from dudecmd.ui.overlays.manager import OverlayManager
    from dudecmd.ui.overlays.notes import Notes

    notes = Notes(service, OverlayManager(service), tmp_path)
    a = notes.new_note("Route")
    b = notes.new_note("Prices", editing=False)
    b.set_shown(False)
    assert [a.switch.itemText(i) for i in range(a.switch.count())] == ["Route", "Prices"]
    assert a.switch.currentText() == "Route"

    a.switch.setCurrentIndex(1)
    a.switch.activated.emit(1)  # pick Prices: it takes Route's place, Route goes
    assert b.editing and b.isVisible() and b.geometry() == a.geometry()
    assert not a.isVisible() and not a.note.shown and a.switch.currentText() == "Route"
    assert notes.last is b

    b.new_btn.click()  # + : a new note just below and right, ready to type in
    c = notes.boxes[-1]
    assert c.editing and c.geometry().topLeft() == b.geometry().topLeft() + QPoint(30, 30)
    assert all(x.switch.count() == 3 for x in notes.boxes)
    for x in notes.boxes:
        x.stop_editing()


def test_esc_closes_editing(service, qapp, tmp_path, focus_calls):  # noqa: F811
    box = _box(service, tmp_path)
    box.start_editing()
    QTest.keyClick(box, Qt.Key.Key_Escape)
    assert not box.editing


# -- formatting --
def test_typing_a_dash_or_brackets_starts_a_list(service, qapp, tmp_path):  # noqa: F811
    box = _box(service, tmp_path)
    box.start_editing()
    QTest.keyClicks(box.text, "- ")
    assert box.text.textCursor().currentList() is not None
    QTest.keyClicks(box.text, "medpens")
    QTest.keyClick(box.text, Qt.Key.Key_Return)
    QTest.keyClick(box.text, Qt.Key.Key_Return)  # an empty item ends the list
    QTest.keyClicks(box.text, "[ ] ")
    fmt = box.text.textCursor().blockFormat()
    assert fmt.marker() == fmt.MarkerType.Unchecked
    QTest.keyClick(box.text, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    assert box.text.textCursor().blockFormat().marker() == fmt.MarkerType.Checked
    box.stop_editing()


def test_toolbar_formats_and_saves_markdown(service, qapp, tmp_path, focus_calls):  # noqa: F811
    box = _box(service, tmp_path)
    box.start_editing()
    box.text.setPlainText("Lorville")
    c = box.text.textCursor()
    c.select(QTextCursor.SelectionType.Document)
    box.text.setTextCursor(c)
    box.toggle_bold()
    box.make_list("checks")
    box.save()
    md = (tmp_path / f"{box.note.id}.md").read_text(encoding="utf-8")
    # Qt writes **bold** to Markdown only when real fonts are loaded (Linux CI has them).
    assert "- [ ] Lorville" in md or "- [ ] **Lorville**" in md
    assert "font-weight:700" in box.note.html
    box.make_list("checks")  # again: no longer a list
    assert box.text.textCursor().currentList() is None
    box.set_heading(1)
    assert box.text.textCursor().blockFormat().headingLevel() == 1


def test_paste_keeps_bold_and_drops_colors_and_pictures(service, qapp, tmp_path):  # noqa: F811
    box = _box(service, tmp_path)
    box.start_editing()
    m = QMimeData()
    m.setHtml(
        '<p><b>Hurston</b> <span style="color:#ff0000">red</span>'
        '<img src="https://example.invalid/x.png"></p>'
    )
    box.text.insertFromMimeData(m)
    html = box.text.toHtml()
    assert "font-weight" in html or "<b>" in html
    assert "#ff0000" not in html.lower() and "<img" not in html
    box.stop_editing()


# -- with the overlay manager --
def test_overlay_focus_opens_every_note_and_closes_them(service, qapp, tmp_path, focus_calls):  # noqa: F811
    from dudecmd.ui.overlays.manager import OverlayManager
    from dudecmd.ui.overlays.notes import Notes

    m = OverlayManager(service)
    notes = Notes(service, m, tmp_path)
    a = notes.new_note("Route")
    b = notes.new_note()
    assert b.note.name == "Note 2" and a.editing and b.editing
    assert m.toggle_focus() is False  # something was open: close them all
    assert not a.editing and not b.editing
    assert m.toggle_focus() is True and a.editing and b.editing
    m.toggle_focus()
    assert service.overlay_windows[-2:] == (int(a.winId()), int(b.winId()))
    notes.delete(a)
    assert notes.boxes == [b] and not list(tmp_path.glob(f"{a.note.id}.*"))
    assert len(service.overlay_windows) == 1


def test_hide_all_and_layouts_include_notes(service, qapp, tmp_path, focus_calls):  # noqa: F811
    from dudecmd.ui.overlays.manager import OverlayManager
    from dudecmd.ui.overlays.notes import Notes

    m = OverlayManager(service)
    notes = Notes(service, m, tmp_path)
    box = notes.new_note("Route")
    box.text.setPlainText("Lorville, then Everus")  # a blank note would close
    box.stop_editing()
    assert box.isVisible()
    m.set_hidden(True)
    assert not box.isVisible()
    m.set_hidden(False)
    assert box.isVisible()  # it was up, so it comes back
    m.save_layout("Hauling")
    notes.hide_all()
    assert not box.isVisible() and not box.note.shown
    m.apply_layout("Hauling")
    assert box.note.shown and box.isVisible()
    notes.toggle_all()  # a macro pad's Show or Hide Notes
    assert not box.isVisible()
    notes.toggle_all()
    assert box.isVisible()


def test_notes_load_at_start_and_show_unless_hidden(service, qapp, tmp_path):  # noqa: F811
    import json as _json

    from dudecmd.ui.overlays.manager import OverlayManager
    from dudecmd.ui.overlays.notes import Notes

    up = Note(name="Up")
    up.cfg["geometry"] = [100, 100, 360, 200]
    save_note(up, tmp_path)
    save_note(Note(name="Down", shown=False), tmp_path)
    old = Note(name="Old")  # saved by 0.15.1, with a pin that was off: it shows now
    path = save_note(old, tmp_path)
    data = _json.loads(path.read_text(encoding="utf-8"))
    data.pop("shown")
    data["pinned"] = False
    path.write_text(_json.dumps(data), encoding="utf-8")
    notes = Notes(service, OverlayManager(service), tmp_path)
    shown = {b.note.name: b.isVisible() for b in notes.boxes}
    assert shown == {"Up": True, "Down": False, "Old": True}
    assert notes.find(up.id).geometry() == QRect(100, 100, 360, 200)


def test_note_phrases_are_app_commands():
    from dudecmd.pipeline import APP_PHRASES

    assert APP_PHRASES["app:edit_notes"] == ["edit notes"]
    assert APP_PHRASES["app:show_notes"] == ["show notes"]
    assert APP_PHRASES["app:hide_notes"] == ["hide notes"]


# -- typing in a note while push-to-talk works (spec 7A.5) --
def test_our_own_keys_are_held_back_only_while_typing_in_a_note():
    from dudecmd.system.events import HookEvent
    from dudecmd.triggers.base import (
        HookTriggerSource,
        HotkeyState,
        PushToTalkState,
        TriggerRouter,
        parse_triggers,
    )

    talks = []
    router = TriggerRouter(
        [
            PushToTalkState(parse_triggers(["capslock"]), lambda: talks.append(1), lambda: None),
            HotkeyState(parse_triggers(["lalt+v"]), lambda: None),
        ]
    )
    src = HookTriggerSource(router)
    caps = parse_triggers(["capslock"])[0].key_id
    v = parse_triggers(["v"])[0].key_id
    lalt = parse_triggers(["lalt"])[0].key_id

    def press(key_id, ours=False):
        _, scan, ext = key_id
        return src._on_event(HookEvent("key", True, 0.0, scan=scan, extended=ext, ours=ours))

    typing = [False]
    src.hold_back = lambda: typing[0]
    assert press(caps) is False and talks == [1]  # not typing in a note: passes on
    typing[0] = True
    assert press(caps) is True  # still push-to-talk, but Caps Lock doesn't flip
    assert press(v) is True  # a hotkey's main key doesn't type either
    assert press(lalt) is False  # modifiers always pass on
    assert press(parse_triggers(["k"])[0].key_id) is False  # any other key types as usual
    assert press(caps, ours=True) is False  # our own key presses are never held


def test_editing_a_note_tells_the_service(service, qapp, tmp_path, focus_calls):  # noqa: F811
    from dudecmd.ui.overlays.manager import OverlayManager
    from dudecmd.ui.overlays.notes import Notes

    notes = Notes(service, OverlayManager(service), tmp_path)
    box = notes.new_note()
    assert service.notes_editing is True
    box.stop_editing()
    assert service.notes_editing is False


def test_size_and_font_go_to_the_selection_or_the_whole_note(service, qapp, tmp_path):  # noqa: F811
    from dudecmd.ui.overlays.note import note_fonts

    box = _box(service, tmp_path)
    box.start_editing()
    box.text.setPlainText("Crusader")
    box.set_size(18)  # nothing selected: the whole note
    assert box.note.look["size"] == 18
    c = box.text.textCursor()
    c.select(QTextCursor.SelectionType.Document)
    box.text.setTextCursor(c)
    box.set_size(9)
    assert box.note.look["size"] == 18 and "font-size:9pt" in box.text.toHtml()
    fonts = note_fonts()
    assert fonts[:2] == ["Lato", "Saira Semi Condensed"]  # the system's only if installed
    box.text.setTextCursor(QTextCursor(box.text.document()))
    box.set_font(fonts[-1])
    assert box.note.look["font"] == fonts[-1]


def test_the_emoji_button_opens_the_systems_picker(service, qapp, tmp_path, monkeypatch):  # noqa: F811
    from dudecmd import system

    opened = []
    monkeypatch.setattr(system, "open_emoji_picker", lambda: opened.append(1) or True)
    box = _box(service, tmp_path)
    box.emoji_btn.click()
    assert opened == [1] and box.editing  # it opens editing first, so the emoji lands here


# -- the look (7A.2, 7A.7) --
def test_every_preset_passes_contrast_and_nearest_passing_does():
    from dudecmd.store.notes import (
        DARK_TEXT,
        LIGHT_TEXT,
        MIN_CONTRAST,
        PRESETS,
        contrast,
        nearest_passing,
        text_for,
    )

    for _name, bg, fg in PRESETS:
        assert contrast(fg, bg) >= MIN_CONTRAST, _name
    assert text_for("#000000") == LIGHT_TEXT and text_for("#FFFFFF") == DARK_TEXT
    for bg in ("#7A6F8C", "#808080", "#3F6FAF", "#C04040"):
        fg = text_for(bg)
        fixed = nearest_passing(bg, fg)
        assert contrast(fg, fixed) >= MIN_CONTRAST
    assert nearest_passing("#14121C", LIGHT_TEXT) == "#14121C"  # already fine: unchanged


def test_look_dialog_previews_warns_and_cancel_puts_it_back(service, qapp, tmp_path):  # noqa: F811
    from dudecmd.store.notes import MIN_CONTRAST, contrast
    from dudecmd.ui.overlays.note_look import NoteLookDialog

    box = _box(service, tmp_path)
    d = NoteLookDialog(box)
    paper = next(s for s in d.swatches if "Paper" in s.text())
    paper.click()
    assert box.note.look["background"] == "#F1EDE3" and box.ink == box.note.look["text"]
    assert paper.text().startswith("✓") and d.warn_row.isHidden()
    d.set_background("#808080", "#ECE8F4")  # mid gray with light text: hard to read
    assert not d.warn_row.isHidden() and d.fix.text().startswith("Use #")
    d.fix.click()
    look = box.note.look
    assert contrast(look["text"], look["background"]) >= MIN_CONTRAST and d.warn_row.isHidden()
    d.opacity.setValue(50)
    assert look["opacity"] == 0.5
    d.reject()
    assert box.note.look["background"] == "#14121C" and box.note.look["opacity"] == 0.85


def test_high_contrast_overrides_a_notes_colors(service, qapp, tmp_path):  # noqa: F811
    from dudecmd.ui.widgets.common import PALETTE

    box = _box(service, tmp_path)
    box.note.look.update(background="#F1EDE3", text="#16141C")
    service.config.setdefault("access", {})["high_contrast"] = "on"
    box._apply_look()
    assert box.ink == PALETTE["text"]
    assert box._background().name() == QColor(PALETTE["background"]).name()


# -- export, import, and phrases (7A.4, 7A.6) --
def test_export_as_markdown_or_plain_text_and_import_back(service, qapp, tmp_path, focus_calls):  # noqa: F811
    from dudecmd.ui.overlays.manager import OverlayManager
    from dudecmd.ui.overlays.note import plain_text
    from dudecmd.ui.overlays.notes import MAX_IMPORT, Notes

    notes = Notes(service, OverlayManager(service), tmp_path / "notes")
    (tmp_path / "notes").mkdir(exist_ok=True)
    box = notes.new_note("Route")
    box.text.setMarkdown("# Lorville\n\n- [x] Medpens\n- [ ] Ammo\n")
    notes.export(box, tmp_path / "route.md")
    md = (tmp_path / "route.md").read_text(encoding="utf-8")
    assert "# Lorville" in md and "- [x] Medpens" in md
    notes.export(box, tmp_path / "route.txt", plain=True)
    txt = (tmp_path / "route.txt").read_text(encoding="utf-8")
    assert txt.startswith("Lorville") and "- [ ] Ammo" in txt
    assert plain_text("**Sell** at *TDD*, 2*3*4\n") == "Sell at TDD, 2*3*4\n"

    src = tmp_path / "Shopping list.md"
    src.write_text(
        "## Lorville\n\n- [ ] Medpens ![x](http://example.invalid/a.png)<img src=x>\n",
        encoding="utf-8",
    )
    new = notes.import_file(src)
    assert new.note.name == "Shopping list" and new in notes.boxes
    assert "Medpens" in new.note.markdown and "img" not in new.note.html
    assert "example.invalid" not in new.note.markdown
    big = tmp_path / "big.md"
    big.write_bytes(b"x" * (MAX_IMPORT + 1))
    with pytest.raises(ValueError):
        notes.import_file(big)


def test_note_phrases_can_be_changed(service):  # noqa: F811
    from dudecmd.store.config import DEFAULTS

    assert DEFAULTS["notes"]["edit_phrases"] == ["edit notes"]
    p = service.pipeline
    p.voice_control = True
    p.note_phrases = {"app:edit_notes": ["open notepad"], "app:hide_notes": []}
    p.reload_phrases()
    assert p.matcher.match("open notepad").command_id == "app:edit_notes"
    hit = p.matcher.match("edit notes")
    assert hit is None or hit.command_id != "app:edit_notes"  # replaced, not added to
    assert p.matcher.match("show notes").command_id == "app:show_notes"  # untouched


def test_the_service_passes_note_phrases_on(service):  # noqa: F811
    service.config["notes"] = {"show_phrases": [" pull  up notes ", "Pull up notes"]}
    service._apply_access()
    assert service.pipeline.note_phrases == {"app:show_notes": ["pull up notes"]}


# -- dictation into notes (7A.6, E5) --
def test_the_dictation_phrase_comes_off():
    from dudecmd.pipeline import DEFAULT_DICTATE_PHRASES, strip_dictate_phrase

    ps = DEFAULT_DICTATE_PHRASES
    assert strip_dictate_phrase("Note: pick up medpens at Lorville.", ps) == (
        "Pick up medpens at Lorville."
    )
    assert strip_dictate_phrase("Take a note, refuel at Everus.", ps) == "Refuel at Everus."
    assert strip_dictate_phrase("note", ps) is None  # nothing to write
    assert strip_dictate_phrase("Notebook open", ps) is None
    assert strip_dictate_phrase("landing gear", ps) is None


def _dictation_pipeline(index, text, tmp_path, commands=None):  # noqa: F811
    from test_voice import make_pipeline

    from dudecmd.store.commands import CommandSet

    p, sender, fb = make_pipeline(index, text, commands or CommandSet([]), tmp_path)
    hints = []
    real = p.engine.transcribe

    def transcribe(audio, hints_on=True, **kw):
        hints.append(kw.get("hints", True))
        return real(audio)

    p.engine.transcribe = transcribe
    said = []
    p.on_dictate = lambda text, at: said.append((text, at))
    return p, sender, fb, said, hints


def test_note_then_words_adds_a_line(index, tmp_path):  # noqa: F811
    p, sender, fb, said, hints = _dictation_pipeline(index, "Note, buy medpens.", tmp_path)
    p.process(np.zeros(16000, np.float32), 0.0)
    assert said == [("Buy medpens.", False)] and fb.played == ["confirmed"]
    assert hints == [True] and not sender.sequence()


def test_while_typing_in_a_note_everything_said_goes_in(index, tmp_path):  # noqa: F811
    from dudecmd.store.commands import Command, CommandSet

    cs = CommandSet([Command("c_01", "ship_general/v_toggle_gear", ["landing gear"])])
    p, sender, fb, said, hints = _dictation_pipeline(index, "Landing gear", tmp_path, cs)
    p.dictating = lambda: True
    p.process(np.zeros(16000, np.float32), 0.0)
    assert said == [("Landing gear", True)] and hints == [False]  # no command hints
    assert p._exec_q.empty()  # the command didn't run
    p.engine.text = "edit notes"  # a NOVA phrase said on its own still works
    apps = []
    p.on_app = apps.append
    p.voice_control = True
    p.reload_phrases()
    p.process(np.zeros(16000, np.float32), 0.0)
    assert apps == ["edit_notes"] and len(said) == 1


def test_open_mic_never_dictates_without_its_wake_phrase(index, tmp_path):  # noqa: F811
    p, sender, fb, said, hints = _dictation_pipeline(index, "Note, buy medpens", tmp_path)
    p.dictating = lambda: True
    p.process(np.zeros(16000, np.float32), 0.0, open_mic=True)
    assert said == []


def test_dictation_lands_in_the_right_note(service, qapp, tmp_path, focus_calls):  # noqa: F811
    from dudecmd.ui.overlays.manager import OverlayManager
    from dudecmd.ui.overlays.notes import Notes

    notes = Notes(service, OverlayManager(service), tmp_path)
    first = notes.dictate("Buy medpens.", False)  # no notes yet: one is made, not opened
    assert notes.boxes == [first] and not first.editing and first.isVisible()  # a peek
    assert first.text.toPlainText() == "Buy medpens."
    box = notes.new_note("Route")
    box.text.setMarkdown("- [x] Hurston\n")
    box.stop_editing()
    assert notes.dictate("Arial.", False) is box  # the note last opened for typing
    lines = box.text.toPlainText().splitlines()
    assert lines == ["Hurston", "Arial"]  # the next list item, full stop dropped
    last = box.text.document().lastBlock()
    assert last.textList() is not None
    assert last.blockFormat().marker() == last.blockFormat().MarkerType.Unchecked
    box.start_editing()
    box.text.setPlainText("Refuel")
    c = box.text.textCursor()
    c.movePosition(QTextCursor.MoveOperation.End)
    box.text.setTextCursor(c)
    notes.dictate("at Everus", True)
    assert box.text.toPlainText() == "Refuel at Everus"


# -- the clipboard --
def test_copy_gives_markdown_as_plain_text_and_paste_takes_it(service, qapp, tmp_path):  # noqa: F811
    from PySide6.QtWidgets import QApplication

    box = _box(service, tmp_path)
    box.start_editing()
    box.text.setMarkdown("- [ ] Medpens\n- [x] Ammo\n")
    box.text.selectAll()
    data = box.text.selection_data()
    assert "- [ ] Medpens" in data.text() and "- [x] Ammo" in data.text() and data.hasHtml()
    QApplication.clipboard().clear()
    QTest.keySequence(box.text, QKeySequence.StandardKey.Copy)
    assert "- [x] Ammo" in QApplication.clipboard().text()
    box.copy_all()
    assert "- [ ] Medpens" in QApplication.clipboard().text()

    other = _box(service, tmp_path)
    other.start_editing()
    m = QMimeData()
    m.setText("- [ ] Refuel\n- [ ] Repair\n")
    other.text.insertFromMimeData(m)
    assert other.text.document().firstBlock().textList() is not None
    m.setText("just words, 2 * 3")
    other.text.insertFromMimeData(m)
    assert "just words, 2 * 3" in other.text.toPlainText()
    box.stop_editing()
    other.stop_editing()


def test_notes_and_custom_messages_switch_off(service, qapp, tmp_path):  # noqa: F811
    """Both start on. Notes off: every note goes, and Overlay Focus leaves them out."""
    from dudecmd.store.config import DEFAULTS
    from dudecmd.ui.overlays.manager import OverlayManager
    from dudecmd.ui.overlays.notes import Notes

    assert DEFAULTS["notes"]["enabled"] and DEFAULTS["message_overlay"]["enabled"]
    m = OverlayManager(service)
    notes = Notes(service, m, folder=tmp_path)
    box = notes.new_note("Shopping", editing=False)
    notes.set_enabled(True)
    assert box.isVisible() and box in m.interactive()
    service.config["notes"]["enabled"] = False
    notes.set_enabled(False)
    assert not box.isVisible() and box not in m.interactive() and not notes.on
    assert box.note.shown  # switched off, not hidden: it comes back with Notes
    service.config["notes"]["enabled"] = True
    notes.set_enabled(True)
    assert box.isVisible() and box in m.interactive()
    notes.delete(box)


def test_an_open_note_takes_the_keyboard_or_says_it_could_not(  # noqa: F811
    service,  # noqa: F811
    qapp,  # noqa: F811
    tmp_path,
    focus_calls,
    monkeypatch,
):
    """Open is ready to type in. If Windows keeps the keyboard with the game, there's no
    cursor pretending otherwise, and a click in the text takes it."""
    from dudecmd import system
    from dudecmd.ui.overlays import panel

    box = _box(service, tmp_path)
    box.start_editing()
    assert box.has_keys
    box.stop_editing()
    assert focus_calls == [4242]

    monkeypatch.setattr(panel, "_real_windows", lambda: True)
    monkeypatch.setattr(system, "take_foreground", lambda h: False)
    box.start_editing()
    assert box.editing and not box.has_keys and not box.text.hasFocus()
    monkeypatch.setattr(system, "take_foreground", lambda h: True)
    box.text.wants_keys.emit()  # a click in the text
    assert box.has_keys
    box.stop_editing()


def test_delete_a_note_from_its_own_menu(service, qapp, tmp_path, focus_calls, monkeypatch):  # noqa: F811
    from dudecmd.ui.overlays.manager import OverlayManager
    from dudecmd.ui.overlays.notes import Notes

    notes = Notes(service, OverlayManager(service), tmp_path)
    keep, gone = notes.new_note("Route", editing=False), notes.new_note("Old list")
    said = []
    notes.say.connect(said.append)
    gone.ask_delete()  # asked inside the note, where it can't hide behind anything
    assert gone._asking.parent() is gone
    gone._asking.no.click()  # Cancel: nothing happens
    assert gone in notes.boxes and gone._asking is None
    gone.ask_delete()
    gone._asking.yes.click()
    assert notes.boxes == [keep] and said == ["Old list deleted."]
    assert focus_calls == [4242]  # it was open: the game got its keys back
    assert not (tmp_path / f"{gone.note.id}.json").exists()
    assert keep.switch.count() == 1


def test_a_click_anywhere_else_puts_the_note_back_to_view(  # noqa: F811
    service,  # noqa: F811
    qapp,  # noqa: F811
    tmp_path,
    focus_calls,
    monkeypatch,
):
    """No in-between states: a press outside the note, once focus has left NOVA,
    ends editing and leaves focus where the player clicked. A press on the note, its
    menu or a dialog it opened doesn't."""
    from dudecmd import system
    from dudecmd.ui.overlays import panel

    box = _box(service, tmp_path)
    box.start_editing()
    down = [True]
    monkeypatch.setattr(system, "mouse_button_down", lambda: down[0])
    monkeypatch.setattr(system, "own_window_in_front", lambda: False)
    later = []
    monkeypatch.setattr(
        panel.QTimer, "singleShot", staticmethod(lambda ms, *a: later.append(a[-1]))
    )

    box._watch_clicks()  # the press that opened it is still down: ignored
    assert later == []
    down[0] = False
    box._watch_clicks()  # let go
    down[0] = True
    monkeypatch.setattr(panel.QApplication, "widgetAt", staticmethod(lambda p: box.text))
    box._watch_clicks()  # a press in the note
    assert later == []
    down[0] = False
    box._watch_clicks()
    down[0] = True
    monkeypatch.setattr(panel.QApplication, "widgetAt", staticmethod(lambda p: None))
    box._watch_clicks()  # a press on the game
    assert len(later) == 1
    monkeypatch.setattr(system, "own_window_in_front", lambda: True)
    later[0]()  # ...but focus stayed with us (the emoji picker): still open
    assert box.editing
    monkeypatch.setattr(system, "own_window_in_front", lambda: False)
    later[0]()
    assert not box.editing and focus_calls == []  # focus stays where they clicked


def test_a_blank_note_closes_when_editing_ends(service, qapp, tmp_path, focus_calls):  # noqa: F811
    """Nothing in it when you go back to the game: it closes, even pinned. It isn't
    deleted, and one with words in it stays up."""
    box = _box(service, tmp_path)
    box.start_editing()
    box.text.setPlainText("   ")
    box.stop_editing()
    assert not box.isVisible() and not box.note.shown
    assert (tmp_path / f"{box.note.id}.json").exists()
    box.start_editing()
    box.text.setPlainText("Buy fuel")
    box.stop_editing()
    assert box.isVisible() and box.note.shown
