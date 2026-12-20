"""Type Text steps, and recording clicks on text and typing as text steps."""

from __future__ import annotations

from test_joined import qapp  # noqa: F401
from test_sequences import GEAR, Clock, act, actions
from test_voice import index  # noqa: F401

from dudecmd.input.base import RecordingSender
from dudecmd.input.keymap import us_char_key
from dudecmd.input.player import GUARD_FAILED
from dudecmd.ocr.engine import Line
from dudecmd.ocr.find import text_at
from dudecmd.sequences import recorder
from dudecmd.sequences.runner import plan_sequence, run_sequence
from dudecmd.sequences.type_text import run_type_step, untypable
from dudecmd.store.commands import (
    CLICK_STEP,
    CLICK_TEXT_STEP,
    MAX_TYPE_LEN,
    TYPE_STEP,
    Sequence,
    SequenceStep,
)
from dudecmd.system.events import HookEvent

US_CHARS = recorder.typed_chars(us_char_key)


def typed(s: RecordingSender) -> list[str]:
    return [op for op in s.sequence() if not op.startswith("move")]


def test_type_text_saves_and_loads_as_written():
    st = SequenceStep(TYPE_STEP, text="  o7  Hi! ", delay_after_ms=200)
    back = SequenceStep.from_json(st.to_json())
    assert (back.type, back.text, back.delay_after_ms) == (TYPE_STEP, "  o7  Hi! ", 200)
    long = SequenceStep.from_json({"type": TYPE_STEP, "text": "a\nb" + "x" * 500})
    assert long.text.startswith("a b") and len(long.text) == MAX_TYPE_LEN
    assert not long.uses_mouse


def test_type_text_presses_each_key_with_shift_for_capitals():
    st = SequenceStep(TYPE_STEP, text="Hi o7!")
    s = RecordingSender(Clock())
    status, _ = run_type_step(st, s, sleep=lambda t, a: True, char_key=us_char_key)
    assert status == "ok"
    assert typed(s) == [
        "down lshift", "down h", "up h", "up lshift",
        "down i", "up i",
        "down space", "up space",
        "down o", "up o",
        "down 7", "up 7",
        "down lshift", "down 1", "up 1", "up lshift",
    ]  # fmt: skip


def test_text_no_key_types_is_named_and_not_typed(index):  # noqa: F811
    assert untypable("café ✓ é", us_char_key) == ["é", "✓"]
    st = SequenceStep(TYPE_STEP, text="café")
    s = RecordingSender(Clock())
    status, why = run_type_step(st, s, sleep=lambda t, a: True, char_key=us_char_key)
    assert status == GUARD_FAILED and "é" in why and not s.sequence()


def test_type_text_runs_in_a_sequence_after_click_text(index):  # noqa: F811
    from test_text_steps import FakeFinder, click_text

    steps = [
        click_text(text="Search", delay_after_ms=0),
        SequenceStep(TYPE_STEP, text="ab", delay_after_ms=0),
        act(GEAR, delay_after_ms=0),
    ]
    sp = plan_sequence(Sequence("s", "S", steps=steps), actions(index), index.activation_modes)
    assert sp.steps[1].label == "Type Text “ab”" and sp.steps[1].runnable
    s = RecordingSender(Clock())
    r = run_sequence(sp, s, sleep=lambda t, a: True, finder=FakeFinder())
    assert r.ok
    ops = typed(s)
    assert ops[:2] == ["down mouse1", "up mouse1"]
    assert ops[2:6] == ["down a", "up a", "down b", "up b"]
    empty = Sequence("e", "E", steps=[SequenceStep(TYPE_STEP, text="")])
    assert plan_sequence(empty, {}, {}).steps[0].problem == "no text to type"


def line(text, x, y, w=200, h=30, score=0.95):
    return Line(text, score, (x, y, w, h))


def test_a_click_on_text_picks_that_line_if_it_is_the_only_one():
    lines = [
        line("CONTRACTS", 0, 0, 1000, 600),  # a big panel the button sits in
        line("Accept Contract", 800, 500),
        line("Decline", 500, 500),
        line("Reward: 25,000", 100, 100),
    ]
    assert text_at(lines, 850, 515) == "Accept Contract"  # the button, not the panel
    assert text_at(lines, 1005, 515) == "Accept Contract"  # just outside still counts
    assert text_at(lines, 300, 300) == "CONTRACTS"
    assert text_at(lines, 1500, 900) is None  # not on text
    twice = [*lines, line("Accept Contract", 800, 700)]
    assert text_at(twice, 850, 515) is None  # Click Text could pick the other one
    assert text_at([line("X", 0, 0)], 10, 10) is None  # too short to look for
    assert text_at([line("y" * 80, 0, 0)], 10, 10) is None  # too long


SCAN = {"a": 0x1E, "b": 0x30, "h": 0x23, "i": 0x17, "lshift": 0x2A, "enter": 0x1C, "f": 0x21}


def key(name, down, t):
    return HookEvent("key", down, t, scan=SCAN[name])


