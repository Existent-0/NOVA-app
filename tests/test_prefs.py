"""Preferences timings, sequence sharing choices, the sequence list menu, resizable boxes."""

from __future__ import annotations

from test_input import kb, modes  # noqa: F401
from test_ui import qapp, service  # noqa: F401
from test_voice import index  # noqa: F401

from dudecmd.input.activation import HOLD, TimingSettings, build_plan
from dudecmd.store.commands import ACTION_STEP, WAIT_STEP, CommandSet, SequenceStep
from dudecmd.store.share import export_sequences, import_sequences, sequence_names

GEAR = "ship_general/v_toggle_gear"
SELF_DESTRUCT = "ship_general/v_self_destruct"


def test_default_hold_lengthens_holds_but_never_shortens_them(modes):  # noqa: F811
    long_hold = kb("backspace", "delayed_press_long")  # the game needs 1.5 s
    assert build_plan(long_hold, modes, TimingSettings(default_hold_ms=600)).press_ms == 1600
    plan = build_plan(long_hold, modes, TimingSettings(default_hold_ms=2500))
    assert plan.family == HOLD and plan.press_ms == 2500
    # A time set by hand wins over the preference.
    by_hand = build_plan(long_hold, modes, TimingSettings(default_hold_ms=600), hold_ms=1800)
    assert by_hand.press_ms == 1800
    config = {"behavior": {"tap_ms": 40}, "preferences": {"hold_ms": 700}}
    t = TimingSettings.from_config(config)
    assert t.default_hold_ms == 700 and t.continuous_hold_ms == 700
    assert TimingSettings().continuous_hold_ms == 1000


def test_import_just_the_sequences_you_pick():
    src = CommandSet()
    for name in ("Alpha", "Bravo", "Charlie"):
        s = src.add_sequence(name)
        s.steps = [SequenceStep(ACTION_STEP, GEAR)]
    data = export_sequences(src.sequences)
    assert sequence_names(data) == ["Alpha", "Bravo", "Charlie"]
    dst = CommandSet()
    result = import_sequences(data, dst, only={0, 2})
    assert [s.name for s in result.added] == ["Alpha", "Charlie"]
    assert [s.name for s in dst.sequences] == ["Alpha", "Charlie"]


def test_sequence_list_menu_actions_and_editor_defaults(service, qapp):  # noqa: F811
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.sequences_tab import SequencesTab

    service.config["preferences"] = {
        "hold_ms": 0,
        "wait_ms": 1250,
        "after_press_ms": 220,
        "after_hold_ms": 480,
    }
    tab = SequencesTab(service, Bridge(service))
    # Icon buttons at the foot of the list, named for screen readers and tooltips.
    assert tab.import_btn.accessibleName() == "Import"
    assert tab.export_btn.accessibleName() == "Export"
    assert tab.import_btn.toolTip().startswith("Import")
    assert not hasattr(tab.editor, "test_btn")
    a = service.commands.add_sequence("Alpha")
    b = service.commands.add_sequence("Bravo")
    tab.refresh()
    tab._select(a.id)
    ed = tab.editor
    ed._add_wait()
    assert a.steps[-1].type == WAIT_STEP and a.steps[-1].wait_ms == 1250
    ed._insert([SequenceStep(ACTION_STEP, GEAR), SequenceStep(ACTION_STEP, SELF_DESTRUCT)])
    delays = {st.action_id: st.delay_after_ms for st in a.steps if st.type == ACTION_STEP}
    if service.action(GEAR) and service.action(SELF_DESTRUCT):
        assert delays == {GEAR: 220, SELF_DESTRUCT: 480}  # a tap, then a hold
    copied = a.steps[-1]
    copied.delay_after_ms = 999
    ed.steps.setCurrentRow(len(a.steps) - 1)
    ed._duplicate()
    assert a.steps[-1].delay_after_ms == 999  # a copy keeps its own timing

    tab.set_enabled([a, b], False)
    assert not a.enabled and not b.enabled
    tab.duplicate(a)
    assert any(s.name == "Alpha (Copy)" for s in service.commands.sequences)
    tab.delete([a, b], ask=False)
    names = [s.name for s in service.commands.sequences]
    assert "Alpha" not in names and "Bravo" not in names and "Alpha (Copy)" in names


