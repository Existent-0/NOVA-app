"""Sequences (store, runner, pipeline, editor), joystick triggers, hotkeys."""

from __future__ import annotations

import os
import threading

import pytest
from test_voice import FakeFeedback, index, make_pipeline, run_once  # noqa: F401

from dudecmd.input.base import RecordingSender
from dudecmd.input.player import ABORTED, GUARD_FAILED, OK
from dudecmd.pipeline import EXECUTE, NOT_AVAILABLE
from dudecmd.sequences.runner import TOO_LONG, plan_sequence, run_sequence
from dudecmd.store.commands import (
    ACTION_STEP,
    MAX_ACTIONS,
    MAX_RUNTIME_MS,
    MAX_STEPS,
    WAIT_STEP,
    Command,
    CommandSet,
    Sequence,
    SequenceStep,
)
from dudecmd.triggers.base import HotkeyState, PushToTalkState, Trigger, TriggerRouter
from dudecmd.triggers.joystick import DeviceTable, JoyButton, trigger_label

GEAR = "ship_general/v_toggle_gear"  # lalt+g, tap
SELF_DESTRUCT = "ship_general/v_self_destruct"  # backspace, hold (game needs 1500 ms)
FIRE = "ship_general/v_fire"  # mouse4, tap
EJECT = "ship_general/v_eject"  # joystick only


class Clock:
    """Virtual time: sleeps advance it instantly."""

    def __init__(self) -> None:
        self.t = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.t

    def sleep(self, seconds: float, abort=None) -> bool:
        if abort is not None and abort.is_set():
            return False
        self.sleeps.append(seconds)
        self.t += max(0.0, seconds)
        return True


def act(action_id, **kw):
    return SequenceStep(ACTION_STEP, action_id, **kw)


def actions(index):  # noqa: F811
    return {a.id: a for a in index.actions}


# -- store ------------------------------------------------------------------------------------


def test_sequence_roundtrip_and_phrases():
    cs = CommandSet([Command("c_01", GEAR, ["landing gear"])])
    seq = cs.add_sequence("Stealth mode")
    seq.phrases = ["stealth mode"]
    seq.steps = [act(GEAR, delay_after_ms=300), SequenceStep(WAIT_STEP, wait_ms=500)]
    data = cs.to_json()
    assert "macros" not in data and data["sequences"][0]["id"] == "s_01"
    back = CommandSet.from_json(data)
    assert back.sequence("s_01").steps == seq.steps
    assert back.phrases() == {"c_01": ["landing gear"], "s_01": ["stealth mode"]}
    back.sequence("s_01").enabled = False
    assert "s_01" not in back.phrases() and "s_01" in back.all_phrases()


def test_only_action_and_wait_steps_load_and_steps_are_capped():
    """No loops, repeats, timers or nested sequences can sneak in through the file."""
    steps = [
        {"type": "action", "action_id": GEAR},
        {"type": "loop", "count": 99},
        {"type": "sequence", "sequence_id": "s_01"},
        {"type": "repeat"},
        {"type": "wait", "wait_ms": 10_000_000},
    ] + [{"type": "wait", "wait_ms": 1}] * (MAX_STEPS + 50)
    seq = Sequence.from_json({"id": "s_01", "name": "x", "steps": steps})
    assert {s.type for s in seq.steps} == {ACTION_STEP, WAIT_STEP}
    assert len(seq.steps) == MAX_STEPS
    assert seq.steps[1].wait_ms == MAX_RUNTIME_MS  # clamped


# -- runner -----------------------------------------------------------------------------------


def test_runner_presses_in_order_with_hold_minimum_and_delays(index):  # noqa: F811
    seq = Sequence(
        "s_01",
        "Test",
        steps=[
            act(GEAR, delay_after_ms=300),
            SequenceStep(WAIT_STEP, wait_ms=500),
            act(SELF_DESTRUCT, hold_ms=200, delay_after_ms=0),  # too short: raised
        ],
    )
    sp = plan_sequence(seq, actions(index), index.activation_modes)
    hold = sp.steps[2].plan
    assert hold.family == "hold" and hold.game_hold_ms == 1500 and hold.press_ms == 1600
    clock = Clock()
    sender = RecordingSender(clock)
    r = run_sequence(sp, sender, sleep=clock.sleep, clock=clock)
    assert r.status == OK and r.pressed == ["Landing Gear (Toggle)", "Self Destruct"]
    assert sender.sequence() == [
        "down lalt",
        "down g",
        "up g",
        "up lalt",
        "down backspace",
        "up backspace",
    ]
    t = {f"{op} {tok}": ts for op, tok, ts in sender.events}
    assert t["up backspace"] - t["down backspace"] >= 1.599  # held at least the minimum
    # 300 ms delay after the gear + 500 ms wait before self destruct starts
    assert t["down backspace"] - t["up lalt"] >= 0.799


def test_runner_skips_unpressable_steps_and_logs_why(index):  # noqa: F811
    seq = Sequence("s_01", "x", steps=[act(EJECT), act("gone/action"), act(FIRE)])
    sp = plan_sequence(seq, actions(index), index.activation_modes)
    assert sp.runnable_actions == 1 and len(sp.skipped) == 2
    clock = Clock()
    r = run_sequence(sp, RecordingSender(clock), sleep=clock.sleep, clock=clock)
    assert r.ok and len(r.pressed) == 1
    assert any("no keyboard or mouse bind" in s for s in r.skipped)
    assert any("action not found" in s for s in r.skipped)


def test_disabled_steps_do_not_run(index):  # noqa: F811
    seq = Sequence("s_01", "x", steps=[act(GEAR, enabled=False), act(FIRE)])
    sp = plan_sequence(seq, actions(index), index.activation_modes)
    clock = Clock()
    sender = RecordingSender(clock)
    run_sequence(sp, sender, sleep=clock.sleep, clock=clock)
    assert sender.sequence() == ["down mouse4", "up mouse4"]


def test_too_long_sequences_never_start(index):  # noqa: F811
    seq = Sequence("s_01", "x", steps=[act(GEAR)] + [SequenceStep(WAIT_STEP, wait_ms=300_000)] * 4)
    sp = plan_sequence(seq, actions(index), index.activation_modes)
    assert sp.too_long
    sender = RecordingSender()
    r = run_sequence(sp, sender, sleep=Clock().sleep)
    assert r.status == TOO_LONG and sender.events == []


def test_abort_stops_and_releases_held_keys(index):  # noqa: F811
    seq = Sequence("s_01", "x", steps=[act(SELF_DESTRUCT), act(GEAR)])
    sp = plan_sequence(seq, actions(index), index.activation_modes)
    clock = Clock()
    abort = threading.Event()
    sender = RecordingSender(clock)

    def sleep(seconds, ev=None):
        if seconds > 1.0:  # user hits abort during the long hold
            abort.set()
        return clock.sleep(seconds, ev)

    r = run_sequence(sp, sender, abort=abort, sleep=sleep, clock=clock)
    assert r.status == ABORTED
    assert sender.sequence() == ["down backspace", "up backspace"]  # released, gear never sent


