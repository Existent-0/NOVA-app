"""Sequence text steps: Click Text and Wait for Text (Optical Character Recognition)."""

from __future__ import annotations

import numpy as np
from test_joined import qapp  # noqa: F401
from test_sequences import GEAR, Clock, act, actions
from test_voice import index  # noqa: F401

from dudecmd.input.base import RecordingSender
from dudecmd.input.player import GUARD_FAILED
from dudecmd.ocr.engine import Line
from dudecmd.ocr.find import TextFinder, best_line, match_score
from dudecmd.sequences.runner import OCR_OFF, plan_sequence, run_sequence
from dudecmd.store.commands import (
    CLICK_STEP,
    CLICK_TEXT_STEP,
    MAX_TEXT_WAIT_MS,
    WAIT_TEXT_STEP,
    Sequence,
    SequenceStep,
)


def click_text(text="Accept Contract", wait_ms=3000, **kw):
    return SequenceStep(CLICK_TEXT_STEP, text=text, wait_ms=wait_ms, **kw)


class FakeFinder:
    """Finds the text on the `found_on`th look (None: never)."""

    def __init__(self, found_on=1, at=(640, 360), ready=True):
        self.found_on, self.at, self.ready, self.looks = found_on, at, ready, []

    def find(self, text):
        self.looks.append(text)
        if self.found_on is not None and len(self.looks) >= self.found_on:
            return self.at
        return None


def test_text_steps_save_and_load():
    for st in (
        click_text(delay_after_ms=250),
        SequenceStep(WAIT_TEXT_STEP, text="Docked", wait_ms=2000),
    ):
        back = SequenceStep.from_json(st.to_json())
        assert (back.type, back.text, back.wait_ms, back.delay_after_ms) == (
            st.type,
            st.text,
            st.wait_ms,
            st.delay_after_ms,
        )
    st = SequenceStep.from_json(
        {"type": "wait_text", "text": "  Hangar   ready ", "wait_ms": 10**9}
    )
    assert st.text == "Hangar ready" and st.wait_ms == MAX_TEXT_WAIT_MS


def test_click_text_counts_as_a_mouse_step():
    steps = [click_text().to_json() for _ in range(12)]
    steps.append({"type": "click", "x": 1, "y": 1})
    steps.append({"type": "wait_text", "text": "Docked"})  # waits don't click
    seq = Sequence.from_json({"id": "s", "name": "S", "steps": steps})
    assert seq.mouse_count == 13 and seq.steps[-1].type == WAIT_TEXT_STEP


def test_text_matches_the_whole_thing_not_a_word_of_it():
    assert match_score("Accept Contract", "ACCEPT CONTRACT") == 100
    assert match_score("Accept Contract", "> Accept Contract") >= 90  # a mark beside it
    assert match_score("Accept Contract", "Accept Contracl") >= 85  # one letter misread
    assert match_score("Accept Contract", "Accept") < 85
    assert match_score("Accept", "Accept Contract Now Please") < 85
    assert match_score("Accept", "ACCEPT CONTRACT") < 85
    lines = [Line("Decline", 0.9, (0, 0, 80, 20)), Line("ACCEPT CONTRACT", 0.9, (0, 40, 200, 20))]
    assert best_line(lines, "accept contract").text == "ACCEPT CONTRACT"
    assert best_line(lines, "Hangar") is None


def test_the_finder_gives_screen_points(monkeypatch):
    from dudecmd import system

    class Engine:
        def read(self, image):
            return [Line("Request Landing", 0.95, (100, 50, 200, 30))]

    monkeypatch.setattr(
        system,
        "grab_game_window",
        lambda hide=(), area=None: (np.zeros((400, 600, 3), np.uint8), (1000, 20), (600, 400)),
    )
    f = TextFinder(lambda: Engine())
    assert f.find("request landing") == (1000 + 200, 20 + 65)
    assert f.find("Open Mobiglas") is None
    assert not TextFinder(lambda: None).ready


def test_click_text_clicks_where_the_text_is(index):  # noqa: F811
    seq = Sequence("s", "S", steps=[click_text(delay_after_ms=0), act(GEAR, delay_after_ms=0)])
    sp = plan_sequence(seq, actions(index), index.activation_modes)
    assert sp.steps[0].label == "Click Text “Accept Contract”"
    s, finder = RecordingSender(Clock()), FakeFinder(found_on=3)
    r = run_sequence(sp, s, sleep=lambda t, a: True, finder=finder)
    assert r.ok and len(finder.looks) == 3  # looked until it showed up
    assert s.sequence()[:3] == ["move 640,360", "down mouse1", "up mouse1"]
    assert "down g" in s.sequence()