def test_reply_shows_the_main_voice_and_boxes_resize(service, qapp):  # noqa: F811
    from PySide6.QtWidgets import QListWidget

    from dudecmd.ui.widgets.reply import ReplyPicker
    from dudecmd.ui.widgets.resize import BoxGrip

    picker = ReplyPicker(voices=lambda: [], main_voice=lambda: "Burnout")
    assert picker.combo.itemText(0) == "Current Main Voice (Burnout)"

    box = QListWidget()
    cfg: dict = {}
    grip = BoxGrip(box, "test_box", cfg, 140)
    assert box.maximumHeight() == 140
    grip.set_height(320)
    assert box.maximumHeight() == 320 and cfg["ui"]["box_heights"]["test_box"] == 320
    grip.set_height(5)  # never smaller than two rows
    assert box.maximumHeight() >= grip.min_height() > 5
    saved = cfg["ui"]["box_heights"]["test_box"]
    again = BoxGrip(QListWidget(), "test_box", cfg, 140)  # remembered next time
    assert again.target.maximumHeight() == saved


def test_double_bound_actions_use_the_preferred_device():
    from dudecmd.importer.model import Action, Bind
    from dudecmd.pipeline import choose_bind, voice_binds

    a = Action("x/fire", "x", "fire", "Weapons", "Ship", "Fire", "fire", "", None)
    a.binds = [
        Bind("keyboard", 1, "f"),
        Bind("mouse", 1, "mouse4"),
        Bind("joystick", 1, "button1"),
    ]
    assert [b.device for b in voice_binds(a)] == ["keyboard", "mouse"]
    assert choose_bind(a, None).device == "keyboard"
    assert choose_bind(a, None, "mouse").device == "mouse"
    assert choose_bind(a, "keyboard:f", "mouse").device == "keyboard"  # picked by hand wins


def test_coach_tips_close_in_one_click(service, qapp):  # noqa: F811
    from test_extras import _entry

    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.test_tab import TestTab

    tab = TestTab(service, Bridge(service))
    tab.entries = [_entry("", None, 0.0)] * 3
    tab._coach()
    from PySide6.QtWidgets import QPushButton

    closes = [b for b in tab.findChildren(QPushButton) if b.objectName() == "tipClose"]
    assert closes
    closes[0].click()  # hidden for good; Show Hidden Tips brings it back
    assert service.config["ui"]["coach_dismissed"] == ["silent"]
    assert tab.coach.restore_btn.text() == "Show 1 Hidden Tip"


