"""Joined commands ("landing gear and fire"), message steps, and Add Sequence."""

from __future__ import annotations

import os

import pytest
from test_sequences import FIRE, GEAR, act, stealth
from test_voice import index, make_pipeline, run_once  # noqa: F401

from dudecmd.pipeline import EXECUTE, split_joined
from dudecmd.sequences.runner import plan_sequence, run_sequence
from dudecmd.store.commands import (
    MESSAGE_STEP,
    OWN_OVERLAY,
    Command,
    CommandSet,
    Sequence,
    SequenceStep,
)


def two_commands() -> CommandSet:
    return CommandSet(
        [
            Command("c_01", GEAR, ["landing gear"]),
            Command("c_02", FIRE, ["fire weapons"]),
        ]
    )


def test_the_joining_word_splits_only_whole_words():
    assert split_joined("Landing gear and fire weapons.", "and") == [
        "Landing gear",
        "fire weapons",
    ]
    assert split_joined("gear, and then doors", "and then") == ["gear", "doors"]
    assert split_joined("android", "and") == ["android"]
    assert split_joined("and landing gear", "and") == ["landing gear"]


def test_joined_commands_run_each_in_turn(index, tmp_path):  # noqa: F811
    p, sender, fb = make_pipeline(index, "Landing gear and fire weapons.", two_commands(), tmp_path)
    p.combine_word = "and"
    d = run_once(p)
    assert d.kind == EXECUTE and len(d.then) == 1
    assert sender.sequence()[:4] == ["down lalt", "down g", "up g", "up lalt"]
    assert len(sender.sequence()) > 4  # then the second one
    assert [e.ok for e in p.activity.entries] == [True, True]
    assert fb.played == ["confirmed"]  # acknowledged once


def test_joined_commands_are_off_until_turned_on(index, tmp_path):  # noqa: F811
    p, sender, fb = make_pipeline(index, "Landing gear and fire weapons.", two_commands(), tmp_path)
    d = run_once(p)
    assert not d.then


def test_a_whole_phrase_beats_splitting_it(index, tmp_path):  # noqa: F811
    cs = two_commands()
    seq = cs.add_sequence("Gear and Fire")
    seq.phrases = ["landing gear and fire weapons"]
    seq.steps = [act(GEAR, delay_after_ms=0)]
    p, sender, fb = make_pipeline(index, "Landing gear and fire weapons.", cs, tmp_path)
    p.combine_word = "and"
    d = run_once(p)
    assert d.sequence is not None and not d.then


def test_joined_needs_every_part_to_match(index, tmp_path):  # noqa: F811
    p, sender, fb = make_pipeline(index, "Landing gear and make coffee.", two_commands(), tmp_path)
    p.combine_word = "and"
    d = run_once(p)
    assert not d.then


def test_risky_commands_never_run_joined(index, tmp_path):  # noqa: F811
    p, sender, fb = make_pipeline(index, "Landing gear and fire weapons.", two_commands(), tmp_path)
    p.combine_word = "and"
    p.confirm_ids = {FIRE}
    d = run_once(p)
    assert not d.then


def test_message_steps_round_trip_and_press_nothing(index):  # noqa: F811
    st = SequenceStep(
        MESSAGE_STEP, message="Reload missiles", icon="🚀", color="#E05561", overlay=OWN_OVERLAY
    )
    back = SequenceStep.from_json(st.to_json())
    assert back == st
    # Bad values are cleaned on load.
    odd = SequenceStep.from_json(
        {"type": "message", "message": "x" * 200, "icon": "nope", "color": "red"}
    )
    assert len(odd.message) == 80 and odd.icon == "" and odd.color == ""

    from dudecmd.input.base import RecordingSender

    seq = Sequence("s", "Missiles", ["missiles"], [st, act(GEAR, delay_after_ms=0)])
    actions = {a.id: a for a in index.actions}
    sp = plan_sequence(seq, actions, index.activation_modes)
    assert sp.steps[0].runnable and sp.steps[0].duration_ms == 0
    shown, sender = [], RecordingSender()
    r = run_sequence(sp, sender, on_message=shown.append, sleep=lambda s, a: True)
    assert r.ok and shown == [st] and len(r.pressed) == 1


def test_a_message_step_reaches_the_overlay(index, tmp_path):  # noqa: F811
    cs = CommandSet()
    seq = stealth(cs)
    seq.steps.insert(0, SequenceStep(MESSAGE_STEP, message="Going dark"))
    p, sender, fb = make_pipeline(index, "Stealth mode.", cs, tmp_path)
    seen = []
    p.on_message = lambda step, name: seen.append((step.message, name))
    run_once(p)
    assert seen == [("Going dark", "Stealth mode")]