def mouse(down, t, x=100, y=200):
    return HookEvent("mouse", down, t, button=1, x=x, y=y)


def tap(name, t):
    return [key(name, True, t), key(name, False, t + 0.05)]


def test_typing_after_a_click_becomes_one_type_text_step():
    events = [
        mouse(True, 0.0),
        mouse(False, 0.05),
        key("lshift", True, 0.3),
        *tap("h", 0.32),
        key("lshift", False, 0.4),
        *tap("i", 0.5),
        *tap("enter", 0.8),
        *tap("f", 1.5),  # a game key later: not typing
    ]
    rows = recorder.build(recorder.presses(events), [])
    rows = recorder.merge_typing(rows, US_CHARS)
    assert [r.kind for r in rows] == [CLICK_STEP, TYPE_STEP, "press", "press"]
    assert rows[1].text == "Hi" and rows[2].press.token == "enter"
    assert rows[2].generic and not rows[3].generic  # Enter sends it, pressed as it is
    rows[3].generic = True
    steps = recorder.to_steps(rows)
    assert [s.type for s in steps] == [CLICK_STEP, TYPE_STEP, "action", "action"]
    assert steps[1].text == "Hi"
    # One character after a click is more likely a game key: left alone.
    one = recorder.merge_typing(
        recorder.build(recorder.presses([mouse(True, 0), mouse(False, 0.05), *tap("f", 0.3)]), []),
        US_CHARS,
    )
    assert [r.kind for r in one] == [CLICK_STEP, "press"]


def test_a_recorded_click_on_text_becomes_click_text():
    rows = recorder.build(recorder.presses([mouse(True, 0.0), mouse(False, 0.05)]), [])
    rows[0].text, rows[0].as_text = "Accept Contract", True
    st = recorder.to_steps(rows)[0]
    assert (st.type, st.text) == (CLICK_TEXT_STEP, "Accept Contract") and st.wait_ms >= 1000
    rows[0].as_text = False  # picked Click At instead
    st = recorder.to_steps(rows)[0]
    assert (st.type, st.x, st.y) == (CLICK_STEP, 100, 200)
    assert st.caption == "Accept Contract"  # named after the text under it


def test_the_record_dialog_offers_click_text_and_typing(qapp, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    from dudecmd.service import VoiceService
    from dudecmd.store.config import load_config
    from dudecmd.ui.record_dialog import RecordDialog

    s = VoiceService(load_config())
    s.config["screen"]["enabled"] = False  # as where the screen can't be read
    dlg = RecordDialog(s, room=30)
    assert not dlg.click_text.isEnabled()  # OCR is off
    dlg.events = [
        mouse(True, 1.0),
        mouse(False, 1.05),
        *tap("a", 1.3),
        *tap("b", 1.4),
    ]
    dlg._texts = {1.0: "Search"}
    dlg.click_text.setEnabled(True)
    dlg.click_text.setChecked(True)
    dlg.show_presses(recorder.presses(dlg.events))
    assert [dlg._key_text(r) for r in dlg.recorded] == ["Left Click", "Typing"]
    box = dlg.list.itemWidget(dlg.list.topLevelItem(0), 3)
    assert box.currentText() == "Click Text “Search”"
    assert [st.type for st in dlg.steps()] == [CLICK_TEXT_STEP, TYPE_STEP]
    box.setCurrentIndex(1)  # Click At the spot instead
    assert dlg.steps()[0].type == CLICK_STEP


def test_mouse_step_captions_are_kept_and_shown(qapp, tmp_path, monkeypatch):  # noqa: F811
    """A Click At step can carry a caption like "Restock": saved, shown in the step
    list, and editable, without changing where it clicks."""
    from dudecmd.sequences.mouse import describe
    from dudecmd.store.commands import MAX_CAPTION_LEN, SequenceStep

    st = SequenceStep(CLICK_STEP, x=812, y=440, caption="Restock")
    assert describe(st) == "Click At 812, 440 (Restock)"
    back = SequenceStep.from_json(st.to_json())
    assert back.caption == "Restock" and (back.x, back.y) == (812, 440)
    assert "caption" not in SequenceStep(CLICK_STEP, x=1, y=2).to_json()
    long = SequenceStep.from_json({"type": CLICK_STEP, "x": 1, "y": 2, "caption": "a " * 80})
    assert len(long.caption) <= MAX_CAPTION_LEN

    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    from dudecmd.service import VoiceService
    from dudecmd.store.config import load_config
    from dudecmd.ui.sequences_tab import SequenceEditor

    service = VoiceService(load_config())
    seq = service.commands.add_sequence("Restock")
    seq.steps = [SequenceStep(CLICK_STEP, x=812, y=440)]
    ed = SequenceEditor(service)
    ed.show_sequence(seq)
    ed.steps.setCurrentRow(0)
    ed.caption.setText("Restock")
    ed.caption.textEdited.emit("Restock")
    assert seq.steps[0].caption == "Restock"
    assert "(Restock)" in ed.steps.item(0).text()
