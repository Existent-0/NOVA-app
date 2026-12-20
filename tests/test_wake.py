"""Open Mic wake phrase: only what follows it counts, with a grace window to try again."""

from __future__ import annotations

import copy
import time

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from test_ui import qapp, service  # noqa: F401
from test_voice import index, make_pipeline  # noqa: F401

from dudecmd.matching.wake import split_wake
from dudecmd.pipeline import EXECUTE, LISTENING, REJECT, WAKE_TRIES
from dudecmd.store.commands import Command, CommandSet
from dudecmd.triggers.joystick import trigger_label

GEAR = "ship_general/v_toggle_gear"
DESTRUCT = "ship_general/v_self_destruct"


def hear(p, text):
    """Open Mic hears an utterance."""
    p.engine.text = text
    return p.process(np.zeros(16000, np.float32), 0.0, open_mic=True)


def setup(index, tmp_path, wake="computer", grace=6.0):  # noqa: F811
    cs = CommandSet(
        [Command("c1", GEAR, ["landing gear"]), Command("c2", DESTRUCT, ["self destruct"])]
    )
    p, sender, fb = make_pipeline(index, "", cs, tmp_path)
    fb.prompt = lambda: fb.played.append("prompt")
    p.on_prompt = lambda _text: None
    states = []
    p.on_state = states.append
    p.wake_phrases = [wake] if isinstance(wake, str) and wake else list(wake or [])
    p.wake_grace_s = grace
    p.reload_phrases()
    return p, sender, fb, states


def test_split_wake_is_forgiving_about_spelling():
    assert split_wake("Computer, landing gear.", "computer") == (True, "landing gear")
    assert split_wake("Hey, ship. Landing gear", "hey ship") == (True, "landing gear")
    assert split_wake("hey ships landing gear", "hey ship") == (True, "landing gear")
    assert split_wake("Um, computer landing gear", "computer") == (True, "landing gear")
    assert split_wake("okay computer gear", "okay computer") == (True, "gear")
    assert split_wake("Computer.", "computer") == (True, "")
    assert split_wake("landing gear", "computer")[0] is False
    assert split_wake("I compute the landing gear", "computer")[0] is False


def test_only_what_follows_the_wake_phrase_runs(index, tmp_path):  # noqa: F811
    p, sender, fb, _ = setup(index, tmp_path)
    d = hear(p, "landing gear")  # no wake phrase: not for us, no sound, nothing logged
    assert d.kind == REJECT and p._exec_q.empty() and fb.played == []
    d = hear(p, "computer, landing gear")
    assert d.kind == EXECUTE and not p._exec_q.empty()
    assert p.engine.vocab[0] == "computer"  # the speech model is told about the wake phrase


def test_wake_phrase_alone_then_the_command(index, tmp_path):  # noqa: F811
    p, sender, fb, states = setup(index, tmp_path)
    hear(p, "computer")
    assert fb.played == ["prompt"] and states[-1] == LISTENING
    assert hear(p, "landing gear").kind == EXECUTE
    p._exec_q.get_nowait()
    # Once it ran, the wake phrase is needed again.
    assert hear(p, "landing gear").kind == REJECT and p._exec_q.empty()


def test_a_miss_can_be_retried_without_the_wake_phrase(index, tmp_path):  # noqa: F811
    p, sender, fb, _ = setup(index, tmp_path)
    hear(p, "computer, banana split")
    assert fb.played[-1] == "repeat"  # it was talking to us, so say "say again"
    assert hear(p, "landing gear").kind == EXECUTE


def test_grace_runs_out(index, tmp_path):  # noqa: F811
    p, sender, fb, _ = setup(index, tmp_path, grace=0.05)
    hear(p, "computer, banana split")
    time.sleep(0.1)
    assert hear(p, "landing gear").kind == REJECT and p._exec_q.empty()


def test_only_a_few_tries(index, tmp_path):  # noqa: F811
    p, sender, fb, _ = setup(index, tmp_path)
    hear(p, "computer, banana split")
    for _ in range(WAKE_TRIES - 1):
        hear(p, "banana split")
    assert hear(p, "landing gear").kind == REJECT  # out of tries: needs the wake phrase