@pytest.fixture
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_add_sequence_copies_the_steps_in(index, tmp_path, monkeypatch, qapp):  # noqa: F811
    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    from dudecmd.service import VoiceService
    from dudecmd.store.config import load_config
    from dudecmd.ui.sequence_chooser import SequenceChooser
    from dudecmd.ui.sequences_tab import ADD_SEQUENCE_TIP, SequenceEditor

    s = VoiceService(load_config())
    s.set_index(index)
    first = stealth(s.commands)
    second = s.commands.add_sequence("Combined")
    ed = SequenceEditor(s)
    ed.show_sequence(second)
    assert ed.add_seq.toolTip() == ADD_SEQUENCE_TIP and ed.add_seq.isEnabled()
    picked = {}

    def fake_exec(dlg):
        picked["title"] = dlg.windowTitle()
        dlg.list.item(0).setCheckState(__import__("PySide6.QtCore").QtCore.Qt.CheckState.Checked)
        return 1

    monkeypatch.setattr(SequenceChooser, "exec", fake_exec)
    ed._add_sequences()
    assert picked["title"] == "Add Sequence"
    assert [st.action_id for st in second.steps] == [st.action_id for st in first.steps]
    assert second.steps[0] is not first.steps[0]  # a copy, not a link
    second.steps[0].delay_after_ms = 999
    assert first.steps[0].delay_after_ms != 999


def test_message_overlay_shows_messages_only(index, tmp_path, monkeypatch, qapp):  # noqa: F811
    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    from dudecmd.service import VoiceService
    from dudecmd.store.config import load_config
    from dudecmd.ui.overlay import MESSAGE, Overlay

    s = VoiceService(load_config())
    main = Overlay(s)
    own = Overlay(s, key="message_overlay")
    assert main.enabled and own.enabled  # both start on
    own.show_message("Reload missiles", "🚀", "#E05561", "Missiles")
    assert own.status == MESSAGE and own.command == "🚀 Reload missiles"
    assert own.msg_color == "#E05561" and own.isVisible()
    own.set_state("Listening")  # the message overlay ignores everything else
    assert own.status == MESSAGE
    # On the main overlay, a sequence's "Ran" doesn't knock its message off early.
    s.config["overlay"]["enabled"] = True
    main.show_message("Going dark", "", "", "Stealth")

    class E:
        ok, dry, kind, transcript, command, accepted, outcome = (
            True,
            False,
            "execute",
            "stealth",
            "Stealth",
            True,
            "sent",
        )

    main.show_entry(E())
    assert main.status == MESSAGE
    own.hide()
    main.hide()


def test_add_sequence_lists_picks_in_the_order_ticked(qapp):
    from PySide6.QtCore import Qt

    from dudecmd.ui.sequence_chooser import SequenceChooser

    d = SequenceChooser(None, "Add Sequence", "", ["A", "B", "C"], "Add", set(), ordered=True)
    d.list.item(2).setCheckState(Qt.CheckState.Checked)
    d.list.item(0).setCheckState(Qt.CheckState.Checked)
    assert d.chosen() == [2, 0]
    assert d.list.item(2).text() == "C   · added 1st"
    assert d.list.item(0).text() == "A   · added 2nd"
    d.list.item(2).setCheckState(Qt.CheckState.Unchecked)
    assert d.chosen() == [0] and d.list.item(2).text() == "C"


def test_add_message_opens_a_window(qapp, monkeypatch):
    from dudecmd.ui.message_dialog import MessageDialog

    d = MessageDialog()
    assert not d.ok.isEnabled()  # nothing to show yet
    d.text.setText("Reload missiles")
    d.icon_buttons["🚀"].click()
    d.color_buttons["#E05561"].click()
    d.where_buttons[OWN_OVERLAY].click()
    st = d.step()
    assert (st.message, st.icon, st.color, st.overlay) == (
        "Reload missiles",
        "🚀",
        "#E05561",
        OWN_OVERLAY,
    )
    assert d.preview.text == "Reload missiles" and d.preview.color == "#E05561"
    # Editing starts from the step's own settings.
    e = MessageDialog(None, st)
    assert e.windowTitle() == "Edit Message" and e.icon() == "🚀" and e.overlay() == OWN_OVERLAY