def test_settings_pages_hold_the_right_settings(service, qapp):  # noqa: F811
    from PySide6.QtWidgets import QPushButton

    from dudecmd.ui.settings import SettingsDialog
    from dudecmd.ui.widgets.settings_rows import Switch

    d = SettingsDialog(service, None, "Preferences")  # an old name: now Commands
    assert d.stack.currentIndex() == d.pages["Commands"]
    assert not hasattr(d, "prefer_device")  # keyboard is always preferred; no setting
    assert d.pref_hold.specialValueText().startswith("Game time (")
    assert d.pref_hold.specialValueText().endswith(" ms)")
    d.ensure_all()

    def names(page):
        return {r.name for r, _w in d._rows[page]}

    def groups(page):
        return {r.group.title for r, _w in d._rows[page]}

    assert {"Push-to-Talk", "Open Mic", "Recognition", "Abort"} <= groups("Voice")
    assert {"Microphone", "Audio Output", "Reply voice", "Miss volume"} <= names("Sound")
    assert "Game folders" in names("General") and "Mute keys" in names("Hotkeys")
    assert "Abort hotkey" in names("Voice") and "Abort hotkey" in names("Hotkeys")
    assert "Keep running in system tray when closed" in names("General")
    assert "Automatic updates" in names("General")
    assert "Arrange overlay key" not in names("Overlays")  # taken out
    assert {
        "Only execute commands while game is in focus",
        "Allow concurrent commands",
        "Chain commands",
        "Confirm risky commands",
        "Confirmation phrase",
        "Hold time",
    } <= names("Commands")
    assert groups("Overlays") == {
        "Your Overlays",
        "When It Shows",  # the Command Overlay's own page
        "Look",
        "How Notes Work",
        "Note Phrases",
        "Contract Board",
        "UEX Lookup",
        "Location Titles",
    }

    rows = [r for r, _w in d._rows["Overlays"] if r.group.title == "Your Overlays"]
    names_ = [r.name for r in rows]
    # Every overlay, then Arrange All at the bottom of the list (Layouts under it).
    assert names_.index("All overlays") > max(
        names_.index(n) for n in ("Command Overlay", "Mining Signatures", "Custom Messages")
    )
    # Each overlay's Arrange button sits just left of its switch.
    for r in rows:
        if r.name in ("All overlays", "Layouts"):
            continue
        line = r.layout().itemAt(0).layout()  # name and hint, then the controls
        arrange = next(b for b in r.findChildren(QPushButton) if b.text() == "Arrange")
        switch = next(c for c in r.findChildren(Switch))
        assert arrange.accessibleName() == f"Arrange {r.name}"
        assert line.indexOf(switch) == line.indexOf(arrange) + 1
    # Mining Signatures and Custom Messages had only Arrange on a page: now they have none.
    assert not any(
        getattr(r, "_opens", None)
        for r in rows
        if r.name in ("Mining Signatures", "Custom Messages")
    )
    assert {"Command Overlay", "Mining Signatures", "UEX Lookup", "Contract Board"} <= set(names_)
    assert "Confirm risky commands" not in names("Accessibility")
    # Push-to-talk keys are only on the Voice page now.
    assert "Push-to-talk keys" in names("Voice") and "Push-to-talk keys" not in names("General")
    d.triggers.set_texts(["f10"])
    assert d.result_config()["push_to_talk"]["triggers"] == ["f10"]
    # On/off settings are switches that still read like tick boxes.
    assert isinstance(d.concurrent, Switch) and isinstance(d.aborted_on, Switch)
    d.aborted_on.setChecked(False)
    d.unavailable_on.setChecked(False)
    fb = d.result_config()["feedback"]
    assert fb["confirmed_on"] and fb["repeat_on"]
    assert not fb["aborted_on"] and not fb["unavailable_on"]
    # Hints say what the user asked for.
    hints = {r.name: r.hint() for r, _w in d._rows["Commands"]}
    assert (
        hints["Allow concurrent commands"] == "Execute additional commands while a sequence runs."
    )
    assert hints["Chain commands"] == "For example, gear down <b><u>and</u></b> lights on."
    d.combine_word.setText("then")
    assert "<b><u>then</u></b>" in d.chain_row.hint()
    assert d.result_config()["preferences"]["prefer_device"] == "keyboard"


def test_reset_this_page_puts_only_that_page_back(service, qapp):  # noqa: F811
    from dudecmd.store.config import DEFAULTS
    from dudecmd.ui.settings import SettingsDialog

    d = SettingsDialog(service, None, "Commands")
    d.pref_wait.setValue(4000)
    d.tap.setValue(120)
    d.concurrent.setChecked(False)
    d.ov_size.setValue(30)  # another page: left alone
    d.reset_page()
    c = d.result_config()
    assert c["preferences"]["wait_ms"] == DEFAULTS["preferences"]["wait_ms"]
    assert c["behavior"]["tap_ms"] == DEFAULTS["behavior"]["tap_ms"]
    assert c["behavior"]["concurrent"] is True and d.concurrent.isChecked()
    assert c["overlay"]["font_size"] == 30
    assert d.stack.currentIndex() == d.pages["Commands"]
    d.reject()


def test_export_button_writes_a_file_that_imports(service, qapp, tmp_path, monkeypatch):  # noqa: F811
    import json

    from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox

    from dudecmd.ui import sequence_chooser
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.sequences_tab import SequencesTab

    tab = SequencesTab(service, Bridge(service))
    for name, phrase in (("Alpha", "alpha mode"), ("Bravo", "bravo mode"), ("Charlie", "go c")):
        s = service.commands.add_sequence(name)
        s.phrases = [phrase]
        s.steps = [SequenceStep(ACTION_STEP, GEAR)]
    tab.refresh()

    seen = {}

    def fake_exec(dlg):
        seen["rows"] = dlg.list.count()
        dlg.search.setText("bravo")  # search narrows the list...
        assert sum(not dlg.list.item(i).isHidden() for i in range(dlg.list.count())) == 1
        dlg._set_all_off = [dlg.list.item(i) for i in range(dlg.list.count())]
        for it in dlg._set_all_off:
            it.setCheckState(sequence_chooser.Qt.CheckState.Unchecked)
        dlg._set_shown(True)  # ...and Select All only ticks what's showing
        return QDialog.DialogCode.Accepted

    out = tmp_path / "shared.sequences.json"
    monkeypatch.setattr(sequence_chooser.SequenceChooser, "exec", fake_exec)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    tab.export_btn.click()  # the real button, as a player would press it
    assert seen["rows"] == 3
    data = json.loads(out.read_text(encoding="utf-8"))
    assert [s["name"] for s in data["sequences"]] == ["Bravo"]
    assert "bind_choice" not in json.dumps(data)

    # Someone else imports it.
    for s in list(service.commands.sequences):
        service.commands.remove_sequence(s.id)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(out), ""))
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    tab.import_btn.click()
    assert [s.name for s in service.commands.sequences] == ["Bravo"]
    assert service.commands.sequences[0].phrases == ["bravo mode"]