def test_confirm_works_after_the_wake_phrase(index, tmp_path):  # noqa: F811
    p, sender, fb, _ = setup(index, tmp_path)
    p.confirm_ids = {DESTRUCT}
    p.reload_phrases()
    hear(p, "computer, self destruct")
    assert p._exec_q.empty()
    hear(p, "computer, self destruct, confirm")
    assert not p._exec_q.empty()


def test_wake_phrase_uses_normal_sensitivity(index, tmp_path):  # noqa: F811
    p, sender, fb, _ = setup(index, tmp_path)
    d = hear(p, "computer landin gear")  # under Open Mic's 90%, fine for the normal preset
    assert d.kind == EXECUTE


def test_without_a_wake_phrase_open_mic_is_unchanged(index, tmp_path):  # noqa: F811
    p, sender, fb, _ = setup(index, tmp_path, wake="")
    assert hear(p, "landing gear").kind == EXECUTE


def test_wake_phrase_is_opt_in():
    from dudecmd.store.config import DEFAULTS, active_wake_phrases

    assert DEFAULTS["push_to_talk"]["wake_enabled"] is False
    # Phrases typed in but not switched on do nothing; switched on, they're used.
    assert active_wake_phrases({"wake_enabled": False, "wake_phrases": ["computer"]}) == []
    on = {"wake_enabled": True, "wake_phrases": [" hey  ship ", "", "Computer", "computer"]}
    assert active_wake_phrases(on) == ["hey ship", "Computer"]
    assert active_wake_phrases({"wake_enabled": True, "wake_phrases": []}) == []


def test_several_wake_phrases(index, tmp_path):  # noqa: F811
    from dudecmd.matching.wake import split_wake_any

    wakes = ["computer", "ship", "hey ship"]
    assert split_wake_any("Ship, landing gear", wakes) == (True, "landing gear")
    assert split_wake_any("hey ship landing gear", wakes) == (True, "landing gear")
    assert split_wake_any("Computer landing gear", wakes) == (True, "landing gear")
    assert split_wake_any("landing gear", wakes)[0] is False
    assert split_wake_any("landing gear", [])[0] is False
    p, sender, _fb, _st = setup(index, tmp_path, wake=["computer", "jarvis"])
    assert hear(p, "Jarvis, landing gear").kind == EXECUTE
    assert hear(p, "computer self destruct").kind == EXECUTE
    assert hear(p, "landing gear").kind != EXECUTE


def test_one_saved_wake_phrase_carries_over(tmp_path):
    import json

    from dudecmd.store.config import load_config

    path = tmp_path / "config.json"
    path.write_text(json.dumps({"push_to_talk": {"wake_phrase": " hey  ship "}}))
    p = load_config(path)["push_to_talk"]
    assert p["wake_phrases"] == ["hey ship"] and "wake_phrase" not in p


def test_settings_switch_shows_the_wake_fields(qapp, service):  # noqa: F811
    from dudecmd.ui.settings import SettingsDialog

    d = SettingsDialog(service, None, "Voice")
    d.open_mic.setChecked(True)  # Open Mic: no wake phrase
    assert not d.wake_on.isChecked() and not d.wake.isEnabled()
    d.wake_on.setChecked(True)  # Voice Activated
    assert d.mode_cards["voice"].isChecked() and d.wake.isEnabled()
    d.wake.set_values([])  # NOVA ships with "nova" and "hey nova": start from none here
    d.wake.add.setText("computer,  hey ship ,,computer")
    QTest.keyClick(d.wake.add, Qt.Key.Key_Return)
    c = d.result_config()["push_to_talk"]
    assert c["wake_enabled"] is True and c["wake_phrases"] == ["computer", "hey ship"]
    d.wake.set_values([])
    d.wake.add.setText("computer, ship")
    QTest.keyClick(d.wake.add, Qt.Key.Key_Return)
    assert "ship" in d.wake_warn.text()  # short one
    d.wake_on.setChecked(False)
    c = d.result_config()["push_to_talk"]
    assert c["wake_enabled"] is False and c["wake_phrases"] == ["computer", "ship"]  # kept