def test_guard_failure_cancels_the_rest(index):  # noqa: F811
    seq = Sequence("s_01", "x", steps=[act(FIRE), act(GEAR)])
    sp = plan_sequence(seq, actions(index), index.activation_modes)
    calls = iter([None, "Star Citizen isn't the active window."])
    clock = Clock()
    sender = RecordingSender(clock)
    r = run_sequence(sp, sender, guard=lambda: next(calls), sleep=clock.sleep, clock=clock)
    assert r.status == GUARD_FAILED and "step 2" in r.reason
    assert sender.sequence() == ["down mouse4", "up mouse4"]


# -- pipeline ---------------------------------------------------------------------------------


def stealth(cs: CommandSet) -> Sequence:
    seq = cs.add_sequence("Stealth mode")
    seq.phrases = ["stealth mode"]
    seq.steps = [act(GEAR, delay_after_ms=0), act(FIRE, delay_after_ms=0)]
    return seq


def test_pipeline_runs_a_sequence_once(index, tmp_path):  # noqa: F811
    cs = CommandSet()
    seq = stealth(cs)
    p, sender, fb = make_pipeline(index, "Stealth mode.", cs, tmp_path)
    d = run_once(p)
    assert d.kind == EXECUTE and d.sequence is not None
    assert sender.sequence() == [
        "down lalt",
        "down g",
        "up g",
        "up lalt",
        "down mouse4",
        "up mouse4",
    ]
    entry = p.activity.entries[-1]
    assert entry.command == "Sequence: Stealth mode" and "2 actions" in entry.outcome
    assert fb.played == ["confirmed"] and seq.uses == 1


def test_pipeline_sequence_with_nothing_pressable(index, tmp_path):  # noqa: F811
    cs = CommandSet()
    seq = cs.add_sequence("Eject")
    seq.phrases = ["eject eject"]
    seq.steps = [act(EJECT)]
    p, sender, fb = make_pipeline(index, "eject eject", cs, tmp_path)
    assert run_once(p).kind == NOT_AVAILABLE and sender.events == []


def test_abort_drops_a_queued_job(index, tmp_path):  # noqa: F811
    cs = CommandSet()
    stealth(cs)
    p, sender, fb = make_pipeline(index, "Stealth mode.", cs, tmp_path)
    p.process(__import__("numpy").zeros(16000, "float32"), 0.0)  # queued, not run
    assert p.abort() is True
    assert p._exec_q.empty() and sender.events == []
    assert fb.played[-1] == "aborted" and p.activity.entries[-1].kind == "aborted"
    assert p.abort() is False  # nothing left to stop


def test_saying_abort_stops_a_sequence(index, tmp_path):  # noqa: F811
    cs = CommandSet()
    stealth(cs)
    p, sender, fb = make_pipeline(index, "Stealth mode.", cs, tmp_path)
    clip = __import__("numpy").zeros(16000, "float32")
    p.process(clip, 0.0)  # queued, as if it were running
    for said in ("Abort!", "cancel", "Abort sequence."):
        p.engine.text = said
        p.process(clip, 0.0)
        assert p._exec_q.empty() and sender.events == []
        assert fb.played[-1] == "aborted"
        assert p.activity.entries[-1].outcome == "stopped what was running"
        p.engine.text = "Stealth mode."  # queue it again for the next try
        p.process(clip, 0.0)
    # With nothing running, it says so instead.
    p._exec_q.get_nowait()
    p.engine.text = "abort"
    p.process(clip, 0.0)
    assert fb.played[-1] == "repeat" and p.activity.entries[-1].outcome == "nothing was running"


def test_voice_abort_can_be_turned_off(index, tmp_path):  # noqa: F811
    cs = CommandSet()
    stealth(cs)
    p, sender, fb = make_pipeline(index, "Stealth mode.", cs, tmp_path)
    clip = __import__("numpy").zeros(16000, "float32")
    p.voice_abort = False
    p.reload_phrases()
    p.process(clip, 0.0)
    p.engine.text = "abort"
    p.process(clip, 0.0)
    assert not p._exec_q.empty() and "aborted" not in fb.played  # still runs


def test_abort_phrases_are_yours_to_pick(index, tmp_path):  # noqa: F811
    cs = CommandSet()
    stealth(cs)
    p, sender, fb = make_pipeline(index, "Stealth mode.", cs, tmp_path)
    clip = __import__("numpy").zeros(16000, "float32")
    p.abort_phrases = ["Belay That", "scrub"]
    p.reload_phrases()
    p.process(clip, 0.0)
    p.engine.text = "abort"  # a default, now replaced
    p.process(clip, 0.0)
    assert not p._exec_q.empty() and "aborted" not in fb.played
    p.engine.text = "Belay that!"
    p.process(clip, 0.0)
    assert p._exec_q.empty() and fb.played[-1] == "aborted"


def test_risky_sequences_need_the_phrase_too(index, tmp_path):  # noqa: F811
    cs = CommandSet()
    stealth(cs)
    p, sender, fb = make_pipeline(index, "Stealth mode.", cs, tmp_path)
    p.confirm_ids = {GEAR}
    p.reload_phrases()
    clip = __import__("numpy").zeros(16000, "float32")
    p.process(clip, 0.0)
    assert p._exec_q.empty() and fb.played[-1] == "repeat"
    p.engine.text = "Stealth mode, confirm."
    p.process(clip, 0.0)
    assert not p._exec_q.empty()


def test_your_own_abort_phrase_wins(index, tmp_path):  # noqa: F811
    cs = CommandSet()
    seq = stealth(cs)
    seq.phrases = ["abort"]
    p, sender, fb = make_pipeline(index, "abort", cs, tmp_path)
    d = run_once(p)
    assert d.sequence is not None and d.sequence.sequence.id == seq.id
    assert fb.played == ["confirmed"]  # ran the Sequence, didn't abort


def test_test_button_queues_without_counting(index, tmp_path):  # noqa: F811
    cs = CommandSet()
    seq = stealth(cs)
    p, sender, fb = make_pipeline(index, "", cs, tmp_path)
    assert p.queue_sequence(seq) is None
    p.run_job(p._exec_q.get_nowait())
    assert len(sender.events) == 6 and seq.uses == 0
    assert p.queue_sequence(Sequence("s_9", "empty")) is not None


# -- joystick triggers ------------------------------------------------------------------------

GUID = "0300f80034120000adbe000000000000"


def test_joystick_trigger_text_roundtrip_and_label():
    b = JoyButton(GUID, 2, 12, "vJoy Device")
    assert JoyButton.parse(b.text()) == b
    assert b.label() == "[vJoy Device #2] Button 12"
    assert (
        trigger_label(JoyButton(GUID, 1, 3, "T16000M: Stick").text()) == "[T16000M: Stick] Button 3"
    )
    t = Trigger.parse(b.text())
    assert t.device == "joystick" and t.input == "button12" and t.key_id == b.key_id
    with pytest.raises(ValueError):
        JoyButton.parse("joy:abc:0:1:x")


def test_same_guid_devices_are_numbered_by_path():
    table = DeviceTable()
    # SDL lists them in the "wrong" order; the device path keeps the numbering stable.
    table.add(1, GUID, "vJoy Device", r"\\?\HID#HIDCLASS&COL02#1")
    table.add(0, GUID.upper(), "vJoy Device", r"\\?\HID#HIDCLASS&COL01#1")
    assert table.button(0, 0) == JoyButton(GUID, 1, 1, "vJoy Device")
    assert table.button(1, 11) == JoyButton(GUID, 2, 12, "vJoy Device")
    table.remove(0)
    assert table.button(1, 0).occurrence == 1
    assert table.button(7, 0) is None