def test_arrange_keeps_settings_open_and_saves_nothing_else(service, qapp):  # noqa: F811
    """Arrange steps aside (a draft of every change is kept for when Settings opens again)
    instead of saving and closing, so a problem on another page can't send you there."""
    from dudecmd.ui.settings import SettingsDialog

    service.config.setdefault("message_overlay", {})
    before = service.config["push_to_talk"].get("wake_grace_s")
    d = SettingsDialog(service, None, "Overlays")
    d.ensure_all()
    d.wake_grace.setValue(9)  # an unsaved change on another page
    d.ov_size.setValue(21)
    codes = []
    d.finished.connect(codes.append)
    d._arrange("overlay")
    assert codes == [SettingsDialog.ARRANGE]
    assert d.draft["push_to_talk"]["wake_grace_s"] == 9
    assert service.config["push_to_talk"].get("wake_grace_s") == before  # not saved yet
    assert service.config["overlay"]["font_size"] == 21  # the overlay shows its new look
    again = SettingsDialog(service, None, "Overlays", d.draft)
    again.ensure_all()
    assert again.wake_grace.value() == 9  # still there when Settings comes back


def test_open_buttons_step_aside_so_the_overlay_takes_clicks(service, qapp):  # noqa: F811
    """Settings is modal: an overlay opened while it's up can't be clicked. So the Open
    buttons close Settings (keeping a draft) and the main window opens the overlay."""
    from types import SimpleNamespace

    from PySide6.QtWidgets import QWidget

    from dudecmd.ui.settings import SettingsDialog

    host = QWidget()
    host.board = SimpleNamespace()
    d = SettingsDialog(service, host, "Overlays")
    d.ensure_all()
    codes = []
    d.finished.connect(codes.append)
    d._open_board()
    assert codes == [SettingsDialog.ARRANGE] and d.arrange_target == "open:board"
    assert d.draft is not None


def test_open_mic_history_can_last_this_session_or_always(qapp, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path))
    from dudecmd.service import VoiceService
    from dudecmd.store.config import load_config

    cfg = load_config()
    cfg["push_to_talk"]["open_mic_history"] = True
    cfg["push_to_talk"]["open_mic_history_keep"] = "session"
    assert VoiceService(cfg).config["push_to_talk"]["open_mic_history"] is False
    cfg["push_to_talk"]["open_mic_history"] = True
    cfg["push_to_talk"]["open_mic_history_keep"] = "always"
    assert VoiceService(cfg).config["push_to_talk"]["open_mic_history"] is True


def test_new_settings_survive_a_later_save_from_an_old_reference(tmp_path, monkeypatch):
    """Something holding the config from startup (a box's saved height) saving later
    mustn't undo settings applied since, like turning on Optical Character Recognition."""
    import copy

    from dudecmd.service import VoiceService
    from dudecmd.store.config import load_config, save_config

    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path))
    svc = VoiceService(load_config())
    held = svc.config
    new = copy.deepcopy(svc.config)
    new["screen"]["enabled"] = True
    svc.apply_config(new)
    save_config(held)  # the old reference saves, as a box grip would
    assert load_config()["screen"]["enabled"] is True


def test_abort_hotkey_warns_about_overlaps_straight_away(qapp, service):  # noqa: F811
    """Settings › General › Abort Hotkey: a key that's also push-to-talk, or bound in Star
    Citizen, is pointed out as soon as it's added."""
    from dudecmd.ui.settings import SettingsDialog

    d = SettingsDialog(service, None, "Voice")
    d.triggers.texts = lambda: ["capslock"]
    d.abort_keys.texts = lambda: ["capslock"]
    d._abort_overlaps()
    assert "push-to-talk" in d.abort_warn.text() and not d.abort_warn.isHidden()
    gear = next(a for a in service.index.actions if a.binds and a.binds[0].device == "keyboard")
    b = gear.binds[0]
    d.abort_keys.texts = lambda: ["+".join([*b.modifiers, b.input])]
    d._abort_overlaps()
    assert gear.label in d.abort_warn.text()
    d.abort_keys.texts = lambda: []
    d._abort_overlaps()
    assert d.abort_warn.isHidden()