def test_wait_for_text_waits_then_carries_on(index):  # noqa: F811
    wait = SequenceStep(WAIT_TEXT_STEP, text="Docked", wait_ms=3000, delay_after_ms=0)
    seq = Sequence("s", "S", steps=[wait, act(GEAR, delay_after_ms=0)])
    sp = plan_sequence(seq, actions(index), index.activation_modes)
    s = RecordingSender(Clock())
    r = run_sequence(sp, s, sleep=lambda t, a: True, finder=FakeFinder(found_on=2))
    assert r.ok and not any(o.startswith("move") for o in s.sequence())
    assert "down g" in s.sequence()


def test_text_that_never_shows_stops_the_sequence(index):  # noqa: F811
    seq = Sequence("s", "S", steps=[click_text(wait_ms=1000), act(GEAR, delay_after_ms=0)])
    sp = plan_sequence(seq, actions(index), index.activation_modes)
    t = [0.0]

    def sleep(seconds, abort):
        t[0] += seconds
        return True

    s = RecordingSender(Clock())
    r = run_sequence(sp, s, sleep=sleep, clock=lambda: t[0], finder=FakeFinder(found_on=None))
    assert r.status == GUARD_FAILED and "didn't show up" in r.reason and "step 1" in r.reason
    assert "down g" not in s.sequence()  # the rest was made for that screen: not pressed


def test_text_steps_need_ocr_on(index):  # noqa: F811
    seq = Sequence("s", "S", steps=[click_text(), act(GEAR, delay_after_ms=0)])
    sp = plan_sequence(seq, actions(index), index.activation_modes)
    for finder in (None, FakeFinder(ready=False)):
        r = run_sequence(sp, RecordingSender(Clock()), sleep=lambda t, a: True, finder=finder)
        assert r.status == GUARD_FAILED and OCR_OFF in r.reason


def test_a_text_step_with_no_text_is_skipped(index):  # noqa: F811
    seq = Sequence("s", "S", steps=[click_text(text=""), act(GEAR, delay_after_ms=0)])
    sp = plan_sequence(seq, actions(index), index.activation_modes)
    assert sp.steps[0].problem == "no text to look for"
    r = run_sequence(sp, RecordingSender(Clock()), sleep=lambda t, a: True, finder=FakeFinder())
    assert r.ok and r.skipped


def test_the_editor_adds_and_edits_a_click_text_step(qapp, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    from dudecmd.service import VoiceService
    from dudecmd.store.config import load_config
    from dudecmd.ui.sequences_tab import NOTE_ROLE, OCR_NEEDED, SequenceEditor

    s = VoiceService(load_config())
    s.config["screen"]["enabled"] = False  # as where the screen can't be read
    seq = Sequence("s", "S", phrases=["take it"])
    s.commands.sequences.append(seq)
    ed = SequenceEditor(s)
    ed.show_sequence(seq)
    from PySide6.QtWidgets import QDialog

    from dudecmd.ui.text_dialog import TextStepDialog

    def answer(dlg, text, seconds=5):
        dlg.text.setText(text)
        dlg.wait.setValue(seconds)
        return QDialog.DialogCode.Accepted if dlg.ok.isEnabled() else QDialog.DialogCode.Rejected

    monkeypatch.setattr(TextStepDialog, "exec", lambda dlg: answer(dlg, "  "))
    ed._add_text_step(CLICK_TEXT_STEP)
    assert not seq.steps  # no text: nothing to add
    monkeypatch.setattr(TextStepDialog, "exec", lambda dlg: answer(dlg, "Accept  Contract", 7))
    ed._add_text_step(CLICK_TEXT_STEP)
    st = seq.steps[-1]
    assert st.type == CLICK_TEXT_STEP and ed.text_box.isVisibleTo(ed)
    assert (st.text, st.wait_ms) == ("Accept Contract", 7000)
    assert ed.text_off.isVisibleTo(ed)  # OCR is off: it says so, with a link to Settings
    it = ed.steps.item(0)
    assert it.data(NOTE_ROLE) == OCR_NEEDED and "optical character" in ed.total.text()
    opened = []
    ed.open_settings.connect(opened.append)
    ed.steps.note_clicked.emit(0)
    assert opened == ["Optical Character Recognition"]
    ed.text_find.setText("Accept Contract")
    ed.text_find.textEdited.emit("Accept Contract")
    ed.text_wait.setValue(8)
    assert st.text == "Accept Contract" and st.wait_ms == 8000
    assert "Click Text “Accept Contract”" in ed.steps.currentItem().text()
    assert CLICK_STEP not in [x.type for x in seq.steps]