def test_joystick_push_to_talk_and_hotkeys_share_one_router():
    log = []
    joy = JoyButton(GUID, 1, 5, "vJoy Device")
    router = TriggerRouter(
        [
            PushToTalkState(
                [Trigger.parse("capslock"), Trigger.parse(joy.text())],
                lambda: log.append("start"),
                lambda: log.append("stop"),
            ),
            HotkeyState([Trigger.parse("f9")], lambda: log.append("abort")),
        ]
    )
    router.event(joy.key_id, True)
    router.event(joy.key_id, True)  # repeat: nothing new
    router.event(joy.key_id, False)
    f9 = Trigger.parse("f9").key_id
    router.event(f9, True)
    router.event(f9, True)
    router.event(f9, False)
    assert log == ["start", "stop", "abort"]


def test_capture_takes_a_joystick_button():
    from dudecmd.triggers.capture import CaptureState

    got = []
    st = CaptureState(got.append)
    st.joystick(JoyButton(GUID, 1, 7, "vJoy Device"), False)  # release ignored
    st.joystick(JoyButton(GUID, 1, 7, "vJoy Device"), True)
    assert got == [f"joy:{GUID}:1:7:vJoy Device"]


def test_joystick_conflict_warning(index):  # noqa: F811
    from dudecmd.importer.model import Bind
    from dudecmd.service import trigger_conflicts

    names = {d.product for d in index.devices if d.device == "joystick"}
    if not names:
        pytest.skip("fixture has no joystick device")
    name = sorted(names)[0]
    inst = min(d.instance for d in index.devices if d.device == "joystick" and d.product == name)
    a = index.actions[0]
    a.binds.append(Bind("joystick", inst, "button30"))
    hits = trigger_conflicts(JoyButton(GUID, 1, 30, name).text(), index)
    assert a.label in hits


# -- service hotkeys --------------------------------------------------------------------------