def test_voice_page_links_to_the_abort_hotkey(qapp, service):  # noqa: F811
    from dudecmd.ui.settings import SettingsDialog
    from dudecmd.ui.widgets.settings_rows import LinkButton

    d = SettingsDialog(service, None, "Voice")
    d.ensure_all()
    row = next(r for r, _w in d._rows["Voice"] if r.name == "Abort hotkey")
    row.findChild(LinkButton).click()
    assert d.nav.currentRow() == d.pages["Hotkeys"]


def test_keybind_backups_page_lists_and_restores(service, qapp, tmp_path, monkeypatch):  # noqa: F811
    from pathlib import Path

    from dudecmd import system
    from dudecmd.binds.backups import Backups
    from dudecmd.importer.channel import ACTIONMAPS_REL
    from dudecmd.store.files import data_root
    from dudecmd.ui import settings as settings_mod
    from dudecmd.ui.settings import SettingsDialog

    channel = tmp_path / "LIVE"
    target = channel / ACTIONMAPS_REL
    target.parent.mkdir(parents=True)
    target.write_text("<ActionMaps>old</ActionMaps>", encoding="utf-8")
    service.config["active_channel"] = str(channel)
    b = Backups(data_root() / "bind-backups" / Path(channel).name)
    b.take(target, "Added 1 keybind")
    target.write_text("<ActionMaps>new</ActionMaps>", encoding="utf-8")
    monkeypatch.setattr(system, "game_running", lambda: False)
    monkeypatch.setattr(settings_mod, "confirm", lambda *a, **k: True)

    d = SettingsDialog(service, None, "General")
    d.ensure_all()
    assert d.backup_list.count() == 1 and "Original" in d.backup_list.item(0).text()
    assert d.reuse_keys.isChecked()
    d._restore_backup()
    assert target.read_text(encoding="utf-8") == "<ActionMaps>old</ActionMaps>"
    assert d.backup_list.count() == 2  # the one from just before restoring, and the original
    d.reuse_keys.setChecked(False)
    assert d.result_config()["binds"]["reuse_across_situations"] is False


def test_settings_opens_on_a_page_inside_a_page(service, qapp):  # noqa: F811
    from dudecmd.ui.settings import SettingsDialog

    d = SettingsDialog(service, None, "Contract Board")
    assert d.nav.currentRow() == d.pages["Overlays"]
    assert d.stack.currentWidget() is d.subs["Contract Board"]


def test_settings_save_as_you_go_and_close_keeps_them(service, qapp):  # noqa: F811
    """No Save or Cancel: a change saves a moment later, closing keeps it, and only what
    changed in Settings is written, so other changes made meanwhile stay."""
    from PySide6.QtWidgets import QPushButton

    from dudecmd.ui.settings import SettingsDialog

    d = SettingsDialog(service, None, "General")
    assert d.close_btn.text() == "Close" and not d.findChildren(QPushButton, "primary")
    was = service.config["updates"]["check_on_start"]
    d.check_updates.setChecked(not was)
    assert d._autosave.isActive()  # a short pause, so typing isn't saved a letter at a time
    service.config["ui"]["tours_done"] = ["start"]  # meanwhile, elsewhere in the app
    d.save_now()
    assert service.config["updates"]["check_on_start"] is (not was)
    assert service.config["ui"]["tours_done"] == ["start"]  # left alone
    # Something to fix holds Close once, on its page; Close again leaves it unsaved.
    d.ensure_all()
    d.hide_keys.set_texts(["f8"])
    d.mute_keys.add_text("f8")
    d.accept()
    assert d.current_page() == "Hotkeys" and d.hotkey_warn.isVisibleTo(d)
    assert "f8" not in service.config["behavior"]["mute_hotkeys"]
    assert d.result() != d.DialogCode.Accepted
    d.reject()  # Esc or the X: closes, like Close
    assert d.result() == d.DialogCode.Accepted
    d.deleteLater()
