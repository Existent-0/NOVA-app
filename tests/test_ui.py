"""Command sets, suggestions, trigger capture, test-mode pipeline, theme, and
the Commands tab (Qt, offscreen)."""

from __future__ import annotations

import os
import re
import threading

import numpy as np
import pytest
from test_voice import FakeEngine, FakeFeedback, index, make_pipeline, run_once  # noqa: F401

from dudecmd.matching.suggest import suggest
from dudecmd.pipeline import EXECUTE, ActivityLog, VoicePipeline
from dudecmd.store.commands import (
    SPECIFIC,
    STANDARD,
    TOTAL,
    Command,
    CommandSet,
    load_commands,
)
from dudecmd.triggers.capture import CaptureState

# -- suggestions -----------------------------------------------------------------------------


def test_curated_suggestions_follow_the_action():
    # Toggles get the plain name and "toggle <name>"; only real On/Off actions get on/off.
    assert suggest("v_power_toggle", "Toggle Power - All") == ["power", "toggle power"]
    assert suggest("v_power_toggle_shields", "Toggle Power - Shields")[0] == "shields"
    assert suggest("v_power_set_shields_on", "Set Shields Power On") == ["shields on"]
    assert suggest("v_toggle_landing_system", "Landing System (Toggle)")[0] == "landing gear"
    assert suggest("v_toggle_all_portlocks", "Port Lock Toggle All") == ["ports", "toggle ports"]
    assert suggest("v_open_all_doors", "Open All Doors") == ["open doors"]
    assert suggest("foip_pushtotalk", "VOIP Push To Talk") == []


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("Shields - Increase (Tap)", ["shields increase"]),
        ("Shields - Decrease (Tap)", ["shields decrease"]),
        ("Shields - Set to Max (Hold)", ["shields max"]),
        ("Open/Close Doors (Toggle)", ["doors", "toggle doors"]),
        ("Open All Doors", ["open doors"]),
        ("Strafe up (abs.)", ["strafe up"]),
        ("Toggle Fire Focused", ["fire focused", "toggle fire focused"]),
        ("Flight / Systems Ready", ["flight systems ready"]),
        ("Landing System (Deploy)", ["landing system deploy"]),
        ("E.S.P. - Toggle On / Off (Press)", ["esp", "toggle esp"]),
        ("Swap Yaw / Roll (Toggle)", ["swap yaw roll"]),
        ("Activate Mining Module (Slot 2)", ["activate mining module 2"]),
        ("Enable Head Tracking (Toggle)", ["head tracking", "toggle head tracking"]),
        ("Speed Limiter - Step Up (tap)", ["speed limiter up"]),
        ("[Experimental] VR - Toggle On / Off", ["vr", "toggle vr"]),
        ("Third Person View (Toggle)", ["third person view"]),
    ],
)
def test_label_suggestions(label, expected):
    assert suggest("unknown", label) == expected


def test_long_labels_are_shortened_or_skipped():
    assert suggest("x", "Mining Laser Module Slot Two Activate Power") == []
    # Too long as a whole: the last part of the label is used.
    assert suggest("x", "Weapon Presets - Set Quantum Snares / Pulse (long range)") == [
        "quantum snares pulse"
    ]
    for s in suggest("x", "Cycle Lock - Hostiles - Reset to Closest"):
        assert len(s.split()) <= 4


# -- command sets ------------------------------------------------------------------------------


def test_command_set_name_mode_roundtrip(tmp_path):
    from dudecmd.store.commands import save_commands

    cs = CommandSet(name="Combat", mode=TOTAL)
    c = cs.add("a/b", ["shields up"])
    assert cs.add("a/b") is c  # one command per action
    assert cs.for_action("a/b") is c
    path = tmp_path / "combat.dudecmd.json"
    save_commands(cs, path)
    back = load_commands(path)
    assert (back.name, back.mode) == ("Combat", TOTAL)
    assert back.commands[0].phrases == ["shields up"]
    back.remove(c.id)
    assert back.commands == []


def test_sets_default_to_standard():
    cs = CommandSet.from_json({"commands": [{"id": "c_01", "action_id": "a/b", "phrases": []}]})
    assert cs.mode == STANDARD and cs.name == "My Commands"
    assert CommandSet.from_json({"mode": "bogus"}).mode == STANDARD
    assert CommandSet().mode == STANDARD


def test_active_set_path(tmp_path, monkeypatch):
    from dudecmd.store.commands import active_set_path

    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path))
    assert active_set_path({"command_set": None}) == tmp_path / "commands.json"
    assert active_set_path({"command_set": str(tmp_path / "x.json")}) == tmp_path / "x.json"


# -- push-to-talk capture -------------------------------------------------------------------------


def _capture(events):
    from dudecmd.input.keymap import lookup

    got = []
    st = CaptureState(got.append)
    for kind, name, down in events:
        if kind == "key":
            info = lookup(name)
            st.key(info.scan, info.extended, down)
        else:
            st.mouse(name, down)
    return got


def test_capture_plain_key_and_modifier_combo():
    assert _capture([("key", "capslock", True)]) == ["capslock"]
    assert _capture([("key", "lalt", True), ("key", "v", True)]) == ["lalt+v"]


def test_capture_modifier_alone_and_escape():
    assert _capture([("key", "rctrl", True), ("key", "rctrl", False)]) == ["rctrl"]
    assert _capture([("key", "escape", True)]) == [None]


def test_capture_mouse_buttons():
    assert _capture([("mouse", 1, True), ("mouse", 4, True)]) == ["mouse4"]  # left click ignored
    assert _capture([("key", "lshift", True), ("mouse", 5, True)]) == ["lshift+mouse5"]
    assert _capture([("key", "f9", True), ("key", "f10", True)]) == ["f9"]  # first one wins


def test_trigger_conflicts(index):  # noqa: F811
    from dudecmd.pipeline import voice_binds
    from dudecmd.service import trigger_conflicts

    action = next(a for a in index.actions if voice_binds(a))
    b = voice_binds(action)[0]
    hits = trigger_conflicts("+".join([*b.modifiers, b.input]), index)
    assert action.label in hits
    assert trigger_conflicts("scrolllock", index) == []


# -- pipeline: test mode, mute, trace, probe ----------------------------------------------


def _gear_set():
    return CommandSet([Command("c_01", "ship_general/v_toggle_gear", ["landing gear"])])


def test_test_mode_sends_nothing_but_keeps_timing(index, tmp_path):  # noqa: F811
    cs = _gear_set()
    p, sender, fb = make_pipeline(index, "landing gear", cs, tmp_path)
    p.dry_run = True
    assert run_once(p).kind == EXECUTE
    assert sender.events == []
    e = p.activity.entries[-1]
    assert e.ok and e.dry and e.outcome.startswith("would have sent")
    assert [w for _, w in e.trace] == ["Left Alt down", "G down", "G up", "Left Alt up"]
    assert cs.commands[0].uses == 0  # test runs don't count toward the vocabulary order
    assert fb.played == ["confirmed"]


def test_real_run_records_trace_and_timing(index, tmp_path):  # noqa: F811
    p, sender, _ = make_pipeline(index, "landing gear", _gear_set(), tmp_path)
    t0 = __import__("time").perf_counter()
    d = p.process(np.zeros(16000, np.float32), t0)
    p.run_job(p._exec_q.get_nowait())
    e = p.activity.entries[-1]
    assert d.kind == EXECUTE and not e.dry
    assert e.recognized_ms is not None and e.latency_ms is not None
    assert e.latency_ms >= e.recognized_ms
    times = [t for t, _ in e.trace]
    assert times == sorted(times) and len(times) == 4
    assert e.decode_ms == 5.0 and e.clip_s == 1.0


def test_muted_pipeline_ignores_push_to_talk(index, tmp_path):  # noqa: F811
    p, _, _ = make_pipeline(index, "landing gear", _gear_set(), tmp_path)
    p.muted = True
    p.recording_finished(np.zeros(16000, np.float32), 0.0)
    assert p._recog_q.empty()


def test_probe_matches_without_executing(index, tmp_path):  # noqa: F811
    p, sender, fb = make_pipeline(index, "landing gear", _gear_set(), tmp_path)
    p.start()
    got = threading.Event()
    result = {}

    def cb(t, m):
        result["t"], result["m"] = t, m
        got.set()

    p.probe(np.zeros(16000, np.float32), cb)
    assert got.wait(5)
    p.stop()
    assert result["m"].accepted and result["m"].command_id == "c_01"
    assert sender.events == [] and fb.played == [] and not p.activity.entries


def test_set_index_swaps_actions(index, tmp_path):  # noqa: F811
    from dudecmd.service import empty_index

    p, _, _ = make_pipeline(index, "landing gear", _gear_set(), tmp_path)
    p.set_index(empty_index())
    assert p.actions == {}
    assert run_once(p).note.startswith("Missing action")


def test_timeline_rows(index, tmp_path):  # noqa: F811
    from dudecmd.ui.test_tab import timeline

    p, _, _ = make_pipeline(index, "landing gear", _gear_set(), tmp_path)
    p.dry_run = True
    p.process(np.zeros(16000, np.float32), 0.0)
    p.run_job(p._exec_q.get_nowait())
    rows = timeline(p.activity.entries[-1])
    text = " | ".join(w for _, w in rows)
    assert "Heard “landing gear”" in text and "Matched" in text
    assert "G down  (not sent to the game)" in text


# -- theme ---------------------------------------------------------------------------------------


def test_theme_loads_and_fills_every_placeholder():
    from dudecmd.ui.theme import load_theme

    t = load_theme("nova")
    assert t.folder is not None and t.palette["accent"] == "#7B4AD6"
    css = t.stylesheet()
    assert not re.search(r"\{(?!\s)[a-z_]+\}", css), "unfilled placeholder"


def test_unknown_theme_falls_back():
    from dudecmd.ui.theme import load_theme

    assert load_theme("does-not-exist").palette["background"] == "#0E0C14"


@pytest.mark.parametrize(
    ("fg", "bg"),
    [
        ("text", "background"),
        ("text", "surface"),
        ("text", "raised"),
        ("muted", "surface"),
        ("muted", "raised"),
        ("text", "accent"),
        ("accent_light", "surface"),
        ("success", "surface"),
        ("warning", "surface"),
        ("error", "surface"),
    ],
)
def test_palette_meets_wcag_aa(fg, bg):
    from dudecmd.ui.theme import contrast_ratio, load_theme

    p = load_theme("nova").palette
    assert contrast_ratio(p[fg], p[bg]) >= 4.5