@pytest.fixture
def service(index, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    from dudecmd.matching.matcher import Matcher
    from dudecmd.pipeline import ActivityLog, NullSender, VoicePipeline
    from dudecmd.service import VoiceService
    from dudecmd.store.config import load_config

    s = VoiceService(load_config())
    s.set_index(index)
    s.matcher = Matcher()
    s.feedback = FakeFeedback()
    s.pipeline = VoicePipeline(
        engine=None,
        matcher=s.matcher,
        commands=s.commands,
        index=index,
        sender=NullSender(),
        guard=None,
        feedback=s.feedback,
        activity=ActivityLog(None),
    )
    return s


def test_mute_hotkeys_toggle_and_tell_listeners(service):
    seen = []
    service.on_muted.append(seen.append)
    service.config["behavior"]["mute_hotkeys"] = ["f10", "f9"]
    service.start_triggers()  # off Windows this only builds the router
    key, other = Trigger.parse("f10").key_id, Trigger.parse("f9").key_id
    service.router.event(key, True)
    service.router.event(key, False)
    service.router.event(other, True)  # any of them
    assert seen == [True, False] and service.pipeline.muted is False
    if service.source is not None:
        service.source.stop()


def test_config_has_hotkey_defaults():
    from dudecmd.store.config import DEFAULTS

    assert DEFAULTS["behavior"]["abort_hotkeys"] == []
    assert DEFAULTS["behavior"]["mute_hotkeys"] == []


def test_one_old_mute_key_becomes_a_list(tmp_path):
    import json

    from dudecmd.store.config import load_config

    path = tmp_path / "config.json"
    path.write_text(json.dumps({"behavior": {"mute_hotkey": "f10"}}), encoding="utf-8")
    b = load_config(path)["behavior"]
    assert b["mute_hotkeys"] == ["f10"] and "mute_hotkey" not in b


# -- editor (Qt, offscreen) -------------------------------------------------------------------


@pytest.fixture
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_sequences_tab_edits_and_enforces_hold_minimum(service, qapp):
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.sequences_tab import SequencesTab

    tab = SequencesTab(service, Bridge(service))
    assert tab.empty.isVisible() or tab.list.topLevelItemCount() == 0
    tab.new_sequence()
    seq = service.commands.sequences[0]
    ed = tab.editor
    ed.new_phrase.setText("go dark")
    ed._add_phrase()
    assert seq.phrases == ["go dark"]
    ed._insert([act(SELF_DESTRUCT), act(GEAR)])
    assert [s.action_id for s in seq.steps] == [SELF_DESTRUCT, GEAR]
    ed.steps.setCurrentRow(0)
    assert ed.hold_row.isVisibleTo(ed) and ed.hold.minimum() == 1600
    assert "At least 1600 ms" in ed.press_info.text() and "1500 ms" in ed.press_info.text()
    ed.hold.setValue(2000)
    assert seq.steps[0].hold_ms == 2000
    ed.hold.setValue(1600)
    assert seq.steps[0].hold_ms is None  # back to the game's own timing
    ed._add_wait()
    assert [s.type for s in seq.steps] == [ACTION_STEP, WAIT_STEP, ACTION_STEP]
    assert f"of {MAX_ACTIONS} actions" in ed.total.text()
    # A quick-tap action can be held down too, up to 30 s (like holding forward).
    ed.steps.setCurrentRow(2)
    assert ed.hold_row.isVisibleTo(ed) and ed.hold.specialValueText() == "Quick tap"
    assert ed.hold.value() == 0 and ed.hold.maximum() == 30_000
    ed.hold.setValue(5000)
    assert seq.steps[2].hold_ms == 5000 and "held 5 s" in ed.steps.item(2).text()
    ed.hold.setValue(0)
    assert seq.steps[2].hold_ms is None
    # Recorded steps keep the recorded timings.
    from dudecmd.sequences.recorder import Press
    from dudecmd.ui.record_dialog import RecordDialog

    gear = next(b for b in service.action(GEAR).binds if b.is_voice_usable)
    dlg = RecordDialog(service, room=10, parent=ed)
    dlg.show_presses([Press(gear.input, tuple(gear.modifiers), 0.0, 2.0)])
    assert dlg.add_btn.isEnabled() and dlg.list.topLevelItemCount() == 1
    (st,) = dlg.steps()
    assert st.action_id == GEAR and st.hold_ms == 2000
    # Timings can be changed right there, one row or all at once.
    two = [
        Press(gear.input, tuple(gear.modifiers), 0.0, 2.0),
        Press(gear.input, tuple(gear.modifiers), 2.5, 2.55),
    ]
    dlg.show_presses(two)
    hold = dlg.list.itemWidget(dlg.list.topLevelItem(0), 1)
    pause = dlg.list.itemWidget(dlg.list.topLevelItem(0), 2)
    # Hold is a box like the others: Tap, or Hold for a time.
    assert hold.currentText() == "Hold 2.0 s" and hold.currentData() == 2000
    assert pause.value() == 500
    assert dlg.list.itemWidget(dlg.list.topLevelItem(1), 2) is None  # last: no wait after
    hold.setCurrentIndex(hold.findData(0))
    pause.setValue(1200)
    assert [(s.hold_ms, s.delay_after_ms) for s in dlg.steps()] == [(None, 1200), (None, 0)]
    from dudecmd.ui.timings import Timings

    Timings(hold_ms=800, delay_after_ms=300).apply([r for r in dlg.recorded if r.usable])
    dlg._fill_review(dlg.picks())
    assert [(s.hold_ms, s.delay_after_ms) for s in dlg.steps()] == [(800, 300), (800, 300)]
    assert dlg.set_all.isEnabled()
    # A stray press can be removed (right-click or Delete).
    dlg.list.topLevelItem(0).setSelected(True)
    dlg.remove_selected()
    assert dlg.list.topLevelItemCount() == 1 and len(dlg.steps()) == 1
    dlg.reject()
    # A phrase already used elsewhere is refused.
    service.commands.commands.append(Command("c_01", GEAR, ["landing gear"]))
    ed.new_phrase.setText("landing gear")
    ed._add_phrase()
    assert seq.phrases == ["go dark"] and "already used" in ed.phrase_msg.text()
    # Saved to disk as "sequences".
    from dudecmd.store.commands import load_commands

    saved = load_commands(service.commands_path)
    assert saved.sequences[0].phrases == ["go dark"] and len(saved.sequences[0].steps) == 3


def test_joystick_hub_is_never_restarted(monkeypatch):
    """SDL finds no joysticks after its subsystem is restarted in the same process, so the
    hub must keep one thread for the whole run (closing the capture dialog used to stop it)."""
    import threading

    from dudecmd.triggers.joystick import JoystickHub

    starts = []

    def fake_run(self):
        starts.append(threading.current_thread())
        self._ready.set()
        while not self._stop.is_set():
            self._stop.wait(0.01)

    monkeypatch.setattr(JoystickHub, "_run", fake_run)
    hub = JoystickHub()

    def a(b, d):
        pass

    def b(b_, d):
        pass

    hub.add_listener(a)  # capture dialog opens
    hub.remove_listener(a)  # ...and closes
    hub.add_listener(b)  # push-to-talk source starts
    hub.add_listener(a)  # capture again
    hub.remove_listener(a)
    assert len(starts) == 1 and hub._thread.is_alive()
    hub.shutdown()
    assert not starts[0].is_alive()
    hub.add_listener(a)  # nothing restarts once the app is exiting
    assert len(starts) == 1


def test_set_all_timings_only_changes_what_is_ticked():
    from dudecmd.ui.timings import Timings

    steps = [
        SequenceStep(ACTION_STEP, "a", hold_ms=2000, delay_after_ms=100),
        SequenceStep(WAIT_STEP, wait_ms=500),
        SequenceStep(ACTION_STEP, "b", delay_after_ms=50),
    ]
    assert Timings(delay_after_ms=250).apply(steps) == 2
    assert [steps[0].delay_after_ms, steps[2].delay_after_ms] == [250, 250]
    assert steps[0].hold_ms == 2000 and steps[1].wait_ms == 500
    assert Timings(hold_ms=0, wait_ms=900).apply(steps) == 2
    assert steps[0].hold_ms is None and steps[1].wait_ms == 900
    assert Timings().apply(steps) == 0


def test_record_list_fills_in_while_recording(qapp, service):
    from dudecmd.system.events import HookEvent
    from dudecmd.ui.record_dialog import RecordDialog

    dlg = RecordDialog(service, room=10)
    dlg.hooks = object()  # recording, without real hooks
    dlg._started = 0.0
    dlg._on_event(HookEvent("key", True, 1.0, scan=0x11))  # W goes down
    assert dlg.list.topLevelItemCount() == 1
    assert dlg.list.topLevelItem(0).text(1) == "Holding…"
    dlg._on_event(HookEvent("key", False, 1.1, scan=0x11))
    dlg._on_event(HookEvent("key", True, 1.5, scan=0x10))
    assert dlg.list.topLevelItemCount() == 2
    assert dlg.list.topLevelItem(0).text(1) == "Tap"
    assert dlg.list.topLevelItem(0).text(2) == "500 ms"  # a tap: from when it went down
    dlg.hooks = None
    dlg.reject()


def test_step_buttons_sit_in_the_toolbar_above_the_steps(qapp, service):
    from dudecmd.ui.sequences_tab import SequenceEditor

    ed = SequenceEditor(service)
    seq = Sequence("s1", "S", ["go"], [])
    seq.steps = [SequenceStep(WAIT_STEP, wait_ms=100), SequenceStep(WAIT_STEP, wait_ms=200)]
    service.commands.sequences.append(seq)
    ed.show_sequence(seq)
    ed.steps.setCurrentRow(0)
    assert not ed.up_btn.isEnabled() and ed.down_btn.isEnabled()
    # Beside the add buttons, not down with the step's settings; and the name lines up.
    assert not ed.step_box.isAncestorOf(ed.up_btn)
    assert ed.up_btn.parentWidget() is ed.add_action.parentWidget().parentWidget()
    assert ed.up_btn.accessibleName() == "Move Up" and not ed.up_btn.text()
    assert ed.set_all.isEnabled()


def test_hold_time_ms_or_seconds(qapp):
    from dudecmd.ui.timings import hold_box

    box = hold_box(0)
    assert box.value() == 0 and box.spin.text() == "Quick tap" and not box.seconds()
    seen = []
    box.valueChanged.connect(seen.append)
    box.setValue(1250)
    assert box.value() == 1250 and box.spin.text() == "1250" and not box.seconds()
    box.setValue(1500)  # whole tenths of a second show as seconds
    assert box.seconds() and box.spin.text() == "1.5"
    # Switching units keeps the same time.
    box.set_unit("ms")
    assert box.value() == 1500 and box.spin.text() == "1500"
    box.set_unit("s")
    assert box.value() == 1500 and box.spin.value() == 1.5
    box.spin.setValue(2.25)
    assert box.value() == 2250 and seen[-1] == 2250
    # Typing a unit works whatever unit is showing.
    assert box.spin.valueFromText("3s") == 3.0
    assert box.spin.valueFromText("2500 ms") == 2.5
    box.set_unit("ms")
    assert box.spin.valueFromText("2s") == 2000
    assert box.spin.valueFromText("750") == 750
    # Never past the limit, in either unit.
    box.setValue(99_999)
    assert box.value() == 30_000
    box.set_unit("s")
    assert box.spin.maximum() == 30.0
    # A whole number of tenths of a second starts out in seconds.
    assert hold_box(2000).seconds() and not hold_box(1250).seconds()
    # Clicking the unit flips it, and from then on it stays as the user left it.
    box = hold_box(2000)
    box.unit.click()
    assert not box.seconds() and box.spin.text() == "2000"
    box.setValue(3000)
    assert not box.seconds() and box.value() == 3000


def test_undo_and_redo_cover_sequences_and_commands(service, qapp):
    from dudecmd.store.commands import CommandSet
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.history import History
    from dudecmd.ui.sequences_tab import SequencesTab

    tab = SequencesTab(service, Bridge(service))
    history = History(service)
    history.restored.connect(tab.after_undo)
    assert not history.can_undo() and not history.can_redo()
    tab.new_sequence()
    ed = tab.editor
    ed._insert([act(SELF_DESTRUCT), act(GEAR)])
    seq_id = service.commands.sequences[0].id
    ed.steps.setCurrentRow(1)
    ed._remove_step()
    assert len(service.commands.sequences[0].steps) == 1

    history.undo()  # the removed step comes back, in the editor too
    assert [s.action_id for s in service.commands.sequences[0].steps] == [SELF_DESTRUCT, GEAR]
    assert ed.seq is service.commands.sequences[0] and ed.steps.count() == 2
    assert history.can_redo()
    history.redo()
    assert len(service.commands.sequences[0].steps) == 1
    history.undo()

    # Deleting a whole sequence can be undone, and the editor shows it again.
    tab.delete([service.commands.sequences[0]], ask=False)
    assert not service.commands.sequences and ed.seq is None
    history.undo()
    assert service.commands.sequences[0].id == seq_id and ed.seq.id == seq_id
    assert len(ed.seq.steps) == 2

    # Commands are in the same history. Use counts aren't edits and survive an undo.
    cmd = service.commands.add(GEAR, ["gear down"])
    service.commands_changed()
    cmd.uses = 7
    service.commands_changed()  # only the count changed: nothing new to undo
    service.commands.get(cmd.id).phrases.append("wheels")
    service.commands_changed()
    history.undo()
    back = service.commands.get(cmd.id)
    assert back.phrases == ["gear down"] and back.uses == 7
    history.undo()
    assert service.commands.get(cmd.id) is None

    # A new change after undoing drops what could have been redone.
    assert history.can_redo()
    ed._add_wait()
    assert not history.can_redo()

    # Opening another command set starts a fresh history.
    assert history.can_undo()
    service.use_set(CommandSet(name="Other"), service.commands_path.with_name("other.json"))
    assert not history.can_undo() and not history.can_redo()
    history.undo()
    assert service.commands.name == "Other" and not service.commands.sequences


def _settle(qapp, ms: int = 250) -> None:
    import time

    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        qapp.processEvents()


def _press_many(dlg, n):
    from dudecmd.system.events import HookEvent

    dlg.hooks = object()
    dlg._started = 0.0
    for i in range(n):
        dlg._on_event(HookEvent("key", True, 1.0 + i, scan=0x11))
        dlg._on_event(HookEvent("key", False, 1.1 + i, scan=0x11))
    dlg.hooks = None
    from dudecmd.sequences import recorder

    dlg.show_presses(recorder.presses(dlg.events, 2.0 + n))


def test_removing_a_recorded_press_keeps_your_place(qapp, service):
    from dudecmd.ui.record_dialog import RecordDialog

    dlg = RecordDialog(service, room=30)
    dlg.resize(700, 360)
    dlg.show()
    _press_many(dlg, 25)
    qapp.processEvents()
    _settle(qapp)
    bar = dlg.list.verticalScrollBar()
    assert bar.maximum() > 0
    bar.setValue(bar.maximum() // 2)
    dlg.list.setCurrentItem(dlg.list.topLevelItem(12))
    _settle(qapp)
    where = bar.value()
    assert where > 0
    dlg.remove_selected()
    _settle(qapp)
    assert bar.value() == where  # still where you were
    assert dlg.list.currentItem() is dlg.list.topLevelItem(12)  # the next one is picked
    dlg.reject()


def test_removing_a_step_keeps_your_place(qapp, service):
    from dudecmd.ui.sequences_tab import SequenceEditor

    ed = SequenceEditor(service)
    ed.resize(900, 500)
    seq = Sequence("s9", "S", ["go"], [SequenceStep(WAIT_STEP, wait_ms=100 + i) for i in range(30)])
    service.commands.sequences.append(seq)
    ed.show_sequence(seq)
    ed.show()
    qapp.processEvents()
    bar = ed.steps.verticalScrollBar()
    assert bar.maximum() > 0
    ed.steps.setCurrentRow(15)
    where = bar.value()
    ed._remove_step()
    _settle(qapp)
    assert bar.value() == where and ed.steps.currentRow() == 15


def test_record_steps_offers_generic_key_for_any_key(qapp, service):
    from dudecmd.store.commands import GENERIC
    from dudecmd.system.events import HookEvent
    from dudecmd.ui.record_dialog import GENERIC_PICK, LEAVE_OUT, RecordDialog

    dlg = RecordDialog(service, room=30)
    dlg.hooks = object()
    dlg._on_event(HookEvent("key", True, 1.0, scan=0x58))  # F12: no keybind in the test game
    dlg._on_event(HookEvent("key", False, 1.1, scan=0x58))
    dlg.hooks = None
    from dudecmd.sequences import recorder

    dlg.show_presses(recorder.presses(dlg.events, 2.0))
    combo = dlg.list.itemWidget(dlg.list.topLevelItem(0), 3)
    assert [combo.itemData(i) for i in range(combo.count())] == [LEAVE_OUT, GENERIC_PICK]
    assert combo.currentData() == LEAVE_OUT and not dlg.add_btn.isEnabled()
    combo.setCurrentIndex(1)
    _settle(qapp, 50)
    assert dlg.add_btn.isEnabled()
    assert [(s.action_id, s.bind_choice) for s in dlg.steps()] == [(GENERIC, "keyboard:f12")]
    # Its pick survives the list being rebuilt.
    combo = dlg.list.itemWidget(dlg.list.topLevelItem(0), 3)
    assert combo.currentData() == GENERIC_PICK
    dlg.done(0)


def test_sequences_can_be_dragged_into_your_own_order(service, qapp):
    """Each row has a grip; dragging a sequence by it lifts the row, the others make room,
    and letting go keeps that order (saved; Esc puts it back). Our own drag, not Qt's
    drag and drop (that stuttered), and the order change doesn't reload the speech
    phrases. Not while searching."""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QKeyEvent, QMouseEvent

    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.sequences_tab import SequenceRow, SequencesTab

    tab = SequencesTab(service, Bridge(service))
    for name in ("Alpha", "Bravo", "Charlie"):
        service.commands.add_sequence(name)
    tab.refresh()
    tab.resize(800, 500)
    tab.show()
    qapp.processEvents()
    lst = tab.list
    assert lst.can_drag() and not lst.dragEnabled()
    reloads = []
    service.pipeline.reload_phrases = lambda *a, **k: reloads.append(1)
    vp = lst.viewport()
    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton

    def send(kind, pos, button, buttons):
        p = QPointF(pos)
        ev = QMouseEvent(
            kind, p, vp.mapToGlobal(p), button, buttons, Qt.KeyboardModifier.NoModifier
        )
        qapp.sendEvent(vp, ev)

    def names():
        return [lst.topLevelItem(i).text(0) for i in range(lst.topLevelItemCount())]

    grip = SequenceRow.grip_rect(lst.visualItemRect(lst.topLevelItem(2))).center()
    top = lst.visualItemRect(lst.topLevelItem(0)).top() + 2
    at_top = grip.__class__(grip.x(), top)
    # Picked up, the row lifts off and follows the mouse; the others make room as it goes.
    send(QEvent.Type.MouseButtonPress, grip, left, left)
    assert lst._ghost is not None and lst._ghost.isVisible()
    send(QEvent.Type.MouseMove, at_top, none, left)
    assert names() == ["Charlie", "Alpha", "Bravo"]
    assert service.commands.sequences[0].name == "Alpha"  # nothing saved until it's dropped
    # Esc puts it back where it was.
    qapp.sendEvent(
        lst, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    )
    assert names() == ["Alpha", "Bravo", "Charlie"] and lst._ghost is None
    send(QEvent.Type.MouseButtonRelease, at_top, left, none)
    assert [s.name for s in service.commands.sequences] == ["Alpha", "Bravo", "Charlie"]
    # Again, and let go: that order is kept.
    send(QEvent.Type.MouseButtonPress, grip, left, left)
    send(QEvent.Type.MouseMove, at_top, none, left)
    send(QEvent.Type.MouseButtonRelease, at_top, left, none)
    assert lst._ghost is None
    assert [s.name for s in service.commands.sequences] == ["Charlie", "Alpha", "Bravo"]
    assert [lst.topLevelItem(i).text(0) for i in range(3)] == ["Charlie", "Alpha", "Bravo"]
    assert len(lst.selectedItems()) <= 1 and not reloads
    tab.search.setText("alp")
    assert not lst.can_drag()
    tab.close()


def test_record_tick_steps_then_delete_them_all_at_once(qapp, service):
    from PySide6.QtCore import Qt

    from dudecmd.sequences import recorder
    from dudecmd.system.events import HookEvent
    from dudecmd.ui.record_dialog import CHECK, RecordDialog

    dlg = RecordDialog(service, room=10)
    events = []
    for n, scan in enumerate((0x11, 0x10, 0x11, 0x10)):  # W Q W Q, quick taps
        events += [HookEvent("key", True, n * 0.5, scan=scan)]
        events += [HookEvent("key", False, n * 0.5 + 0.1, scan=scan)]
    dlg.events = events
    dlg.show_presses(recorder.presses(events, 3.0))
    assert dlg.list.topLevelItemCount() == 4
    assert not dlg.delete_btn.isEnabled() and dlg.delete_btn.text() == "Delete Steps"
    for row in (1, 3):
        dlg.list.topLevelItem(row).setCheckState(CHECK, Qt.CheckState.Checked)
    assert dlg.delete_btn.isEnabled() and dlg.delete_btn.text() == "Delete 2 Steps"
    dlg.delete_btn.click()
    assert dlg.list.topLevelItemCount() == 2
    assert [r.press.token for r in dlg.recorded] == ["w", "w"]
    assert dlg.delete_btn.text() == "Delete Steps"


def test_sequence_groups_are_saved_and_kept_tidy():
    """Each sequence can name a group; the set keeps the groups in order, matches names
    with any capitals, and a group only a sequence names is added at the bottom."""
    from dudecmd.store.commands import CommandSet

    cs = CommandSet()
    a, b, c = (cs.add_sequence(n) for n in ("Alpha", "Bravo", "Charlie"))
    assert cs.ensure_group("  Combat   Ready ") == "Combat Ready"
    assert cs.ensure_group("combat ready") == "Combat Ready" and cs.sequence_groups == [
        "Combat Ready"
    ]
    assert cs.new_group() == "New Folder" and cs.new_group() == "New Folder 2"
    b.group = "Combat Ready"
    assert [s.name for s in cs.grouped_sequences()] == ["Alpha", "Charlie", "Bravo"]
    assert not cs.rename_group("New Folder", "COMBAT READY")  # another group has it
    assert not cs.rename_group("New Folder", "   ")
    assert cs.rename_group("Combat Ready", "Dogfight") and b.group == "Dogfight"
    data = cs.to_json()
    assert data["sequence_groups"] == ["Dogfight", "New Folder", "New Folder 2"]
    data["sequences"][2]["group"] = "Mining"  # named by a sequence only
    back = CommandSet.from_json(data)
    assert back.sequence_groups == ["Dogfight", "New Folder", "New Folder 2", "Mining"]
    assert [s.group for s in back.sequences] == ["", "Dogfight", "Mining"]
    back.remove_group("Dogfight")  # its sequences stay, in no group
    assert back.sequence("s_02").group == "" and "Dogfight" not in back.sequence_groups
    assert "sequence_groups" not in CommandSet().to_json()  # nothing new in old files
    assert "group" not in a.to_json()


def test_shared_sequences_keep_their_group():
    from dudecmd.store.commands import CommandSet
    from dudecmd.store.share import export_sequences, import_sequences

    mine = CommandSet()
    seq = mine.add_sequence("Hornet Takeoff")
    seq.group = mine.ensure_group("Flight")
    loose = mine.add_sequence("Stealth")
    data = export_sequences([seq, loose])
    theirs = CommandSet()
    theirs.ensure_group("FLIGHT")  # theirs has the group already, spelled their way
    result = import_sequences(data, theirs)
    assert [s.group for s in result.added] == ["FLIGHT", ""]
    fresh = CommandSet()
    import_sequences(data, fresh)
    assert fresh.sequence_groups == ["Flight"]


def test_sequence_groups_fold_drag_and_move(service, qapp):
    """Headings fold (and stay folded), a sequence dragged just under a folded heading
    joins that group and the group opens to show it, a heading dragged by its grip moves
    the whole group, search opens every group with a match, and Undo brings back a
    deleted group."""
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.history import History
    from dudecmd.ui.sequences_tab import SequencesTab, is_end, is_heading

    tab = SequencesTab(service, Bridge(service))
    history = History(service)
    history.restored.connect(tab.after_undo)
    cs = service.commands
    a, b, c, d = (cs.add_sequence(n) for n in ("Alpha", "Bravo", "Charlie", "Delta"))
    tab.refresh()
    tab.resize(800, 700)
    tab.show()
    qapp.processEvents()
    lst = tab.list
    reloads = []
    service.pipeline.reload_phrases = lambda *a, **k: reloads.append(1)
    tab.move_to_group([b, c], "Combat")
    tab.move_to_group([d], "Mining")

    def rows():
        return [
            f"#{it.text(0)}" if is_heading(it) else "]" if is_end(it) else it.text(0)
            for it in lst.items()
            if not it.isHidden()
        ]

    assert rows() == ["Alpha", "#Combat", "Bravo", "Charlie", "]", "#Mining", "Delta", "]"]
    lst.toggle(tab._heading("Mining"))
    assert rows() == ["Alpha", "#Combat", "Bravo", "Charlie", "]", "#Mining", "]"]
    assert service.config["ui"]["folded_sequence_groups"] == ["Mining"]
    tab.refresh()
    assert rows()[-2:] == ["#Mining", "]"]  # still folded after a refresh

    vp = lst.viewport()
    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton

    def send(kind, pos, button, buttons):
        p = QPointF(pos)
        ev = QMouseEvent(
            kind, p, vp.mapToGlobal(p), button, buttons, Qt.KeyboardModifier.NoModifier
        )
        qapp.sendEvent(vp, ev)

    def drag(item, to_y):
        grip = lst.grip_of(item).center()
        send(QEvent.Type.MouseButtonPress, grip, left, left)
        send(QEvent.Type.MouseMove, QPoint(grip.x(), grip.y() + 5), none, left)
        send(QEvent.Type.MouseMove, QPoint(grip.x(), to_y), none, left)
        send(QEvent.Type.MouseButtonRelease, QPoint(grip.x(), to_y), left, none)

    # Alpha, let go between the folded Mining heading and its bottom edge, joins Mining
    # at the end. (Alpha is lifted off the top, so the rows under it move up a row.)
    alpha = lst.items()[0]
    mining = lst.visualItemRect(tab._heading("Mining"))
    drag(alpha, mining.bottom() - 30)
    assert a.group == "Mining" and [s.name for s in cs.grouped_sequences()][-2:] == [
        "Delta",
        "Alpha",
    ]
    opened = ["#Combat", "Bravo", "Charlie", "]", "#Mining", "Delta", "Alpha", "]"]
    assert rows() == opened
    assert tab.editor.seq is a and tab.editor.group.currentText() == "Mining"
    # The Mining heading, dragged above Combat, takes its sequences with it.
    drag(tab._heading("Mining"), lst.visualItemRect(tab._heading("Combat")).top() + 2)
    assert cs.sequence_groups == ["Mining", "Combat"]
    assert rows() == ["#Mining", "Delta", "Alpha", "]", "#Combat", "Bravo", "Charlie", "]"]
    assert not reloads  # moving things around doesn't reload the speech phrases

    # The editor's Group drop-down moves the sequence too.
    tab._select(b.id)
    tab.editor.group.setCurrentIndex(tab.editor.group.findData(""))
    tab.editor.group.activated.emit(tab.editor.group.currentIndex())
    assert b.group == "" and rows()[0] == "Bravo"
    # A new sequence goes at the bottom, in no folder, whatever is picked.
    tab._select(d.id)
    tab.new_sequence()
    assert [s.name for s in cs.sequences if s.group == "Mining"] == ["Delta", "Alpha"]
    assert cs.top_level()[-1] == ("s", cs.sequences[-1].id)

    # Searching opens every group with a match and hides the rest; no dragging then.
    lst.toggle(tab._heading("Combat"))
    tab.search.setText("charl")
    assert rows() == ["#Combat", "Charlie", "]"] and not lst.can_drag()
    tab.search.clear()
    assert "Charlie" not in rows()  # folded again

    # Renaming a heading renames the group.
    head = tab._heading("Combat")
    head.setText(0, "Dogfight")
    qapp.processEvents()
    assert c.group == "Dogfight" and cs.sequence_groups == ["Mining", "Dogfight"]
    assert service.config["ui"]["folded_sequence_groups"] == ["Dogfight"]

    # Deleting a group keeps its sequences; Undo brings the group back.
    tab.delete_group("Dogfight")
    assert c.group == "" and cs.sequence_groups == ["Mining"] and cs.sequence(c.id)
    history.undo()
    assert cs.sequence_groups == ["Mining", "Dogfight"] and cs.sequence(c.id).group == "Dogfight"
    tab.close()


def test_holding_a_sequence_over_a_folded_group_opens_it(service, qapp):
    """Held over a folded heading, the heading lights up; after 1.5 s the group opens so
    the sequence can go anywhere in it. Moving off first, or letting go, cancels."""
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.sequences_tab import SequenceList, SequenceRow, SequencesTab

    assert SequenceList.OPEN_MS == 1500
    tab = SequencesTab(service, Bridge(service))
    cs = service.commands
    a, b, c = (cs.add_sequence(n) for n in ("Alpha", "Bravo", "Charlie"))
    tab.move_to_group([b, c], "Mining")
    tab.resize(800, 700)
    tab.show()
    qapp.processEvents()
    lst = tab.list
    head = tab._heading("Mining")
    lst.toggle(head)
    vp = lst.viewport()
    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton

    def send(kind, pos, button, buttons):
        p = QPointF(pos)
        ev = QMouseEvent(
            kind, p, vp.mapToGlobal(p), button, buttons, Qt.KeyboardModifier.NoModifier
        )
        qapp.sendEvent(vp, ev)

    grip = SequenceRow.grip_rect(lst.visualItemRect(lst.items()[0])).center()
    send(QEvent.Type.MouseButtonPress, grip, left, left)
    send(QEvent.Type.MouseMove, QPoint(grip.x(), grip.y() + 5), none, left)
    over = lst.visualItemRect(head).center().y()
    send(QEvent.Type.MouseMove, QPoint(grip.x(), over), none, left)
    assert lst._waiting is head and lst._open.isActive() and lst.is_folded(head)
    lst._open.timeout.emit()  # 1.5 s later
    assert not lst.is_folded(head) and lst._waiting is None
    assert service.config["ui"].get("folded_sequence_groups") == []
    # Into the open group, between Bravo and Charlie.
    charlie = next(it for it in lst.items() if it.text(0) == "Charlie")
    for _ in range(2):  # the rows slide as the spot moves: follow Charlie until it settles
        to = QPoint(grip.x(), lst.visualItemRect(charlie).top() + lst._grab_dy)
        send(QEvent.Type.MouseMove, to, none, left)
    send(QEvent.Type.MouseButtonRelease, to, left, none)
    assert [s.name for s in cs.grouped_sequences()] == ["Bravo", "Alpha", "Charlie"]
    assert a.group == "Mining" and not lst._open.isActive()
    tab.close()


def test_folders_can_sit_anywhere_among_loose_sequences(service, qapp):
    """A folder dragged by its heading can land between two loose sequences, a deleted
    folder leaves its sequences where it was, and the order is kept in the file."""
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    from dudecmd.store.commands import CommandSet
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.sequences_tab import SequencesTab

    tab = SequencesTab(service, Bridge(service))
    cs = service.commands
    a, b, c = (cs.add_sequence(n) for n in ("Alpha", "Bravo", "Charlie"))
    tab.move_to_group([c], "Mining")
    assert cs.top_level() == [("s", a.id), ("s", b.id), ("g", "Mining")]
    tab.resize(800, 700)
    tab.show()
    qapp.processEvents()
    lst = tab.list
    vp = lst.viewport()
    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton

    def send(kind, pos, button, buttons):
        p = QPointF(pos)
        ev = QMouseEvent(
            kind, p, vp.mapToGlobal(p), button, buttons, Qt.KeyboardModifier.NoModifier
        )
        qapp.sendEvent(vp, ev)

    head = tab._heading("Mining")
    grip = lst.grip_of(head).center()
    grab = grip.y() - lst.visualItemRect(head).top()
    alpha = lst.visualItemRect(lst.items()[0])
    to_y = alpha.top() + alpha.height() + grab  # its top on the gap under Alpha
    send(QEvent.Type.MouseButtonPress, grip, left, left)
    send(QEvent.Type.MouseMove, QPoint(grip.x(), grip.y() - 5), none, left)
    send(QEvent.Type.MouseMove, QPoint(grip.x(), to_y), none, left)
    send(QEvent.Type.MouseButtonRelease, QPoint(grip.x(), to_y), left, none)
    assert cs.top_level() == [("s", a.id), ("g", "Mining"), ("s", b.id)]
    assert c.group == "Mining" and a.group == b.group == ""
    assert [s.name for s in cs.grouped_sequences()] == ["Alpha", "Charlie", "Bravo"]
    back = CommandSet.from_json(cs.to_json())
    assert back.top_level() == cs.top_level()
    # Deleting the folder leaves Charlie where the folder was.
    tab.delete_group("Mining")
    assert cs.top_level() == [("s", a.id), ("s", c.id), ("s", b.id)]
    tab.close()


def test_an_old_file_shows_loose_sequences_above_folders():
    from dudecmd.store.commands import CommandSet

    data = {
        "sequences": [
            {"id": "s_01", "name": "A", "group": "Mining"},
            {"id": "s_02", "name": "B"},
        ],
        "sequence_groups": ["Mining"],
    }
    cs = CommandSet.from_json(data)
    assert cs.top_level() == [("s", "s_02"), ("g", "Mining")]
    new = cs.add_sequence("C")  # a new loose one lands after the last loose one
    assert cs.top_level() == [("s", "s_02"), ("s", new.id), ("g", "Mining")]


def test_steps_drag_with_the_lists_own_drag(qapp, service):
    """Dragging a step moves it without Qt's drag and drop (the system's drag loop
    stalls on Windows); the line shows where it lands, and Escape puts it back."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from dudecmd.ui.sequences_tab import SequenceEditor

    ed = SequenceEditor(service)
    seq = Sequence("s1", "S", ["go"], [])
    seq.steps = [SequenceStep(WAIT_STEP, wait_ms=100 * (i + 1)) for i in range(5)]
    service.commands.sequences.append(seq)
    ed.resize(600, 900)
    ed.show()
    ed.show_sequence(seq)
    lst = ed.steps
    assert lst.dragDropMode() == lst.DragDropMode.NoDragDrop
    vp = lst.viewport()

    def mid(row):
        return lst.visualItemRect(lst.item(row)).center()

    def drag(row, to: QPoint, *, cancel=False):
        QTest.mousePress(vp, Qt.MouseButton.LeftButton, pos=mid(row))
        for k in range(1, 6):
            p = mid(row) + (to - mid(row)) * k / 5
            QTest.mouseMove(vp, QPoint(int(p.x()), int(p.y())))
        assert lst.drop_y is not None
        if cancel:
            QTest.keyClick(lst, Qt.Key.Key_Escape)
        QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, pos=to)

    below_last = lst.visualItemRect(lst.item(4)).bottom() - 1
    drag(0, QPoint(mid(4).x(), below_last))  # the first step to the end
    assert [s.wait_ms for s in seq.steps] == [200, 300, 400, 500, 100]
    assert lst.currentRow() == 4 and lst.drop_y is None
    drag(4, QPoint(mid(0).x(), lst.visualItemRect(lst.item(0)).top() + 1), cancel=True)
    assert [s.wait_ms for s in seq.steps] == [200, 300, 400, 500, 100]  # Escape: no move
    ed.close()


def test_a_key_press_step_can_be_added_and_changed(service, qapp, monkeypatch):
    """Key Press: any key, pressed as it is. Esc counts as a key there (Cancel cancels)."""
    from dudecmd.store.commands import GENERIC
    from dudecmd.triggers.capture import CaptureState
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.sequences_tab import SequencesTab

    tab = SequencesTab(service, Bridge(service))
    tab.new_sequence()
    seq = service.commands.sequences[0]
    ed = tab.editor
    keys = iter(["lshift+f2", "escape"])
    monkeypatch.setattr(ed, "_pick_key", lambda _title: _choice(next(keys)))
    ed._add_key()
    (st,) = seq.steps
    assert (st.action_id, st.bind_choice) == (GENERIC, "keyboard:lshift+f2")
    ed.steps.setCurrentRow(0)
    assert ed.key_row.isVisibleTo(ed) and ed.key_text.text() == "Left Shift + F2"
    assert not ed.bind_row.isVisibleTo(ed)
    assert "Press Left Shift + F2" in ed.steps.item(0).text()
    ed._change_key()
    assert seq.steps[0].bind_choice == "keyboard:escape"
    plan = plan_sequence(seq, service.index.actions, {})
    assert plan.steps[0].plan is not None  # it can be pressed
    # Any key step can be held down for the steps after it, and let go later.
    ed.steps.setCurrentRow(0)
    assert ed.press_how_row.isVisibleTo(ed)
    ed.press_how.setCurrentIndex(ed.press_how.findData("down"))
    assert seq.steps[0].held == "down" and "Hold Down: Press Esc" in ed.steps.item(0).text()
    assert ed.step_title.text() == "Hold Down: Press Esc" and not ed.hold_row.isVisibleTo(ed)
    # Click At and Slide can be added by hand too, then placed with the numbers.
    from dudecmd.store.commands import CLICK_STEP, SLIDE_STEP

    ed._add_mouse_step(CLICK_STEP)
    ed._add_mouse_step(SLIDE_STEP)
    assert [st.type for st in seq.steps[1:]] == [CLICK_STEP, SLIDE_STEP]
    assert seq.steps[2].x2 == seq.steps[2].x + 200
    assert ed.mouse_box.isVisibleTo(ed)
    # Capturing: Esc cancels a hotkey, but is the key itself for a Key Press.
    got = []
    CaptureState(got.append).key(0x01, False, True)
    CaptureState(got.append, escape_cancels=False).key(0x01, False, True)
    assert got == [None, "escape"]


def _choice(trigger: str) -> str:
    from dudecmd.pipeline import key_choice

    *mods, token = trigger.split("+")
    return key_choice(token, mods)


def test_a_sequence_can_run_for_15_minutes():
    from dudecmd.store.commands import RUNTIME_LIMIT, duration_text

    assert MAX_RUNTIME_MS == 15 * 60_000 and RUNTIME_LIMIT == "15 minutes"
    assert duration_text(12_450) == "12.4 s" or duration_text(12_450) == "12.5 s"
    assert duration_text(250_000) == "4 min 10 s"
    assert duration_text(60_000) == "1 minute"


def test_a_joystick_contract_board_key_starts_the_joystick_watch(service, monkeypatch):
    """A joystick button bound only to the Contract Board key still gets the joysticks
    watched (it used to need another joystick hotkey too)."""
    from dudecmd.triggers import joystick

    started = []

    class Source:
        def __init__(self, router):
            self.hub = type("Hub", (), {"error": ""})()

        def start(self):
            started.append(True)

        def stop(self):
            pass

    monkeypatch.setattr(joystick, "JoystickTriggerSource", Source)
    service.config["behavior"]["contract_board_hotkeys"] = ["joy:0300abcd:1:5:Stick"]
    service.start_triggers()
    assert started == [True]
    if service.source is not None:
        service.source.stop()


def test_dropping_a_sequence_into_a_folder_keeps_your_place(service, qapp):
    """A drop rebuilds the list, but it stays scrolled where it was (DESIGN.md, Keep
    your place, always): no jump back to the top."""
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.sequences_tab import SequencesTab

    tab = SequencesTab(service, Bridge(service))
    cs = service.commands
    seqs = [cs.add_sequence(f"Sequence {i:02d}") for i in range(40)]
    tab.move_to_group([seqs[21]], "Mining")
    top = [e for e in cs.top_level() if e != ("g", "Mining")]
    top.insert(21, ("g", "Mining"))  # the folder in the middle, right under Sequence 20
    cs.set_layout(top)
    tab.refresh()
    tab.resize(800, 500)
    tab.show()
    qapp.processEvents()
    bar = tab.list.verticalScrollBar()
    tab.list.scrollToItem(tab._heading("Mining"), tab.list.ScrollHint.PositionAtCenter)
    qapp.processEvents()
    where = bar.value()
    assert where > 0
    rows = [(s.id, s.group) for s in cs.sequences]
    pick = next(i for i, (sid, _g) in enumerate(rows) if sid == seqs[20].id)
    rows[pick] = (seqs[20].id, "Mining")  # Sequence 20 let go inside the folder
    tab._moved(rows)
    for _ in range(5):
        qapp.processEvents()
    assert seqs[20].group == "Mining"
    assert bar.value() == where  # not moved at all: the dropped row was already in view
    tab.close()