def test_skip_key_works_like_saying_the_wake_phrase(index, tmp_path):  # noqa: F811
    p, sender, fb, states = setup(index, tmp_path)
    assert p.wake_now()
    assert fb.played == ["prompt"] and states[-1] == LISTENING
    d = hear(p, "landing gear")  # no wake phrase needed now
    assert d.kind == EXECUTE
    p2, _s, fb2, _st = setup(index, tmp_path, wake="")
    assert not p2.wake_now() and fb2.played == []  # no wake phrase: nothing to skip


def test_service_ignores_the_skip_key_when_open_mic_is_off(service, monkeypatch):  # noqa: F811
    calls = []
    monkeypatch.setattr(service.pipeline, "wake_now", lambda: calls.append(1))
    service._detector = None
    service.skip_wake_phrase()
    assert calls == []


def test_a_quick_push_to_talk_tap_skips_the_wake_phrase(service, monkeypatch):  # noqa: F811
    import dudecmd.service as svc

    woke = []
    monkeypatch.setattr(service.pipeline, "wake_now", lambda: woke.append(1))
    service.pipeline.wake_phrases = ["computer"]
    service._detector = object()  # Open Mic is on
    monkeypatch.setattr(service, "_open_mic_may_listen", lambda: True)
    clock = [100.0]
    monkeypatch.setattr(svc.time, "perf_counter", lambda: clock[0])
    service._ptt_down_at = 100.0
    clock[0] = 100.1  # let go after 100 ms: a tap
    assert service._wake_tap() and woke == [1]
    clock[0] = 101.5  # held for 1.5 s: talking as usual
    assert not service._wake_tap() and woke == [1]
    service.pipeline.wake_phrases = []  # no wake phrase: a tap is just a tap
    clock[0] = 100.1
    assert not service._wake_tap()


def test_talk_triggers_follow_the_mode():
    from dudecmd.store.config import DEFAULTS, talk_mode, talk_triggers

    c = copy.deepcopy(DEFAULTS)
    p = c["push_to_talk"]
    p["triggers"] = ["capslock"]
    assert talk_triggers(c) == ["capslock"]
    assert talk_mode(c) == "ptt"
    assert p["wake_phrases"] == ["nova", "hey nova"]  # NOVA answers to its name
    p["wake_phrases"] = []
    p["open_mic"] = True  # plain Open Mic has no key at all
    assert talk_mode(c) == "open" and talk_triggers(c) == []
    p["wake_enabled"] = True  # no wake phrase yet: still plain Open Mic
    assert talk_mode(c) == "open" and talk_triggers(c) == []
    p["wake_phrases"] = ["computer"]  # Voice Activated: the override key is the usual one...
    assert talk_mode(c) == "voice" and talk_triggers(c) == ["capslock"]
    p["open_mic_triggers"] = ["f10"]  # ...unless it has its own...
    assert talk_triggers(c) == ["f10"]
    p["open_mic_ptt"] = False  # ...or it's turned off
    assert talk_triggers(c) == []
    p["open_mic"] = False  # Push-to-Talk mode never uses the override key
    assert talk_triggers(c) == ["capslock"]