# -- service and Commands tab (Qt offscreen) -----------------------------------------------


@pytest.fixture
def service(index, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    from dudecmd.matching.matcher import Matcher
    from dudecmd.service import VoiceService
    from dudecmd.store.config import load_config

    s = VoiceService(load_config())
    s.set_index(index)
    s.matcher = Matcher()
    s.pipeline = VoicePipeline(
        engine=FakeEngine("landing gear"),
        matcher=s.matcher,
        commands=s.commands,
        index=index,
        sender=__import__("dudecmd.pipeline", fromlist=["NullSender"]).NullSender(),
        guard=None,
        feedback=FakeFeedback(),
        activity=ActivityLog(None),
    )
    return s


def test_service_save_copy_keeps_current_file(service, tmp_path):
    service.commands.add("ship_general/v_toggle_gear", ["landing gear"])
    service.commands_changed()
    current = service.commands_path
    backup = tmp_path / "backup.dudecmd.json"
    service.save_copy(backup)
    assert service.commands_path == current
    assert load_commands(backup).commands[0].phrases == ["landing gear"]


def test_service_save_as_and_open(service, tmp_path):
    service.commands.add("ship_general/v_toggle_gear", ["landing gear"])
    service.commands_changed()
    assert load_commands(service.commands_path).commands[0].phrases == ["landing gear"]
    copy_path = tmp_path / "backup.dudecmd.json"
    service.save_as(copy_path)
    assert service.commands_path == copy_path and copy_path.is_file()
    assert service.config["command_set"] == str(copy_path)
    service.commands.add("other/action", ["other"])
    service.commands_changed()
    service.open_set(tmp_path / "home" / "commands.json")
    assert [c.action_id for c in service.commands.commands] == ["ship_general/v_toggle_gear"]
    assert service.pipeline.matcher.match("landing gear").accepted


@pytest.fixture
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_commands_tab_specific_and_total(service, qapp):
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.commands_tab import CommandsTab

    tab = CommandsTab(service, Bridge(service))
    actions = service.index.actions
    n = len(actions)
    # Standard (default): every action with a bind.
    assert service.commands.mode == STANDARD
    bound = [a for a in actions if a.status != "unbound"]
    assert tab.count_label.text() == f"{len(bound)} of {len(bound)}"
    tab.mode_pick.setCurrentIndex(tab.mode_pick.findData(SPECIFIC))
    assert "added any commands yet" in tab.empty.text()
    service.commands.add("ship_general/v_toggle_gear")
    tab.reload()
    assert tab.count_label.text() == "1 of 1"
    tab.mode_pick.setCurrentIndex(tab.mode_pick.findData(TOTAL))
    assert service.commands.mode == TOTAL
    assert tab.count_label.text() == f"{n} of {n}"
    tab.filters.set_current("bound")
    assert tab.count_label.text() == f"{len(bound)} of {n}"
    tab.filters.set_current("unbound")
    assert tab.count_label.text() == f"{n - len(bound)} of {n}"
    tab.filters.set_current("no_phrases")
    assert tab.count_label.text() == f"{n} of {n}"
    tab.filters.set_current("has_phrases")
    assert tab.count_label.text() == f"0 of {n}"
    assert service.config["ui"]["filter"] == "has_phrases"
    tab.filters.set_current("all")
    # Back to Specific drops commands that never got a phrase.
    tab.mode_pick.setCurrentIndex(tab.mode_pick.findData(SPECIFIC))
    assert service.commands.commands == []


def test_adding_a_phrase_keeps_the_action_list_in_place(service, qapp):
    """Saving a phrase updates the row in place: no rebuild, so no jump in the list."""
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.commands_tab import ID_ROLE, CommandsTab

    tab = CommandsTab(service, Bridge(service))
    tab.resize(1200, 300)
    tab.show()
    qapp.processEvents()
    rows = []
    it = tab.actions.topLevelItem(0)
    while it is not None:
        if it.data(0, ID_ROLE):
            rows.append(it)
        it = tab.actions.itemBelow(it)
    row = rows[len(rows) // 2]
    tab.actions.setCurrentItem(row)
    bar = tab.actions.verticalScrollBar()
    bar.setValue(bar.maximum() // 2)
    before = bar.value()
    rebuilt = []
    tab.actions.itemSelectionChanged.connect(lambda: rebuilt.append(1))
    tab.editor.add_phrase("zap the thing")
    qapp.processEvents()
    assert tab.actions.currentItem() is row  # same item: the list wasn't rebuilt
    assert row.text(3) == "zap the thing" and not rebuilt  # the phrases themselves
    assert bar.value() == before
    tab.close()


def test_joystick_only_actions_need_a_key(service, qapp):
    """A bind voice can't press (joystick, gamepad, axis) isn't Ready."""
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.commands_tab import ID_ROLE, CommandsTab

    tab = CommandsTab(service, Bridge(service))
    tab.mode_pick.setCurrentIndex(tab.mode_pick.findData(TOTAL))
    status = {}
    it = tab.actions.topLevelItem(0)
    while it is not None:
        if it.data(0, ID_ROLE):
            status[it.data(0, ID_ROLE)] = it.text(2)
        it = tab.actions.itemBelow(it)
    stick = [a.id for a in service.index.actions if a.status == "joystick_only"]
    ready = [a.id for a in service.index.actions if a.status == "ready"]
    assert stick and ready
    assert all(status[a].endswith("Needs Key") for a in stick)
    assert all(status[a].endswith("Ready") for a in ready)
    tab.editor.show_action(stick[0])
    assert "Needs Key" in tab.editor.status.text() and "keyboard bind" in tab.editor.status.text()


def test_action_columns_hide_and_every_divider_drags(service, qapp):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.commands_tab import CommandsTab

    tab = CommandsTab(service, Bridge(service))
    tab.resize(1600, 500)  # room to drag on any font (Linux fonts run wider)
    tab.show()
    qapp.processEvents()
    h = tab.actions.header()
    # Hide Status from the menu: it's gone, and remembered by name.
    names = [a.text() for a in tab.columns_btn.actions_.values()]
    assert names == ["Binds", "Commands", "Status"]  # in the order they show
    tab.columns_btn.actions_[2].setChecked(False)
    assert h.isSectionHidden(2) and service.config["ui"]["hidden_columns"] == ["Status"]
    again = CommandsTab(service, Bridge(service))
    assert again.actions.header().isSectionHidden(2)
    tab.columns_btn.actions_[2].setChecked(True)
    assert not h.isSectionHidden(2) and service.config["ui"]["hidden_columns"] == []

    # Every divider stays under the mouse, and only its two neighbors change.
    def mouse(kind, x):
        btn = Qt.MouseButton.LeftButton
        buttons = Qt.MouseButton.NoButton if kind == QMouseEvent.Type.MouseButtonRelease else btn
        return QMouseEvent(kind, QPointF(x, 10), QPointF(x, 10), btn, buttons,
                           Qt.KeyboardModifier.NoModifier)  # fmt: skip

    def edges():
        return [h.sectionViewportPosition(c) + h.sectionSize(c) for c in range(4)]

    def drag(col, dx):
        x = edges()[col]
        assert h.divider_at(x) == col
        h.mousePressEvent(mouse(QMouseEvent.Type.MouseButtonPress, x))
        h.mouseMoveEvent(mouse(QMouseEvent.Type.MouseMove, x + dx))
        h.mouseReleaseEvent(mouse(QMouseEvent.Type.MouseButtonRelease, x + dx))
        qapp.processEvents()

    assert h.divider_at(edges()[0] + 30) == -1
    for col in (0, 1, 3):  # shown as Action, Binds, Commands, Status
        for dx in (-25, 25):
            before = edges()
            drag(col, dx)
            after = edges()
            assert after[col] == before[col] + dx, (col, dx)
            assert [e for i, e in enumerate(after) if i != col] == [
                e for i, e in enumerate(before) if i != col
            ], (col, dx)
    tab.close()
    again.close()


def test_a_dock_slides_open_smoothly_from_its_strip(service, qapp):
    """It grows from the strip the whole way, instead of jumping to the width its
    contents need, waiting, then finishing."""
    import time

    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.sequences_tab import SequencesTab

    tab = SequencesTab(service, Bridge(service))
    tab.resize(1300, 700)
    tab.show()
    qapp.processEvents()
    tab.split.slide_ms = 0
    tab.dock.set_shown(False)
    qapp.processEvents()
    tab.split.slide_ms = 200
    tab.dock.set_shown(True)
    widths, t0 = [], time.monotonic()
    while time.monotonic() - t0 < 0.35:
        qapp.processEvents()
        widths.append(tab.split.sizes()[1])
    final = widths[-1]
    assert final > 400
    assert widths[0] < final * 0.4  # no jump at the start
    assert widths == sorted(widths)  # and it only ever grows
    assert tab.dock.minimumWidth() == 0  # back to what its contents need
    tab.close()


def _drag_gap(qapp, sp, gap, dx, steps=6):
    """Drag splitter handle `gap` sideways by dx pixels with real mouse events."""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    h = sp.handle(gap)
    origin = QPointF(h.mapToGlobal(h.rect().center()))

    def send(kind, x, buttons):
        # Like a real mouse: a fixed point on screen, wherever the handle has moved to.
        glob = QPointF(origin.x() + x, origin.y())
        local = QPointF(h.mapFromGlobal(glob.toPoint()))
        e = QMouseEvent(
            kind, local, glob, Qt.MouseButton.LeftButton, buttons, Qt.KeyboardModifier.NoModifier
        )
        QApplication.sendEvent(h, e)
        qapp.processEvents()

    held = Qt.MouseButton.LeftButton
    send(QEvent.Type.MouseButtonPress, 0, held)
    for k in range(1, steps + 1):
        send(QEvent.Type.MouseMove, dx * k / steps, held)
    send(QEvent.Type.MouseButtonRelease, dx, Qt.MouseButton.NoButton)


def test_a_dock_jumps_open_with_reduce_motion(service, qapp):
    """Reduce Motion: docks open and close at once, like every other movement."""
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.sequences_tab import SequencesTab
    from dudecmd.ui.widgets.common import MOTION

    tab = SequencesTab(service, Bridge(service))
    tab.resize(1300, 700)
    tab.show()
    qapp.processEvents()
    tab.split.slide_ms = 0
    tab.dock.set_shown(False)
    qapp.processEvents()
    tab.split.slide_ms = 200
    MOTION["reduced"] = True
    try:
        tab.dock.set_shown(True)
        qapp.processEvents()
        assert tab.split.sizes()[1] > 400  # already all the way open
    finally:
        MOTION["reduced"] = False
        tab.close()


def test_sequence_panels_stop_at_their_narrowest_and_dock_by_arrow(service, qapp):
    """Dragging stops a panel at its narrowest, however far you push; only its arrow docks
    it. Dragging away from a strip brings the panel back. One panel always stays open."""
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.sequences_tab import SequencesTab
    from dudecmd.ui.widgets.dock import VerticalTab

    tab = SequencesTab(service, Bridge(service))
    tab.split.slide_ms = 0
    tab.resize(1300, 700)
    tab.show()
    qapp.processEvents()
    sp = tab.split
    need = tab.dock.minimumSizeHint().width()
    # Pushed far past its narrowest: it stops there and stays open.
    _drag_gap(qapp, sp, 1, sp.sizes()[1] + 300)
    assert tab.dock.shown and sp.sizes()[1] == need
    # Its arrow docks it.
    tab.dock.hide_btn.click()
    qapp.processEvents()
    assert not tab.dock.shown and sp.sizes()[1] == VerticalTab.WIDTH
    assert service.config["ui"]["sequence_editor_hidden"] is True
    # The list is the last open panel now: it can't be hidden, by arrow or by drag.
    assert not tab.list_dock.hide_btn.isVisible()
    _drag_gap(qapp, sp, 1, -sp.width())
    assert tab.list_dock.shown
    # Drag away from the strip: the editor comes back out.
    _drag_gap(qapp, sp, 1, -120)
    assert tab.dock.shown and sp.sizes()[1] >= need
    assert service.config["ui"]["sequence_editor_hidden"] is False
    # The strip still works by clicking, too.
    tab.list_dock.set_shown(False)
    qapp.processEvents()
    assert not tab.list_dock.shown and sp.sizes()[0] == VerticalTab.WIDTH
    tab.list_dock.tab.click()
    qapp.processEvents()
    assert tab.list_dock.shown and sp.sizes()[0] > 200
    tab.close()


def test_typing_a_number_keeps_you_in_the_box(service, qapp):
    """Typing 2000 into any of a step's number boxes ends with 2000 there and the cursor
    still in it: the editor never hides the box mid-way, so it can't send you to the next
    one, and the hold time doesn't switch to seconds while you type."""
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QAbstractSpinBox, QApplication

    from dudecmd.store.commands import CLICK_STEP, SLIDE_STEP, WAIT_STEP, SequenceStep
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.sequences_tab import SequencesTab

    tab = SequencesTab(service, Bridge(service))
    tab.resize(1300, 800)
    tab.show()
    seq = service.commands.add_sequence("Typing")
    seq.steps = [
        SequenceStep(action_id="ship_general/v_toggle_gear"),
        SequenceStep(type=WAIT_STEP, wait_ms=100),
        SequenceStep(type=CLICK_STEP, x=10, y=10),
        SequenceStep(type=SLIDE_STEP, x=10, y=10, x2=20, y2=20),
    ]
    service.commands_changed()
    ed = tab.editor
    ed.show_sequence(seq)
    typed = 0
    for row in range(len(seq.steps)):
        ed.steps.setCurrentRow(row)
        qapp.processEvents()
        boxes = [b for b in ed.findChildren(QAbstractSpinBox) if b.isVisible()]
        for box in boxes:
            box.setFocus()
            box.lineEdit().selectAll()
            QTest.keyClicks(box.lineEdit(), "2000")
            qapp.processEvents()
            assert QApplication.focusWidget() in (box, box.lineEdit()), (row, box.suffix())
            assert "2000" in box.lineEdit().text(), (row, box.lineEdit().text())
            typed += 1
    assert typed >= 8  # hold and pause, wait, pause and X Y, pause and two X Y
    assert seq.steps[0].hold_ms == 2000
    assert seq.steps[2].delay_after_ms == 2000 and seq.steps[1].wait_ms == 2000
    tab.close()


def test_a_closing_panel_glides_instead_of_jumping(service, qapp):
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.sequences_tab import SequencesTab
    from dudecmd.ui.widgets.dock import VerticalTab

    tab = SequencesTab(service, Bridge(service))
    tab.resize(1300, 700)
    tab.show()
    qapp.processEvents()
    sp = tab.split
    before = sp.sizes()[1]
    tab.dock.set_shown(False)
    _wait(qapp, sp.slide_ms // 2)
    mid = sp.sizes()[1]
    assert VerticalTab.WIDTH < mid < before  # part way, with the panel still showing
    assert tab.dock.panel.isVisible() and not tab.dock.tab.isVisible()
    _wait(qapp, sp.slide_ms + 150)
    assert sp.sizes()[1] == VerticalTab.WIDTH and tab.dock.tab.isVisible()
    tab.close()


def test_discord_tip_shows_the_push_to_talk_key(service, qapp):
    from dudecmd.ui.settings import SettingsDialog

    d = SettingsDialog(service)
    tip = d.discord_tip
    for _ in d.triggers.texts():  # start with no push-to-talk key
        d.triggers.list.setCurrentRow(0)
        d.triggers.remove()
    assert not tip.key.isVisible() and "your push-to-talk key" in tip.accessibleDescription()
    d.triggers.add_text("capslock")
    assert d._talk_keys() == ["Caps Lock"] and tip.key.text == "Caps Lock"
    assert "press Caps Lock" in tip.accessibleDescription()
    d.reject()


def test_filter_chips_are_exclusive_and_movable(qapp):
    from dudecmd.ui.widgets.chips import ChipBar

    bar = ChipBar([("all", "All"), ("a", "A"), ("b", "B")], order=["b", "all"])
    assert bar.order() == ["b", "all", "a"]  # saved order first, new chips after
    bar.resize(400, 30)
    bar.show()
    qapp.processEvents()
    moved = []
    bar.reordered.connect(moved.append)
    bar.move_chip("a", 0)
    assert bar.order() == ["a", "b", "all"] and moved == [["a", "b", "all"]]
    bar.set_current("b")
    assert bar.current() == "b" and not bar.chips["all"].isChecked()
    bar.close()


def test_editor_adds_phrases_and_blocks_duplicates(service, qapp):
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.commands_tab import CommandEditor

    service.commands.add("ship_general/v_toggle_gear", ["landing gear"])
    other = next(a for a in service.index.actions if a.id != "ship_general/v_toggle_gear")
    ed = CommandEditor(service, Bridge(service))
    ed.show_action(other.id)
    ed.add_phrase("  landing   gear ")
    assert "already used" in ed.feedback.text()
    assert service.commands.for_action(other.id).phrases == []
    ed.add_phrase("power on")
    saved = load_commands(service.commands_path)
    assert next(c for c in saved.commands if c.action_id == other.id).phrases == ["power on"]
    assert service.pipeline.matcher.match("power on").accepted


def test_editor_offers_a_keybind_only_without_a_keyboard_bind(service, qapp):
    from dudecmd.binds.combo import Combo
    from dudecmd.binds.writer import Change
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.commands_tab import CommandEditor

    ed = CommandEditor(service, Bridge(service))
    ed.show()
    has = lambda a: any(Combo.from_bind(b) for b in a.binds)  # noqa: E731
    bound = next(a for a in service.index.actions if has(a))
    unbound = next(a for a in service.index.actions if not has(a))
    ed.show_action(bound.id)
    assert ed.suggest_card.isHidden()
    ed.show_action(unbound.id)
    assert not ed.suggest_card.isHidden() and not ed.suggest_btn.isHidden()
    assert ed.suggest_btn.objectName() != "primary"  # the panel's own buttons come first
    service.config["pending_binds"] = {
        "changes": [Change(unbound.action_map, unbound.name, Combo.parse("rctrl+k")).to_json()],
        "summary": "x",
    }
    ed.show_action(unbound.id)
    assert ed.suggest_btn.isHidden() and "closes" in ed.suggest_text.text()


# -- where command sets live -----------------------------------------------------------


def test_old_command_sets_are_copied_to_documents(tmp_path, monkeypatch):
    import json

    from dudecmd.store import commands as cmds

    monkeypatch.delenv("DUDECMD_HOME", raising=False)
    old, new = tmp_path / "appdata", tmp_path / "docs" / "NOVA"
    (old / "sets").mkdir(parents=True)
    monkeypatch.setattr(cmds, "data_root", lambda: old)
    monkeypatch.setattr(cmds, "user_files_root", lambda: new)
    one = {
        "schema": 1,
        "name": "My commands",
        "commands": [{"id": "c_01", "action_id": "x", "phrases": ["go"]}],
    }
    (old / "commands.json").write_text(json.dumps(one))
    (old / "sets" / "Mining.dudecmd.json").write_text(json.dumps(one))
    config = {"command_set": str(old / "sets" / "Mining.dudecmd.json")}
    copied = cmds.migrate_user_files(config)
    assert sorted(copied) == ["Mining.json", "My commands.json"]
    assert (old / "commands.json").is_file()  # copied, not moved
    assert config["command_set"] == str(new / "Mining.json")
    assert cmds.commands_path() == new / "My commands.json"
    assert cmds.migrate_user_files(config) == []  # never overwrites


def test_empty_old_default_set_is_not_copied(tmp_path, monkeypatch):
    from dudecmd.store import commands as cmds

    monkeypatch.delenv("DUDECMD_HOME", raising=False)
    old, new = tmp_path / "appdata", tmp_path / "docs"
    old.mkdir()
    monkeypatch.setattr(cmds, "data_root", lambda: old)
    monkeypatch.setattr(cmds, "user_files_root", lambda: new)
    (old / "commands.json").write_text('{"schema": 1, "commands": [], "sequences": []}')
    assert cmds.migrate_user_files({}) == []


def test_open_mic_listens_while_dude_command_is_in_front(service, monkeypatch):
    import dudecmd.service as svc

    monkeypatch.setattr(svc, "is_game_focused", lambda: False)
    service.config["push_to_talk"]["open_mic"] = True
    service.mic = type(
        "Mic", (), {"buffer": type("B", (), {"listener": None, "recording": False})()}
    )()
    service.set_open_mic()
    service.ui_focused = False
    assert "isn't the active window" in service.open_mic_status()
    service.ui_focused = True
    assert service.open_mic_status().startswith("Listening")
    service.set_muted(True)
    assert "muted" in service.open_mic_status()


def test_settings_ok_closes_without_push_to_talk(service, qapp):
    from dudecmd.ui.settings import SettingsDialog

    service.config["push_to_talk"]["triggers"] = []
    d = SettingsDialog(service)
    d.accept()
    assert d.result() == SettingsDialog.DialogCode.Accepted


def test_settings_pages_and_random_samples(service, qapp, monkeypatch):
    from dudecmd.feedback.player import FeedbackPlayer
    from dudecmd.ui.settings import SettingsDialog

    d = SettingsDialog(service)
    names = [d.nav.item(i).text() for i in range(d.nav.count())]
    assert names == [
        "General",
        "Hotkeys",
        "Voice",
        "Sound",
        "Commands",
        "Overlays",
        "Macro Pad",
        "Head Tracking",
        "Accessibility",
    ]
    # Older page names still open the page that has those settings now.
    assert d.pages["Dictation"] == d.pages["Voice"] and d.pages["Keybinds"] == 0
    assert d.nav.currentRow() == 0
    played = []
    monkeypatch.setattr(FeedbackPlayer, "play_file", lambda self, path: played.append(path))
    d.pack.set_current("Cockpit")
    for _ in range(40):
        d._sample("confirmed")
    assert len(set(played)) > 1  # different lines get picked
    assert all(a != b for a, b in zip(played, played[1:], strict=False))  # no repeats
    assert "line" in d.sample_info.text()
    d.reject()


def test_splash_steps_and_fades_out(qapp):
    from PySide6.QtCore import QEventLoop, QTimer

    from dudecmd.ui.splash import Splash
    from dudecmd.ui.theme import load_theme

    s = Splash(load_theme("nova"), "1.0", steps=3)
    s.start()
    s.advance("Reading your keybinds…")
    assert s.step == 1 and s.message == "Reading your keybinds…"
    assert not s.grab().isNull()
    done = s.finish()
    loop = QEventLoop()
    done.finished.connect(loop.quit)
    QTimer.singleShot(10_000, loop.quit)  # a busy PC takes longer than the fade's own 0.4 s
    loop.exec()
    assert not s.isVisible()


def test_main_window_update_banner_and_about(service, qapp, monkeypatch):
    from dudecmd.ui.about import DISCLAIMER, AboutDialog
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow
    from dudecmd.ui.theme import load_theme
    from dudecmd.update import client
    from dudecmd.update.client import Offer

    w = MainWindow(service, Bridge(service), load_theme("nova"))
    banner = w.update_banner
    assert not banner.isVisibleTo(w)
    offer = Offer(
        "9.9.9",
        "0.8.0",
        "https://example.invalid/notes",
        {"components": {"app": {"size": 4_800_000}}},
        ["app"],
    )
    monkeypatch.setattr(client, "check", lambda: offer)
    import dudecmd.ui.update_banner as ub

    monkeypatch.setattr(ub, "run_in_thread", lambda fn, done: done(fn(), None))
    banner.check()
    assert banner.isVisibleTo(w) and "9.9.9" in banner.text.text()
    from dudecmd import system

    if system.IN_PLACE_UPDATES:
        assert "4.8 MB" in banner.text.text()
        assert banner.buttons["update"].isVisibleTo(w)
    else:  # Linux: no in-place update, a link to the new version instead
        assert banner.buttons["installer"].isVisibleTo(w)
        assert not banner.buttons["update"].isVisibleTo(w)
    assert not banner.buttons["restart"].isVisibleTo(w)
    banner._skip()
    assert service.config["updates"]["skipped"] == "9.9.9" and not banner.isVisibleTo(w)
    banner.check()  # a skipped version stays quiet on the start-up check
    assert not banner.isVisibleTo(w)
    said = []
    banner.check(silent=False, report=said.append)
    assert said == ["Version 9.9.9 is available."]
    assert "Cloud Imperium" in DISCLAIMER
    about = AboutDialog(w)
    about.copy_code.click()
    from PySide6.QtGui import QGuiApplication

    from dudecmd import REFERRAL_CODE

    assert QGuiApplication.clipboard().text() == REFERRAL_CODE == "STAR-KPRV-4SN6"
    about.reject()
    w.close()


def test_settings_can_update_from_check_to_restart(service, qapp, monkeypatch, tmp_path):
    """Check Now found an update, but there was no way to get it without closing Settings."""
    import dudecmd.ui.update_banner as ub
    from dudecmd import system
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow
    from dudecmd.ui.settings import SettingsDialog
    from dudecmd.ui.theme import load_theme
    from dudecmd.update import client
    from dudecmd.update.client import Offer

    monkeypatch.setattr(system, "IN_PLACE_UPDATES", True)
    monkeypatch.setattr(client, "install_root", lambda: tmp_path)
    monkeypatch.setattr(client, "rollback_version", lambda: None)
    w = MainWindow(service, Bridge(service), load_theme("nova"))
    d = SettingsDialog(service, w)
    d.ensure_all()
    button, banner = d.update_button, w.update_banner
    jobs = []
    monkeypatch.setattr(ub, "run_in_thread", lambda fn, done: jobs.append((fn, done)))

    def finish():
        fn, done = jobs.pop()
        done(*_call(fn))

    monkeypatch.setattr(client, "check", lambda: None)
    button.click()
    finish()
    assert button.text() == "Check Now" and "latest version" in d.update_info.text()

    offer = Offer("9.9.9", "0.8.0", "", {"components": {"app": {"size": 4_800_000}}}, ["app"])
    monkeypatch.setattr(client, "check", lambda: offer)
    button.click()
    finish()
    assert button.text() == "Update" and "9.9.9 is available" in d.update_info.text()

    def broken(*_a, **_k):
        raise client.UpdateError("No network.")

    monkeypatch.setattr(client, "download", broken)
    button.click()
    finish()
    assert button.text() == "Try Again" and "No network." in d.update_info.text()

    monkeypatch.setattr(client, "download", lambda *a, **k: tmp_path / "staged")
    button.click()
    banner._progress(430)
    assert button.text() == "Cancel" and "43%" in d.update_info.text()
    button.click()
    assert banner._cancel
    finish()
    assert button.text() == "Restart Now" and "ready" in d.update_info.text()
    banner.check()  # the regular check, hours later, doesn't undo that
    finish()
    assert button.text() == "Restart Now"
    later = SettingsDialog(service, w)  # opened again: still the next step
    later.ensure_all()
    assert later.update_button.text() == "Restart Now"
    later.reject()

    ran = []
    monkeypatch.setattr(client, "prepare", lambda *a, **k: tmp_path / "pending.json")
    monkeypatch.setattr(client, "launch_updater", lambda *a: ran.append("updater"))
    monkeypatch.setattr(w, "quit_app", lambda: ran.append("quit"))
    button.click()
    assert ran == ["updater", "quit"]
    w.close()


def test_settings_update_switch_and_wizard_question(service, qapp):
    from dudecmd.ui.settings import SettingsDialog
    from dudecmd.ui.wizard import SetupWizard

    d = SettingsDialog(service)
    assert d.check_updates.isChecked()
    d.check_updates.setChecked(False)
    assert d.result_config()["updates"]["check_on_start"] is False
    d._check_now()  # run from source: explains instead of checking
    assert "installed app" in d.update_info.text()
    d.reject()  # Esc or the X: closing keeps what's there
    assert service.config["updates"]["check_on_start"] is False
    wiz = SetupWizard(service)
    assert not wiz.set_page.updates.isChecked()
    wiz.set_page.updates.setChecked(True)
    wiz.accept()
    assert service.config["updates"]["check_on_start"] is True


def test_loading_a_set_lists_unbound_actions(service):
    from dudecmd.importer.model import STATUS_READY
    from dudecmd.store.commands import Command, CommandSet

    ready = next(a for a in service.index.actions if a.status == STATUS_READY)
    unbound = next(a for a in service.index.actions if a.status != STATUS_READY)
    service.use_set(
        CommandSet(
            [
                Command("c_01", ready.id, ["one"]),
                Command("c_02", unbound.id, ["two"]),
                Command("c_03", "nope/not_a_thing", ["three"]),
            ]
        ),
        service.commands_path,
    )
    missing = service.unusable_commands()
    assert unbound.label in missing and ready.label not in missing
    assert any("not in this game version" in m for m in missing)


def test_migrate_from_the_old_name(tmp_path):
    import json

    from dudecmd.store.files import migrate_old_name

    appdata, docs = tmp_path / "AppData", tmp_path / "Documents"
    (appdata / "DudeCommand" / "logs").mkdir(parents=True)
    (docs / "Dude Command").mkdir(parents=True)
    (docs / "Dude Command" / "My commands.json").write_text("{}")
    cfg = {"command_set": str(docs / "Dude Command" / "My commands.json"), "ui": {"theme": "dude"}}
    (appdata / "DudeCommand" / "config.json").write_text(json.dumps(cfg))
    done = migrate_old_name(appdata, docs)
    assert len(done) == 2
    new_cfg = json.loads((appdata / "NOVA" / "config.json").read_text())
    assert new_cfg["command_set"] == str(docs / "NOVA" / "My commands.json")
    assert new_cfg["ui"]["theme"] == "nova"
    assert (docs / "NOVA" / "My commands.json").exists()
    assert (docs / "Dude Command" / "My commands.json").exists()  # copied, not moved
    assert not (appdata / "NOVA" / "logs").exists()
    assert migrate_old_name(appdata, docs) == []  # only once


def test_update_checks_retry_then_repeat_and_tell_the_tray(service, qapp, monkeypatch):
    import dudecmd.ui.update_banner as ub
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow
    from dudecmd.ui.theme import load_theme
    from dudecmd.update import client
    from dudecmd.update.client import Offer

    w = MainWindow(service, Bridge(service), load_theme("nova"))
    banner = w.update_banner
    monkeypatch.setattr(ub, "run_in_thread", lambda fn, done: done(*_call(fn)))
    results = [OSError("no network"), OSError("still none"), OSError("again"), None]

    def fake_check():
        r = results.pop(0)
        if isinstance(r, Exception):
            raise r
        return Offer("9.9.9", "0.8.0", "", {"components": {}}, [])

    monkeypatch.setattr(client, "check", fake_check)
    told = []
    monkeypatch.setattr(w.tray, "showMessage", lambda *a: told.append(a[1]))
    banner.start_checking()
    delays = []
    for _ in range(4):
        banner._timer.stop()
        banner.check(after=banner._schedule_next)
        delays.append(banner._timer.interval() // 1000)
    # Two quick retries, then back to the usual wait; the found update is shown and told.
    assert delays == [ub.RETRY_AFTER_S[0], ub.RETRY_AFTER_S[1], ub.RECHECK_S, ub.RECHECK_S]
    assert banner.offer.version == "9.9.9"
    assert told and "9.9.9" in told[0]  # the window isn't shown, so the tray says it
    w.close()


def _call(fn):
    try:
        return fn(), None
    except Exception as exc:
        return None, exc


def test_referral_and_donate_in_the_corner(service, qapp, monkeypatch):
    import webbrowser

    import dudecmd
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow
    from dudecmd.ui.theme import load_theme

    w = MainWindow(service, Bridge(service), load_theme("nova"))
    assert dudecmd.REFERRAL_CODE in w.referral.text()
    w.copy_referral()
    from PySide6.QtGui import QGuiApplication

    assert QGuiApplication.clipboard().text() == dudecmd.REFERRAL_CODE
    opened = []
    monkeypatch.setattr(webbrowser, "open", opened.append)
    monkeypatch.setattr(dudecmd, "DONATE_URL", "")
    w.donate_btn.click()
    assert opened == [] and "aren't set up" in w.message_label.text()
    monkeypatch.setattr(dudecmd, "DONATE_URL", "https://ko-fi.com/nova")
    w.donate()
    assert opened == ["https://ko-fi.com/nova"]
    # Only a Ko-fi page counts.
    for wrong in ("https://www.paypal.com/donate/?x", "https://ko-fi.com/", "ko-fi.com/me"):
        monkeypatch.setattr(dudecmd, "DONATE_URL", wrong)
        assert not dudecmd.donations_ready()
    w.close()


def test_settings_search_finds_a_setting_and_shows_it(service, qapp):
    from dudecmd.ui.settings import SettingsDialog

    d = SettingsDialog(service)
    d.resize(880, 560)
    d.show()
    qapp.processEvents()
    d.search.setText("tap length")
    assert d.stack.currentWidget() is d.results_page and d.results.count() == 1
    item = d.results.item(0)
    assert item.text().startswith("Tap length") and "Commands" in item.text()
    d.results.itemClicked.emit(item)
    qapp.processEvents()
    assert d.nav.currentRow() == d.pages["Commands"] and not d.search.text()
    row = item.data(0x0100)
    assert row.property("found") is True  # lit up for a moment
    # Settings on their own page (›) are found too, and open that page.
    d.search.setText("hold time")
    hit = next(d.results.item(i) for i in range(d.results.count()))
    assert "Default Timings" in hit.text()
    d.results.itemClicked.emit(hit)
    assert d.stack.currentWidget() is d.subs["Default Timings"]
    d.search.setText("zzzz")
    assert d.results.count() == 0 and "Nothing matches" in d.results_count.text()
    d.reject()


def _wait(qapp, ms: int) -> None:
    import time

    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        qapp.processEvents()


def test_settings_opens_with_one_page_and_builds_the_rest(service, qapp):
    from dudecmd.ui.settings import SettingsDialog

    d = SettingsDialog(service, None, "Overlays")
    assert d._built == {d.pages["Overlays"]}  # only the page you open, at first
    assert d.stack.currentIndex() == d.pages["Overlays"]
    d.show()
    # The rest arrive one at a time once the window is up. Waits until they're all there
    # (a fixed 600 ms was too short on a busy CI machine), and fails only if they never are.
    import time

    end = time.monotonic() + 10
    while len(d._built) < 9 and time.monotonic() < end:
        qapp.processEvents()
    assert len(d._built) == 9
    # A setting on a page that isn't built yet is still there when you ask for it.
    e = SettingsDialog(service, None, "General")
    assert e.tap.value() == service.config["behavior"]["tap_ms"]
    assert e.result_config()["behavior"]["tap_ms"] == e.tap.value()
    d.reject()
    e.reject()


def test_page_scroll_never_changes_a_box_under_the_mouse(service, qapp):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication

    from dudecmd.ui.settings import SettingsDialog
    from dudecmd.ui.widgets import wheel

    wheel.install(qapp)
    d = SettingsDialog(service)
    d.resize(920, 500)
    d.show()
    row = d.pages["Accessibility"]
    d.nav.setCurrentRow(row)
    qapp.processEvents()
    area = d.stack.widget(row)
    bar = area.verticalScrollBar()
    box = d.access_page.text_size
    area.ensureWidgetVisible(box)
    qapp.processEvents()
    before, start = box.currentIndex(), bar.value()

    def spin(target, dy=-120):
        e = QWheelEvent(
            QPointF(5, 5),
            QPointF(target.mapToGlobal(QPoint(5, 5))),
            QPoint(0, 0),
            QPoint(0, dy),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(target, e)
        qapp.processEvents()

    spin(box)
    assert box.currentIndex() == before and bar.value() > start  # the page scrolled
    # Even once you've clicked into it, the wheel scrolls the page, not the box.
    box.setFocus()
    qapp.processEvents()
    at = bar.value()
    spin(box)
    assert box.currentIndex() == before and bar.value() > at
    d.reject()


def test_status_message_sits_beside_the_live_status(service, qapp):
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow
    from dudecmd.ui.theme import load_theme

    w = MainWindow(service, Bridge(service), load_theme("nova"))
    w.resize(1360, 820)
    w.show()
    w._message("Thanks!")
    qapp.processEvents()
    m = w.message_label
    assert m.sizePolicy().horizontalPolicy().name == "Ignored"
    img = m.grab().toImage()
    bg = img.pixelColor(0, 0)  # whatever the theme, the text is what differs from this
    xs = [x for x in range(img.width()) for y in range(img.height()) if img.pixelColor(x, y) != bg]
    assert xs, "the message was drawn"
    # NOVA: the live status holds the middle of the bar, so a message starts just right of it.
    start = m.mapTo(w.statusBar(), m.rect().topLeft()).x() + min(xs)
    live = w.live.geometry()
    assert abs(live.center().x() - w.statusBar().width() / 2) <= 1
    assert live.right() < start <= live.right() + 24
    w.close()


def test_whats_new_after_an_update(service, qapp, monkeypatch):
    from dudecmd import changelog
    from dudecmd.ui import whats_new
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow
    from dudecmd.ui.theme import load_theme

    notes = changelog.parse(
        "## 0.11.0 · Dec 3\n\nOld.\n\n### Highlights\n\n- **Old thing.** Was new once.\n\n"
        "## 0.10.0\n\n### Fixes\n\n- Older.\n"
    )
    monkeypatch.setattr(whats_new, "__version__", "0.11.0")
    monkeypatch.setattr(changelog, "load", lambda: notes)
    saved = []
    monkeypatch.setattr("dudecmd.store.config.save_config", lambda c, p=None: saved.append(1))
    w = MainWindow(service, Bridge(service), load_theme("nova"))
    ui = service.config["ui"]
    banner = w.whats_new_banner

    # A brand new install: nothing to show, but this version counts as seen.
    assert whats_new.check(w, service.config, first_run=True) == []
    assert ui["last_seen_version"] == "0.11.0" and banner.isHidden() and saved

    # An update from 0.9.1: both newer versions, newest first, in a banner.
    ui["last_seen_version"] = "0.9.1"
    shown = whats_new.check(w, service.config, first_run=False)
    assert [r.version for r in shown] == ["0.11.0", "0.10.0"]
    assert not banner.isHidden() and "0.11.0" in banner.text.text()
    assert ui["last_seen_version"] == "0.9.1"  # not until it's dismissed or opened
    banner.dismiss.click()
    assert banner.isHidden() and ui["last_seen_version"] == "0.11.0"
    assert whats_new.check(w, service.config, first_run=False) == []  # only once

    # Turned off in Settings: no banner, still marked as seen.
    ui["last_seen_version"], ui["whats_new"] = "0.10.0", False
    assert whats_new.check(w, service.config, first_run=False) == []
    assert banner.isHidden() and ui["last_seen_version"] == "0.11.0"

    # The window: highlights by default, every section with Full Changelog.
    d = whats_new.WhatsNewDialog(notes, w)
    text = d.view.toPlainText()
    assert "Version 0.11.0" in text and "Old thing" in text and "Older." in text
    assert "FIXES" in text  # 0.10.0 has no Highlights, so its fixes show
    d.full_btn.setChecked(True)
    assert "FIXES" in d.view.toPlainText() and d.full_btn.text() == "Just the Highlights"
    assert any(a.text() == "What's New" for a in w.file_btn.menu().actions())
    w.close()


def test_commands_side_panels_stop_at_narrowest_and_dock_by_arrow(service, qapp):
    from dudecmd.ui.commands_tab import CommandsTab
    from dudecmd.ui.widgets.dock import VerticalTab

    tab = CommandsTab(service, None)
    tab.split.slide_ms = 0
    tab.resize(1400, 760)
    tab.show()
    qapp.processEvents()
    sp = tab.split
    # Categories, on the left: pushing its gap well past it only stops it at its
    # narrowest. Its arrow docks it; dragging away from the strip brings it back.
    _drag_gap(qapp, sp, 1, -sp.sizes()[0] - 100)
    assert tab.cat_dock.shown and sp.sizes()[0] == tab.cat_dock.minimumSizeHint().width()
    tab.cat_dock.hide_btn.click()
    qapp.processEvents()
    assert not tab.cat_dock.shown and sp.sizes()[0] == VerticalTab.WIDTH
    _drag_gap(qapp, sp, 1, 120)
    assert tab.cat_dock.shown and sp.sizes()[0] >= tab.cat_dock.narrowest()
    # The editor, on the right: drag it to its narrowest. Picking an action there
    # doesn't push it wider.
    _drag_gap(qapp, sp, 2, sp.sizes()[2] - tab.dock.minimumSizeHint().width())
    narrow = sp.sizes()[2]
    assert tab.dock.shown and narrow == tab.dock.minimumSizeHint().width()
    tab.editor.show_action(service.index.actions[0].id)
    qapp.processEvents()
    assert sp.sizes()[2] == narrow
    # Its empty-list hint wraps to fit the box at that width, top to bottom.
    phrases = tab.editor.phrases
    hint = next(c for c in phrases.viewport().children() if c.objectName() == "emptyHint")
    assert hint.isVisible()
    assert hint.geometry().right() < phrases.viewport().width()
    assert hint.geometry().bottom() < phrases.viewport().height()
    # Pushing past it doesn't dock it; the arrow does. Drag away from the strip: it's back.
    _drag_gap(qapp, sp, 2, 200)
    assert tab.dock.shown and sp.sizes()[2] == narrow
    tab.dock.hide_btn.click()
    qapp.processEvents()
    assert not tab.dock.shown and sp.sizes()[2] == VerticalTab.WIDTH
    _drag_gap(qapp, sp, 2, -120)
    assert tab.dock.shown and sp.sizes()[2] >= tab.dock.narrowest()
    tab.close()


def test_empty_list_hint_wraps_inside_its_box(qapp):
    from PySide6.QtWidgets import QListWidget

    from dudecmd.ui.widgets.common import empty_hint

    lst = QListWidget()
    hint = empty_hint(lst, "No current commands. Type a command or add a suggestion below.")
    lst.resize(220, 120)
    lst.show()
    qapp.processEvents()
    vp = lst.viewport()
    assert hint.isVisible() and hint.wordWrap()
    assert hint.geometry().right() < vp.width()
    one_line = hint.fontMetrics().height()
    assert hint.height() > one_line  # it wrapped rather than running off the edge
    lst.resize(600, 120)
    qapp.processEvents()
    assert hint.geometry().right() < vp.width() and hint.width() > 500
    lst.close()


def test_voice_abort_has_its_own_group(service, qapp):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from dudecmd.ui.settings import SettingsDialog

    d = SettingsDialog(service)
    d.ensure_all()
    assert d.voice_abort.isChecked()  # on to start with
    groups = [r.group.title for r, _w in d._rows["Voice"] if r.name in ("Voice abort",)]
    assert groups == ["Abort"]
    assert d.abort_phrases.values() == ["cancel", "abort", "abort sequence"]
    d.abort_phrases.set_values([])
    d.abort_phrases.add.setText("belay that,  scrub , Scrub")
    QTest.keyClick(d.abort_phrases.add, Qt.Key.Key_Return)  # commas add several
    assert d.abort_phrases.chips.count() == 2 and not d.abort_phrases.add.text()
    d.voice_abort.setChecked(False)
    assert not d.abort_phrases.isEnabled()
    b = d.result_config()["behavior"]
    assert b["voice_abort"] is False and b["abort_phrases"] == ["belay that", "scrub"]
    d.reject()


def test_filler_words_are_chips_you_can_remove_and_edit(service, qapp):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from dudecmd.ui.settings import SettingsDialog

    d = SettingsDialog(service, None, "Voice")
    d.ensure_all()
    f = d.fillers
    assert f.values() == ["uh", "um", "please", "okay"]
    f.add.setText("Like, UM")  # a repeat in any case is skipped; filler words are lowercase
    QTest.keyClick(f.add, Qt.Key.Key_Return)
    assert f.values() == ["uh", "um", "please", "okay", "like"]
    hit = []
    f.changed.connect(lambda: hit.append(1))
    x = f.chips.visualItemRect(f.chips.item(0)).center()
    x.setX(f.chips.visualItemRect(f.chips.item(0)).right() - 8)  # the ×
    QTest.mouseClick(f.chips.viewport(), Qt.MouseButton.LeftButton, pos=x)
    assert f.values() == ["um", "please", "okay", "like"] and hit
    f.chips.item(0).setText("  Hmm ")  # edited in place
    assert f.values()[0] == "hmm"
    f.chips.item(0).setText("please")  # now a repeat: it goes
    assert f.values() == ["please", "okay", "like"]
    f.add.setText("er")  # typed but not added yet still counts
    assert d.result_config()["recognition"]["fillers"] == ["please", "okay", "like", "er"]
    d.reject()


def test_banner_updates_the_appimage_then_restarts(service, qapp, monkeypatch, tmp_path):
    """Linux: Update swaps the AppImage in; Restart starts the new one once we close."""
    import dudecmd.ui.update_banner as ub
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow
    from dudecmd.ui.theme import load_theme
    from dudecmd.update import client
    from dudecmd.update.client import Offer

    w = MainWindow(service, Bridge(service), load_theme("nova"))
    banner = w.update_banner
    entry = {"name": "x.AppImage", "url": "u", "sha256": "h", "size": 210_000_000}
    offer = Offer("9.9.9", "0.8.0", "", {"components": {}}, [], True, appimage=entry)
    monkeypatch.setattr(client, "check", lambda: offer)
    monkeypatch.setattr(ub, "run_in_thread", lambda fn, done: done(fn(), None))
    banner.check()
    assert "210.0 MB" in banner.text.text() and banner.buttons["update"].isVisibleTo(w)
    path = tmp_path / "NOVA.AppImage"
    monkeypatch.setattr(client, "update_appimage", lambda o, p, cancelled: path)
    banner._download()
    assert "is installed" in banner.text.text() and banner.buttons["restart"].isVisibleTo(w)
    started, quit_ = [], []
    monkeypatch.setattr(client, "restart_appimage", started.append)
    monkeypatch.setattr(w, "quit_app", lambda: quit_.append(True))
    banner._restart()
    assert started == [path] and quit_
    w.close()


def test_disabled_and_selected_text_stay_readable():
    """A grayed-out purple button turns flat (gray text on the purple fill was barely
    legible), and selected text is white on deep purple, in both normal and high contrast."""
    from dudecmd.ui.access import HIGH_CONTRAST
    from dudecmd.ui.theme import contrast_ratio, load_theme

    theme = load_theme("nova")
    assert re.search(r"QPushButton#primary:disabled\s*\{[^}]*background:\s*\{raised\}", theme.qss)
    for p in (theme.palette, {**theme.palette, **HIGH_CONTRAST}):
        assert contrast_ratio(p["muted"], p["raised"]) >= 4.5  # the disabled button
        assert contrast_ratio("#FFFFFF", p["accent_deep"]) >= 7  # selected text


def test_joined_commands_are_opt_in_with_your_own_word(service, qapp):
    from dudecmd.ui.settings import SettingsDialog

    d = SettingsDialog(service)
    d.ensure_all()
    assert not d.combine.isChecked() and not d.combine_word.isEnabled()
    assert d.combine_word.text() == "and"
    d.combine.setChecked(True)
    d.combine_word.setText("  And  Then ")
    b = d.result_config()["behavior"]
    assert b["combine"] is True and b["combine_word"] == "and then"
    service.config["behavior"].update(b)
    service._apply_access()
    assert service.pipeline.combine_word == "and then"
    d.reject()


def test_building_settings_never_makes_stray_windows(service, qapp):
    """A widget shown before it has a parent becomes a window of its own for a moment:
    Windows makes a real one and throws it away (Settings took seconds to open)."""
    from PySide6.QtCore import QEvent, QObject

    from dudecmd.ui.settings import SettingsDialog

    made = []

    class Watch(QObject):
        def eventFilter(self, obj, e):  # noqa: N802 - Qt name
            if e.type() == QEvent.Type.Show and obj.isWidgetType() and obj.isWindow():
                made.append(type(obj).__name__)
            return False

    watch = Watch()
    qapp.installEventFilter(watch)
    try:
        d = SettingsDialog(service)
        d.ensure_all()
    finally:
        qapp.removeEventFilter(watch)
    assert made == []
    d.reject()


def test_main_window_chrome_lines_up(service, qapp):
    """The top bar's live pill shows the state, the push-to-talk key and the last command;
    the status bar's items (the Donate coins included) share one middle line."""
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow
    from dudecmd.ui.theme import load_theme

    service.config["push_to_talk"]["triggers"] = ["capslock"]
    service.config["push_to_talk"]["open_mic"] = False
    w = MainWindow(service, Bridge(service), load_theme("nova"))
    w.resize(1360, 820)
    w.show()
    qapp.processEvents()
    w._state("Idle")
    # Before the first command it says how to talk; no key drawn, no gap.
    assert w.state_label.text() == "Ready · hold Caps Lock to talk"
    assert not w.live.last_label.isVisible()

    class E:
        transcript, command, latency_ms = "landing gear", "Landing Gear (Toggle)", 410

    w._entry(E())
    qapp.processEvents()
    assert w.last_label.text() == "“landing gear” → Landing Gear (Toggle)"
    assert w.live.last_label.isVisible() and w.state_label.text() == "Ready"
    sb = w.statusBar()

    def middle(widget):
        return widget.mapTo(sb, widget.rect().center()).y()

    # NOVA's bottom bar: the game's focus, the live status in the middle, referral, Donate.
    mids = {middle(x) for x in (w.referral, w.donate_btn, w.live, w.focus_box)}
    assert max(mids) - min(mids) <= 1
    assert w.set_label.text() == f"Command set: {service.commands.name}"
    # The tabs sit in one tray, centered in the bar like the buttons on the right.
    tab = w.nav_buttons["Commands"]
    tray = tab.parentWidget()
    assert tray is w.nav_tray and all(b.parentWidget() is tray for b in w.nav_buttons.values())
    bar = tray.parentWidget()
    middle = tab.mapTo(bar, tab.rect().center()).y()
    assert abs(middle - bar.height() / 2) <= 2
    w.close()


def test_picking_a_tab_slides_its_box_and_fades_the_page_in(service, qapp):
    """Clicking a tab slides the tray's box to it and fades the new page in from two
    pictures; the page underneath is already the new one, so clicks land on it. With
    reduce motion on, it just switches."""
    import time

    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow

    service.config.setdefault("access", {})["reduce_motion"] = "off"
    w = MainWindow(service, Bridge(service), None)
    w.resize(1100, 700)
    w.show()
    qapp.processEvents()
    seq = w.nav_buttons["Sequences"]
    seq.click()
    assert w.tabs.currentWidget() is w.sequences_tab and seq.isChecked()
    assert w.page_swap.isVisible() and w.nav_tray.sliding()
    end = time.monotonic() + 2
    while (w.page_swap.isVisible() or w.nav_tray.sliding()) and time.monotonic() < end:
        qapp.processEvents()
    assert not w.page_swap.isVisible() and w.page_swap.old.isNull()
    service.config["access"]["reduce_motion"] = "on"
    w.nav_buttons["Diagnostics"].click()
    assert w.tabs.currentWidget() is w.test_tab
    assert not w.page_swap.isVisible() and not w.nav_tray.sliding()
    w.close()


def test_command_groups_fold_and_stay_folded(service, qapp):
    from dudecmd.store.commands import TOTAL
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.commands_tab import CommandsTab
    from dudecmd.ui.widgets.groups import GROUP_ROLE

    service.commands.mode = TOTAL
    tab = CommandsTab(service, Bridge(service))
    group = tab.actions.topLevelItem(0)
    key = group.data(0, GROUP_ROLE)
    assert key is not None and group.isExpanded()
    word = group.child(0).text(0).split()[0]
    tab.actions.toggle(group)
    assert not group.isExpanded()
    assert f"{tab.view}:{key}" in service.config["ui"]["folded_groups"]
    tab.refresh()
    assert not tab.actions.topLevelItem(0).isExpanded()  # remembered
    tab.search.setText(word)  # searching opens every group
    first = tab.actions.topLevelItem(0)
    assert first.isExpanded()
    tab.search.setText("")
    tab.actions.toggle(tab.actions.topLevelItem(0))
    assert tab.actions.topLevelItem(0).isExpanded()
    assert not service.config["ui"]["folded_groups"]


def test_categories_panel_shows_every_name_in_full(service, qapp):
    from PySide6.QtWidgets import QTreeWidgetItemIterator

    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.commands_tab import CommandsTab

    tab = CommandsTab(service, Bridge(service))
    t = tab.categories
    fm = t.fontMetrics()
    widest = counts = 0
    it = QTreeWidgetItemIterator(t)
    while it.value():
        widest = max(widest, fm.horizontalAdvance(it.value().text(0)))
        counts = max(counts, fm.horizontalAdvance(it.value().text(1)))
        it += 1
    # Name, the gap, the count and the edges all fit in the panel's narrowest width.
    assert widest and counts
    assert t.minimumWidth() >= 16 + widest + 32 + counts + 16


def test_opening_a_file_that_isnt_a_command_set_changes_nothing(
    service, qapp, tmp_path, monkeypatch
):
    """A shared sequences file (or anything else) is refused, never opened as an empty set
    and saved over."""
    import json

    from PySide6.QtWidgets import QFileDialog, QMessageBox

    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow
    from dudecmd.ui.theme import load_theme

    w = MainWindow(service, Bridge(service), load_theme("nova"))
    shared = tmp_path / "shared.json"
    text = json.dumps({"format": "void-command-sequences", "version": 1, "sequences": []})
    shared.write_text(text)
    warned = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(shared), ""))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a[2]))
    before = service.commands_path
    w.open_set()
    assert service.commands_path == before and shared.read_text() == text
    assert "Import on the Sequences page" in warned[0]
    w.close()


def test_settings_sections_open_and_close_only_by_their_arrow(service, qapp):
    """Clicking a page's name shows the page but never opens or closes its sections; the
    arrow does, and they stay as the arrow left them when you move to another page."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from dudecmd.ui.settings import SettingsDialog
    from dudecmd.ui.widgets.settings_nav import ARROW_W

    d = SettingsDialog(service, None, "General")
    d.ensure_all()  # pages build when first shown; build them all for their arrows
    d.nav.slide_ms = 0
    d.show()
    qapp.processEvents()
    nav = d.nav
    vp = nav.viewport()
    rows = [r for r in range(nav.count()) if nav.has_sections(nav.topLevelItem(r))]
    assert len(rows) >= 2
    a, b = rows[0], rows[1]

    def click(row: int, arrow: bool) -> None:
        r = nav.visualItemRect(nav.topLevelItem(row))
        x = vp.width() - ARROW_W // 2 if arrow else r.left() + 30
        QTest.mouseClick(vp, Qt.MouseButton.LeftButton, pos=QPoint(x, r.center().y()))
        qapp.processEvents()

    assert not any(nav.is_open(r) for r in rows)  # nothing open to start with
    click(b, arrow=False)  # the name: shows the page, sections stay shut
    assert nav.currentRow() == b and not nav.is_open(b)
    click(b, arrow=True)  # the arrow opens them
    assert nav.is_open(b)
    click(a, arrow=False)  # moving away leaves them open
    assert nav.currentRow() == a and nav.is_open(b) and not nav.is_open(a)
    click(b, arrow=False)  # clicking the name again doesn't close them
    assert nav.is_open(b)
    click(b, arrow=True)  # only the arrow does
    assert not nav.is_open(b)
    d.reject()
    # A page not built yet (they build in the background): its arrow still opens it.
    d = SettingsDialog(service, None, "General")
    d.nav.slide_ms = 0
    d.show()
    qapp.processEvents()
    nav, vp = d.nav, d.nav.viewport()
    last = nav.count() - 1
    assert not nav.has_sections(nav.topLevelItem(last))
    click(last, arrow=True)
    assert nav.is_open(last) and nav.currentRow() == d.pages["General"]
    d.reject()


def test_nothing_redraws_while_the_window_sits_idle(service, qapp):
    """At rest the window draws nothing: the once-a-second game-focus check and a silent
    level meter change nothing on screen, so they repaint nothing. The flat lists paint
    their own plain background, so scrolling moves rows instead of redrawing them all."""
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QAbstractItemView

    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow
    from dudecmd.ui.widgets.common import LevelMeter

    w = MainWindow(service, Bridge(service), None)
    w.resize(1100, 700)
    w.show()
    w.tabs.setCurrentWidget(w.test_tab)
    for _ in range(5):
        qapp.processEvents()
    # NOVA: the logo plays one cycle when the window opens, then rests (tests/test_logo.py).
    # Skip to its rest here.
    w.file_btn._timer.stop()
    # Windows other tests left open (their logos may still be playing) aren't this one.
    for other in qapp.topLevelWidgets():
        if other is not w and other.isVisible():
            other.hide()
    qapp.processEvents()

    class Count(QObject):
        n = 0

        def eventFilter(self, obj, event):  # noqa: N802
            if event.type() in (QEvent.Type.Paint, QEvent.Type.StyleChange):
                Count.n += 1
            return False

    counter = Count()
    qapp.installEventFilter(counter)
    try:
        for _ in range(3):
            w._poll()
            for meter in w.findChildren(LevelMeter):
                meter._tick()
            qapp.processEvents()
    finally:
        qapp.removeEventFilter(counter)
    assert Count.n == 0
    # (Not the phrase chips inside an editor box: they sit on the box, and never scroll.)
    flat = [
        v
        for v in w.page.findChildren(QAbstractItemView)
        if v.property("flat") and v.objectName() != "phraseChips"
    ]
    assert flat and all(v.viewport().property("solid_ground") for v in flat)
    w.close()


def test_overlay_shows_words_as_you_talk(service, qapp):
    """While push-to-talk is held the overlay shows the words so far, and keeps them
    while it works out the command; the level bars follow loudness, not raw volume."""
    from dudecmd.ui.overlay import Overlay, loudness

    assert loudness(0.0) == 0.0 and loudness(0.001) < 0.1
    assert 0.4 < loudness(0.03) < 0.7 and loudness(0.5) == 1.0  # normal speech: clearly up
    service.config["overlay"]["enabled"] = True
    o = Overlay(service)
    o.set_state("Listening")
    o.show_partial("deploy landing")
    assert o.heard == "deploy landing"
    o.set_state("Processing")
    assert o.status == "working" and o.heard == "deploy landing"
    o.show_partial("late words")  # after letting go: ignored
    assert o.heard == "deploy landing"
    service.config["overlay"]["live_words"] = False
    o.set_state("Listening")
    o.show_partial("hidden")
    assert o.heard == ""
    o.close()


def test_partial_words_never_hold_up_a_command(qapp):
    """The live words wait their turn: while a real command is being worked out they're
    skipped, not queued."""
    import numpy as np

    from dudecmd.speech.engine import SpeechEngine

    e = SpeechEngine.__new__(SpeechEngine)
    import threading

    e._lock = threading.Lock()
    e._decode = lambda audio, frames: "so far"
    e.trim_silence = lambda audio: audio
    loud = np.full(16000, 0.2, np.float32)
    assert e.partial(loud) == "so far"
    assert e.partial(np.zeros(16000, np.float32)) is None  # silence: nothing to show
    with e._lock:  # a command is being worked out
        assert e.partial(loud) is None


def test_say_a_command_suggests_what_it_heard_most(service, qapp, monkeypatch):
    """The mic button beside "Add a command…": nothing is suggested before three tries,
    you can keep going as long as you like, and the tip shows from the fifth."""
    from types import SimpleNamespace

    from dudecmd.ui.voice_phrase import SayCommandDialog, pick

    assert pick(["gear down"] * 3) == ("gear down", True)
    assert pick(["gear down", "gear town", "gear down"]) == ("gear down", False)
    assert pick(["", ""]) == ("", False)

    class Now:
        def later(self, fn):
            fn()

    said = iter(["Gear down.", "gear down", "gear town", "gear town", "gear town", "x", "y"])
    monkeypatch.setattr(service, "try_start", lambda: True)
    monkeypatch.setattr(
        service, "try_stop", lambda cb: cb(SimpleNamespace(text=next(said)), None) or True
    )
    d = SayCommandDialog(service, Now())
    d.show()
    size = d.size()

    def once():
        d._down()
        d._up()

    once()
    once()
    assert d.result_text() == "" and not d.add.isEnabled()  # two agree: still not yet
    once()
    assert d.result_text() == "gear down" and d.talk.isEnabled()
    once()
    once()
    assert d.result_text() == "gear town"  # follows the most common
    assert d.tip.isVisible()
    once()
    once()
    assert d.talk.isEnabled() and d.tries.count() == 7  # no limit
    assert d.size() == size  # never jumps
    d.phrase.setFocus()
    d.phrase.textEdited.emit("gear dawn")
    d.phrase.setText("gear dawn")
    assert d.result_text() == "gear dawn"
    d.close()


def test_pinned_heading_redraws_as_far_as_the_rows_moved(qapp):
    """Scrolling up a row at a time, dy counts rows and the scroll bar has already moved:
    the strip drawn again must cover how far the pinned heading moved, in pixels, or copies
    of it are left down the list."""
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QTreeWidgetItem

    from dudecmd.ui.widgets.groups import COUNT_ROLE, GROUP_ROLE, GroupTree

    t = GroupTree()
    t.setHeaderHidden(True)
    t.resize(400, 400)
    head = QTreeWidgetItem(["Camera and Views"])
    head.setData(0, GROUP_ROLE, "camera")
    head.setData(0, COUNT_ROLE, (0, 60))
    t.addTopLevelItem(head)
    head.addChildren([QTreeWidgetItem([f"Save View {i}"]) for i in range(60)])
    head.setExpanded(True)
    t.show()
    qapp.processEvents()
    bar = t.verticalScrollBar()
    bar.setValue(30)
    qapp.processEvents()
    drawn: list[QRect] = []
    real = t.viewport().update
    t.viewport().update = lambda *a: drawn.append(a[0]) if a else real()
    row = t.visualItemRect(head.child(40)).height()
    bar.setValue(27)  # up three rows
    assert drawn and drawn[-1].height() >= 3 * row + row
    t.close()


def test_a_one_time_tip_for_unbound_actions_with_commands(service, qapp):
    from dudecmd.binds.combo import Combo
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.commands_tab import CommandEditor

    unbound = next(a for a in service.index.actions if not any(Combo.from_bind(b) for b in a.binds))
    service.commands.add(unbound.id, ["cool it down"])
    ed = CommandEditor(service, Bridge(service))
    ed.show()
    ed.show_action(unbound.id)
    assert ed.suggest_card.objectName() == "tip" and not ed.suggest_close.isHidden()
    ed.suggest_close.click()
    assert service.config["ui"]["bind_tip_seen"] is True
    assert ed.suggest_card.objectName() == "panel" and ed.suggest_close.isHidden()
    assert not ed.suggest_btn.isHidden()  # the card stays; only the tip goes


def test_setup_wizard_on_the_builder_shell(service, qapp):
    from dudecmd.ui.widgets.builder import BuilderShell
    from dudecmd.ui.wizard import SetupWizard

    service.config["push_to_talk"]["triggers"] = ["capslock"]
    wiz = SetupWizard(service)
    assert isinstance(wiz, BuilderShell)
    titles = []
    while True:
        titles.append((wiz.step.text(), wiz.heading.text()))
        if wiz.index == len(wiz.pages) - 1:
            break
        assert wiz.next_btn.text() == "Next", titles[-1]
        assert wiz.next_btn.isEnabled(), titles[-1]
        was = wiz.index
        wiz.next()
        assert wiz.index == was + 1
    assert titles[0] == ("Step 1 of 6", "Game Folder")
    assert [t for _s, t in titles] == [
        "Game Folder", "How Do You Want to Talk?", "Microphone", "Speech Model",
        "Who Do You Want to Hear?", "Your Commands",
    ]  # fmt: skip
    assert wiz.next_btn.text() == "Start"
    voice = wiz.pages[4]
    assert voice.pack.current() == service.config["feedback"]["pack"] == "Jeeves"
    assert voice.about.text().startswith("Jeeves: ")
    voice.pack.set_current("Heckle")
    assert voice.about.text().startswith("Heckle: ")
    assert service.config["feedback"]["pack"] == "Heckle"
    wiz.reject()  # never asks: settings already applied as you went
    assert not wiz.isVisible()


def test_setup_asks_how_you_talk_and_only_push_to_talk_needs_a_key(service, qapp):
    from dudecmd.store.config import talk_mode
    from dudecmd.ui.wizard import SetupWizard, TalkPage

    service.config["push_to_talk"]["triggers"] = []
    wiz = SetupWizard(service)
    talk = next(p for p in wiz.pages if isinstance(p, TalkPage))
    talk.cards["ptt"].setChecked(True)
    assert not talk.complete() and not talk.triggers.isHidden()  # a key to hold, then
    talk.cards["open"].setChecked(True)
    assert talk.complete() and talk_mode(service.config) == "open"
    talk.cards["voice"].setChecked(True)
    talk.wake.setText("computer")
    assert talk.complete() and talk_mode(service.config) == "voice"
    assert service.config["push_to_talk"]["wake_phrases"] == ["computer"]
    wiz.reject()


def test_an_overlays_arrange_button_arranges_just_that_one(service, qapp, monkeypatch):
    """Settings › Overlays: Contract Board's Arrange shows only the board to move, and
    Settings comes back on the Overlays page when it's done."""
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow

    w = MainWindow(service, Bridge(service), None)
    opened = []
    monkeypatch.setattr(w, "open_settings", lambda page, draft=None: opened.append(page))
    w._arrange_then_settings("only:Contract Board", {})
    _wait(qapp, 300)
    m = w.overlays
    assert m.arranging_all and w.board.arranging
    assert not w.prices.arranging and not w.overlay.arranging
    m.end_arrange_all()
    _wait(qapp, 50)
    assert opened == ["Overlays"] and not w.board.arranging
    w._arrange_then_settings("only:Notes", {})  # no notes yet: straight back
    _wait(qapp, 300)
    assert opened == ["Overlays", "Overlays"] and not m.arranging_all
    w.close()


def test_nova_pill_tabs_line_up_with_mute_and_settings(service, qapp):
    """In Nova Pill the page tabs are placed by hand in the middle of the top bar: they
    must sit on the same line as Mute and Settings, as far from the top as the bottom."""
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow
    from dudecmd.ui.theme import load_theme

    w = MainWindow(service, Bridge(service), load_theme("nova"))
    w.resize(1360, 820)
    w.show()
    qapp.processEvents()
    tray, mute, bar = w.nav_tray.geometry(), w.mute_btn.geometry(), w.nav_tray.parentWidget()
    assert tray.top() == mute.top() and tray.height() == mute.height()
    assert tray.top() == bar.height() - tray.bottom() - 1
    assert abs(tray.center().x() - bar.width() / 2) <= 1
    w.close()


def test_bugs_and_feedback_opens_the_discord_server(service, qapp, monkeypatch):
    import webbrowser

    import dudecmd
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow

    opened = []
    monkeypatch.setattr(webbrowser, "open", opened.append)
    w = MainWindow(service, Bridge(service))
    menu = w.file_btn.menu()
    item = next(a for a in menu.actions() if a.text() == "Bugs && Feedback")
    # A lone "&" would show as an underline under the next letter, in any item.
    for a in menu.actions():
        assert "&" not in a.text().replace("&&", ""), a.text()
    item.trigger()
    assert opened == [dudecmd.FEEDBACK_URL] and "discord.gg/" in dudecmd.FEEDBACK_URL
    w.close()


def test_about_points_to_discord_first_and_gives_the_contact_email(qapp):
    from PySide6.QtWidgets import QLabel

    import dudecmd
    from dudecmd.ui.about import AboutDialog

    d = AboutDialog()
    text = d.findChild(QLabel, "aboutContact").text()
    assert text.index(dudecmd.FEEDBACK_URL) < text.index(dudecmd.CONTACT_EMAIL)
    assert f"mailto:{dudecmd.CONTACT_EMAIL}" in text
    d.close()


def test_the_old_built_in_looks_move_to_nova(tmp_path):
    import json

    from dudecmd.store.config import load_config

    for old, new in (("void", "nova"), ("nova-pill", "nova"), ("dude", "nova"), ("mine", "mine")):
        p = tmp_path / f"{old}.json"
        p.write_text(json.dumps({"ui": {"theme": old}}))
        assert load_config(p)["ui"]["theme"] == new


def test_command_sets_move_from_void_command_to_nova(tmp_path, monkeypatch):
    from dudecmd.store import files

    docs, cfg = tmp_path / "docs", tmp_path / "config.json"
    old = docs / "Void Command"
    old.mkdir(parents=True)
    (old / "My commands.json").write_text("{}")
    files.write_json(
        cfg, {"command_set": str(old / "My commands.json"), "other": "C:/elsewhere/x.json"}
    )
    assert files.migrate_docs_to_nova(docs, cfg) == str(docs / "NOVA")
    assert (docs / "NOVA" / "My commands.json").exists() and not old.exists()
    saved = files.read_json(cfg)
    assert saved["command_set"] == str(docs / "NOVA" / "My commands.json")
    assert saved["other"] == "C:/elsewhere/x.json"
    assert files.migrate_docs_to_nova(docs, cfg) == ""  # once only


def test_a_void_command_folder_stays_in_use_until_it_moves(tmp_path, monkeypatch):
    from dudecmd.store import files

    monkeypatch.delenv("DUDECMD_HOME", raising=False)
    monkeypatch.setattr(files, "documents_dir", lambda: tmp_path)
    assert files.user_files_root() == tmp_path / "NOVA"  # a new player
    (tmp_path / "Void Command").mkdir()
    assert files.user_files_root() == tmp_path / "Void Command"  # the move failed
    (tmp_path / "NOVA").mkdir()
    assert files.user_files_root() == tmp_path / "NOVA"


def test_the_game_actions_banner_shows_until_got_it_and_never_again(service, qapp, monkeypatch):
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow
    from dudecmd.ui.theme import load_theme

    saved = []
    monkeypatch.setattr("dudecmd.store.config.save_config", lambda c, p=None: saved.append(1))
    w = MainWindow(service, Bridge(service), load_theme("nova"))
    banner, link = w.actions_banner, service.config["game_link"]
    link.update(enabled=True, actions=False)
    banner.look()
    assert banner.isHidden()  # the player always presses keys: nothing to tell them
    link["actions"] = True
    banner.look()
    assert (
        not banner.isHidden() and "Game Telemetry and Game Telemetry Actions" in banner.text.text()
    )
    banner.got_it.click()
    assert banner.isHidden() and link["actions_told"] and saved
    banner.look()
    assert banner.isHidden()