def test_talking_page_modes_and_override_key(service, qapp):  # noqa: F811
    from dudecmd.ui.settings import SettingsDialog

    service.config["push_to_talk"]["triggers"] = ["capslock"]
    d = SettingsDialog(service, None, "Dictation")
    d.show()
    row = d.pages["Voice"]
    modes = d.mode_cards
    assert modes["ptt"].isChecked() and not d.open_mic.isChecked()
    # A group the mode doesn't use is grayed out, never hidden.
    assert not d.ptt_group.is_dim() and d.open_group.is_dim()
    assert d.open_group.isVisible() and not d.om_change.isEnabled()
    modes["open"].click()
    assert d.open_mic.isChecked() and not d.wake_on.isChecked()
    assert d.ptt_group.is_dim() and not d.open_group.is_dim()
    assert not d.wake_row.isVisible()  # wake phrases are Voice Activated's
    # Voice Activated uses both: the wake phrase, and push-to-talk to skip it.
    modes["voice"].click()
    assert d.open_mic.isChecked() and d.wake_on.isChecked()
    assert not d.ptt_group.is_dim() and not d.open_group.is_dim()
    assert d.wake_row.isVisible() and d.wake.isEnabled() and d.om_change.isEnabled()
    d.om_ptt.setChecked(False)  # no skipping: the skip key is grayed out
    assert not d.override_row.isEnabled()
    d.om_ptt.setChecked(True)
    assert d.override_row.isEnabled()
    # The override key is the usual push-to-talk key to start with.
    main = d.triggers.texts()
    assert main and d.om_ptt.isChecked() and d.om_key.text == trigger_label(main[0])
    assert not d.om_same.isVisible()
    # A different key: kept separate, or made the key everywhere.
    d.set_open_mic_key("f9", choice="separate")
    assert d.triggers.texts() == main and d.om_key.text == "F9" and d.om_same.isVisible()
    c = d.result_config()["push_to_talk"]
    assert c["open_mic"] and c["wake_enabled"]
    assert c["open_mic_triggers"] == ["f9"] and c["triggers"] == main
    d.om_same.click()
    assert d.result_config()["push_to_talk"]["open_mic_triggers"] is None
    d.set_open_mic_key("f10", choice="everywhere")
    assert (
        d.triggers.texts() == ["f10"]
        and d.result_config()["push_to_talk"]["open_mic_triggers"] is None
    )
    # Canceled: nothing changes.
    d.set_open_mic_key("f11", choice="")
    assert d.triggers.texts() == ["f10"] and d._om_keys is None
    d.om_ptt.setChecked(False)
    assert d.result_config()["push_to_talk"]["open_mic_ptt"] is False
    # Voice Activated can't be saved without a wake phrase.
    d.wake.set_values([])
    d.nav.setCurrentRow(d.pages["General"])
    d.accept()
    assert d.isVisible() and d.nav.currentRow() == row and "wake phrase" in d.wake_warn.text()
    modes["ptt"].click()
    c = d.result_config()["push_to_talk"]
    assert not c["open_mic"] and not c["wake_enabled"]
    d.reject()


def test_a_group_the_mode_does_not_use_folds_away(service, qapp):  # noqa: F811
    from dudecmd.ui.settings import SettingsDialog

    d = SettingsDialog(service, None, "Voice")
    d.ensure_all()
    d.open_mic.setChecked(False)
    d._show_mode()
    g = d.open_group
    assert g.body.isHidden() and not g.box.isHidden()  # folded to its banner
    assert "Push-to-Talk" in g.caption.text() and not g.banner.isHidden()
    assert not d.ptt_group.body.isHidden() and d.ptt_group.banner.isHidden()


def test_a_folded_group_opens_to_look(service, qapp):  # noqa: F811
    from dudecmd.ui.settings import SettingsDialog

    d = SettingsDialog(service, None, "Voice")
    d.ensure_all()
    d.open_mic.setChecked(False)
    d._show_mode()
    g = d.open_group
    assert g.body.isHidden() and not g.fold_btn.isHidden()
    g.fold_btn.click()
    assert not g.body.isHidden() and not g.body.isEnabled()  # shown, still unavailable
    assert not g.banner.isHidden()  # stays on top, to fold it again
    g.fold_btn.click()
    assert g.body.isHidden()


def test_switches_glide_unless_motion_is_reduced(qapp):  # noqa: F811
    from PySide6.QtCore import QVariantAnimation

    from dudecmd.ui.widgets.common import MOTION
    from dudecmd.ui.widgets.settings_rows import Switch

    s = Switch("Test")
    s.show()
    MOTION["reduced"] = False
    s.setChecked(True)
    assert s._slide.state() == QVariantAnimation.State.Running and s._pos < 1.0
    s._slide.setCurrentTime(s.SLIDE_MS)
    assert s._pos == 1.0
    MOTION["reduced"] = True
    s.setChecked(False)
    assert s._slide.state() != QVariantAnimation.State.Running and s._pos == 0.0
    MOTION["reduced"] = False
    s.hide()
    s.setChecked(True)  # not on screen: no animation to watch
    assert s._pos == 1.0
