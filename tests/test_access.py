"""Accessibility: talking, voice control, confirm, sticky holds, captions, look, keyboard."""

from __future__ import annotations

import os
import re

import numpy as np
from test_ui import qapp, service  # noqa: F401
from test_voice import index, make_pipeline  # noqa: F401

from dudecmd.matching.matcher import Matcher
from dudecmd.matching.normalize import normalize
from dudecmd.pipeline import EXECUTE, Job
from dudecmd.store.commands import Command, CommandSet, SequenceStep
from dudecmd.ui import access

GEAR = "ship_general/v_toggle_gear"
DESTRUCT = "ship_general/v_self_destruct"


def say(p, text):
    p.engine.text = text
    return p.process(np.zeros(16000, np.float32), 0.0)


def run_queued(p):
    while not p._exec_q.empty():
        job = p._exec_q.get_nowait()
        p.run_job(Job(job.decision, job.t_release))


# -- matching -----------------------------------------------------------------------------------


def test_stutter_and_hesitations_are_smoothed():
    assert normalize("la- landing gear", stutter=True) == "landing gear"
    assert normalize("gear gear down", stutter=True) == "gear down"
    assert normalize("umm er landing gear", stutter=True) == "landing gear"
    assert normalize("gear gear down") == "gear gear down"  # off: left alone


def test_strict_and_relaxed_phrases():
    m = Matcher(threshold=85)
    m.set_phrases({"a": ["landing gear"], "b": ["quantum drive"]})
    near = "landin gear"
    base = m.match(near).score
    m.set_phrases(
        {"a": ["landing gear"], "b": ["quantum drive"]}, {"a": {"landing gear": "strict"}}
    )
    assert m.needs("strict") >= 92 and m.needs("relaxed") < m.threshold
    if base < 92:
        assert not m.match(near).accepted
    assert m.match("landing gear").accepted
    cs = CommandSet([Command("c1", GEAR, ["gear"], phrase_modes={"gear": "relaxed"})])
    again = CommandSet.from_json(cs.to_json())
    assert again.phrase_modes() == {"c1": {"gear": "relaxed"}}


# -- pipeline -----------------------------------------------------------------------------------


def test_sticky_hold_keeps_the_key_down_until_release(index, tmp_path):  # noqa: F811
    cs = CommandSet([Command("c1", DESTRUCT, ["self destruct"], sticky=True)])
    p, sender, _fb = make_pipeline(index, "", cs, tmp_path)
    p.reload_phrases()
    assert say(p, "self destruct").kind == EXECUTE
    run_queued(p)
    downs = [e for e in sender.sequence() if e.startswith("down")]
    ups = [e for e in sender.sequence() if e.startswith("up")]
    assert downs and not ups and p.held
    say(p, "let go")  # built-in, because a command is sticky
    assert not p.held
    assert sorted(e[3:] for e in sender.sequence() if e.startswith("up")) == sorted(
        e[5:] for e in downs
    )


def test_abort_lets_go_of_sticky_keys(index, tmp_path):  # noqa: F811
    cs = CommandSet([Command("c1", DESTRUCT, ["self destruct"], sticky=True)])
    p, sender, _fb = make_pipeline(index, "", cs, tmp_path)
    p.reload_phrases()
    say(p, "self destruct")
    run_queued(p)
    assert p.held
    assert p.abort()
    assert not p.held and any(e.startswith("up") for e in sender.sequence())


def test_risky_commands_need_the_phrase_in_the_same_breath(index, tmp_path):  # noqa: F811
    cs = CommandSet(
        [Command("c1", DESTRUCT, ["self destruct"]), Command("c2", GEAR, ["landing gear"])]
    )
    p, sender, fb = make_pipeline(index, "", cs, tmp_path)
    p.confirm_ids = {DESTRUCT}
    p.reload_phrases()
    # On its own: doesn't run, the miss sound plays, and the overlay says why.
    d = say(p, "self destruct")
    assert d.kind == EXECUTE and p._exec_q.empty() and fb.played[-1] == "repeat"
    entry = p.activity.entries[-1]
    assert entry.kind == "confirm" and "confirmation phrase required" in entry.outcome
    from dudecmd.ui.overlay import describe

    assert describe(entry)[1] == "Confirmation phrase required"
    # "Self destruct, confirm": runs, with the usual go-ahead.
    say(p, "Self destruct, confirm.")
    assert not p._exec_q.empty() and fb.played[-1] == "confirmed"
    run_queued(p)
    assert sender.sequence()
    assert "confirm" in p.activity.entries[-1].transcript.lower()  # listed as said
    # "Confirm" on its own does nothing now, and other commands don't need it.
    sender.events.clear()
    say(p, "landing gear")
    run_queued(p)
    assert sender.sequence() == ["down lalt", "down g", "up g", "up lalt"]


def test_saying_the_confirm_word_never_costs_the_match(index, tmp_path):  # noqa: F811
    cs = CommandSet(
        [
            Command("c1", DESTRUCT, ["self destruct"]),
            Command("c2", GEAR, ["landing gear"]),
        ]
    )
    p, sender, fb = make_pipeline(index, "", cs, tmp_path)
    p.reload_phrases()
    # Risky commands switched off: "landing gear, confirm" still runs landing gear.
    say(p, "Landing gear, confirm.")
    assert not p._exec_q.empty()
    run_queued(p)
    # Switched on: the way speech-to-text tends to write it still counts.
    p.confirm_ids = {DESTRUCT}
    for said in (
        "Self destruct. Confirmed.",
        "self destruct and confirm",
        "Self destruct, conform.",
    ):
        sender.events.clear()
        say(p, said)
        assert not p._exec_q.empty(), said
        run_queued(p)
    # A command that ends in the word itself matches as said.
    cs.commands.append(Command("c3", GEAR, ["gear confirm"]))
    p.reload_phrases()
    d = say(p, "gear confirm")
    assert d.kind == EXECUTE and d.command.id == "c3"


def test_risky_commands_use_your_own_phrase(index, tmp_path):  # noqa: F811
    cs = CommandSet([Command("c1", DESTRUCT, ["self destruct"])])
    p, sender, fb = make_pipeline(index, "", cs, tmp_path)
    p.confirm_ids = {DESTRUCT}
    p.confirm_phrase = "make it so"
    p.reload_phrases()
    say(p, "self destruct confirm")  # not the phrase any more
    assert p._exec_q.empty()
    say(p, "self destruct, make it so")
    assert not p._exec_q.empty()


def test_repeat_and_open_mic_never_skip_confirm(index, tmp_path):  # noqa: F811
    cs = CommandSet([Command("c1", DESTRUCT, ["self destruct"])])
    p, sender, fb = make_pipeline(index, "", cs, tmp_path)
    p.voice_control = True
    p.confirm_ids = {DESTRUCT}
    p.reload_phrases()
    say(p, "self destruct confirm")
    run_queued(p)
    sender.events.clear()
    say(p, "repeat that")  # needs the phrase too
    assert p._exec_q.empty()
    say(p, "repeat that, confirm")
    assert not p._exec_q.empty()
    run_queued(p)
    sender.events.clear()

    p.engine.text = "self destruct"
    p.process(np.zeros(16000, np.float32), 0.0, open_mic=True)
    assert p._exec_q.empty() and not sender.sequence()


def test_voice_control_phrases(index, tmp_path):  # noqa: F811
    cs = CommandSet([Command("c1", GEAR, ["landing gear"])])
    p, sender, _fb = make_pipeline(index, "", cs, tmp_path)
    seen = []
    p.on_app = seen.append
    p.reload_phrases()
    say(p, "open settings")
    assert seen == []  # off by default
    p.voice_control = True
    p.reload_phrases()
    say(p, "open settings")
    say(p, "show nova")
    assert seen == ["settings", "show"]
    say(p, "landing gear")
    run_queued(p)
    sender.events.clear()
    say(p, "repeat that")
    run_queued(p)
    assert sender.sequence() == ["down lalt", "down g", "up g", "up lalt"]


# -- talking ------------------------------------------------------------------------------------


class FakeBuffer:
    rate = 16000

    def __init__(self):
        self.recording = False
        self.listener = None

    def start(self):
        self.recording = True

    def stop(self):
        self.recording = False
        return np.zeros(16000, np.float32)


class FakeMic:
    def __init__(self):
        self.buffer = FakeBuffer()


def test_toggle_to_talk_and_stop_after_silence(service):  # noqa: F811
    from dudecmd.service import SilenceWatch

    finished = []
    service.pipeline.recording_started = lambda: None
    service.pipeline.recording_finished = lambda audio, t: finished.append(t)
    service.mic = FakeMic()
    service.config["access"]["talk_mode"] = "toggle"
    service._ptt_down()
    service._ptt_up()  # ignored: still listening
    assert service.mic.buffer.recording and not finished
    service._ptt_down()  # second press ends it
    assert not service.mic.buffer.recording and len(finished) == 1

    w = SilenceWatch()
    w.after_s = 1.0
    loud = np.full(1600, 0.1, np.float32)
    quiet = np.zeros(1600, np.float32)
    assert not w.feed(quiet, 16000)  # silence before you speak doesn't count
    assert not w.feed(loud, 16000)
    stops = [w.feed(quiet, 16000) for _ in range(12)]
    assert stops[-1] and not stops[0]


def test_patient_and_stutter_reach_the_matcher(service):  # noqa: F811
    from dudecmd.matching.matcher import PATIENT, PATIENT_MARGIN

    service.config["access"].update(patient=True, stutter=True)
    service._apply_access()
    assert service.matcher.threshold <= PATIENT and service.matcher.margin == PATIENT_MARGIN
    assert service.matcher.stutter
    service.config["access"].update(patient=False, stutter=False)
    service._apply_access()
    assert service.matcher.threshold > PATIENT and not service.matcher.stutter


# -- hearing ------------------------------------------------------------------------------------


def test_captions_silent_mode_and_say_again_volume(tmp_path, monkeypatch):
    import json
    import wave

    from dudecmd.feedback.packs import VoicePack
    from dudecmd.feedback.player import FeedbackPlayer, FeedbackSettings

    folder = tmp_path / "Pilot"
    folder.mkdir()
    for name in ("confirmed.wav", "repeat.wav"):
        with wave.open(str(folder / name), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(48000)
            w.writeframes(b"\0\0" * 480)
    (folder / "pack.json").write_text(
        json.dumps({"name": "Pilot", "captions": {"confirmed.wav": "Copy that."}})
    )
    pack = VoicePack.load(folder)
    player = FeedbackPlayer(FeedbackSettings(pack, volume=0.8, repeat_volume=0.3))
    played, said = [], []
    monkeypatch.setattr(player, "_play_clip", lambda clip, name, volume=None: played.append(volume))
    player.on_played = said.append
    player.acknowledge()
    player.play("repeat")
    assert said == ["Copy that.", "Didn't catch that."]
    assert played == [None, 0.3]

    player = FeedbackPlayer(FeedbackSettings(pack, silent=True))
    import sys
    import types

    def no_sound(*_a, **_k):
        raise AssertionError("Visual Only played a sound")

    # A stand-in module, so this also runs where there's no audio system (CI on Linux).
    monkeypatch.setitem(sys.modules, "sounddevice", types.SimpleNamespace(play=no_sound))
    said.clear()
    player.on_played = said.append
    player.acknowledge()  # Visual Only: a caption, no sound
    assert said == ["Copy that."]


def test_bundled_voices_have_captions():
    from dudecmd.feedback.packs import bundled_voices_dir, discover_packs

    packs = {p.name: p for p in discover_packs(bundled_voices_dir())}
    voiced = [p for p in packs.values() if p.captions]
    assert voiced, "the voiced packs should carry captions"
    for p in voiced:
        for files in p.clips.values():
            for f in files:
                assert p.caption(f, "confirmed")


# -- look and keyboard --------------------------------------------------------------------------


def test_stylesheet_text_size_contrast_and_targets():
    from dudecmd.ui import access
    from dudecmd.ui.theme import load_theme

    theme = load_theme()
    base = {"access": {"high_contrast": "off"}}
    plain = access.stylesheet(theme, base)
    big = access.stylesheet(theme, {"access": {"text_size": "larger", "high_contrast": "off"}})
    assert "font-size: 15pt" in plain and "font-size: 19.5pt" in big
    hc = access.stylesheet(theme, {"access": {"high_contrast": "on"}})
    assert "#000000" in hc and "border-width: 2px" in hc
    targets = access.stylesheet(theme, {"access": {"big_targets": True, "high_contrast": "off"}})
    assert "min-height: 34px" in targets
    assert access.with_symbol("ok", "Ran", {"access": {"status_symbols": True}}) == "✓ Ran"
    assert access.with_symbol("ok", "Ran", {"access": {}}) == "Ran"


def test_accessibility_page_round_trip(service, qapp):  # noqa: F811
    from dudecmd.ui.settings import SettingsDialog

    d = SettingsDialog(service, None, "Accessibility")
    d.ensure_all()
    ap = d.access_page
    ap.talk_mode.setCurrentIndex(ap.talk_mode.findData("toggle"))
    ap.auto_stop.setCurrentIndex(ap.auto_stop.findData(1.5))
    ap.voice_control.setChecked(True)
    ap.simple.setChecked(True)
    ap.scale.setCurrentIndex(ap.scale.findData(150))
    assert ap.restart_btn.isVisibleTo(d) or not d.isVisible()
    d.volume.setValue(70)
    d.repeat_volume.setValue(40)
    c = d.result_config()
    a = c["access"]
    assert a["talk_mode"] == "toggle" and a["auto_stop_s"] == 1.5
    assert a["voice_control"] and a["simple_mode"] and a["scale"] == 150
    assert "spaceship_general/v_self_destruct" in a["confirm_actions"]
    assert c["feedback"]["repeat_volume"] == 0.4
    d.repeat_volume.setValue(70)  # the same as Volume: it follows Volume again
    assert d.result_config()["feedback"]["repeat_volume"] is None
    # Risky commands wait for a phrase you can change.
    assert a["confirm_phrase"] == "confirm"
    ap.confirm.setChecked(True)
    ap.confirm_phrase.setText("  Do It  Now ")
    assert "“do it now”" in ap.risky_edit.toolTip()
    assert d.result_config()["access"]["confirm_phrase"] == "do it now"
    ap.confirm_phrase.setText("")
    assert d.result_config()["access"]["confirm_phrase"] == "confirm"


def test_sequence_steps_move_by_keyboard_and_chips_shift(service, qapp):  # noqa: F811
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.sequences_tab import SequencesTab
    from dudecmd.ui.widgets.chips import ChipBar

    tab = SequencesTab(service, Bridge(service))
    s = service.commands.add_sequence("Alpha")
    s.steps = [SequenceStep("action", GEAR), SequenceStep("wait", wait_ms=500)]
    tab.refresh()
    tab._select(s.id)
    tab.editor.steps.setCurrentRow(0)
    tab.editor.move_step(1)
    assert [st.type for st in s.steps] == ["wait", "action"]
    assert tab.editor.steps.currentRow() == 1

    bar = ChipBar([("a", "A"), ("b", "B"), ("c", "C")])
    bar.shift_chip("a", 1)
    assert bar.order() == ["b", "a", "c"]
    bar.shift_chip("c", -5)
    assert bar.order()[0] == "c"


def test_simple_mode_hides_timing(service, qapp):  # noqa: F811
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.commands_tab import CommandsTab

    service.config["access"]["simple_mode"] = True
    tab = CommandsTab(service, Bridge(service))
    assert tab.mode_pick.isHidden()
    tab.editor.show_action(DESTRUCT)
    assert tab.editor.hold_row.isHidden() and not tab.editor.sticky.isHidden()


def test_overlay_captions_prompt_and_symbols(service, qapp):  # noqa: F811
    from test_extras import _entry

    from dudecmd.ui.overlay import Overlay

    service.config["overlay"]["enabled"] = False
    service.config["access"].update(visual_only=True, status_symbols=True)
    ov = Overlay(service)
    assert ov.enabled  # Visual Only forces it on
    e = _entry("landing gear", "Landing gear", 95.0)
    e.ok = True
    ov.show_caption("Copy that.")
    ov.show_entry(e)
    assert ov.status == "ok" and ov.reply == "Copy that."  # the badge carries the ✓
    ov.show_prompt("Say “confirm” to run Self Destruct")
    assert ov.status == "prompt" and "Self Destruct" in ov.command
    ov._hide_now()


def test_a_miss_on_the_overlay_says_what_was_heard_and_why(service, qapp):  # noqa: F811
    from test_extras import _entry

    from dudecmd.ui.overlay import Overlay, entry_note

    service.config["overlay"].update(enabled=True, font_size=16, geometry=[50, 50, 348, 40])
    ov = Overlay(service)
    e = _entry("Inject.", "c4", 73.0)
    e.command = "Eject"
    assert entry_note(e) == "Closest: Eject (73% match)"
    ov.show_entry(e)
    assert ov.heard == "Inject." and ov.note.startswith("Closest")
    assert ov.height() > 40  # grew so nothing is dropped
    e = _entry("Eject.", "c4", 100.0)
    e.kind, e.accepted = "confirm", True
    assert entry_note(e) == "End with “confirm”"
    hit = _entry("landing gear", "c2", 95.0)
    hit.ok, hit.command = True, "Landing gear"
    ov.show_entry(hit)
    assert ov.note == "" and ov.command == "Landing gear"
    ov._hide_now()


def test_when_to_speak_switches_are_separate_and_old_settings_carry_over(tmp_path):
    import json

    from dudecmd.feedback.packs import ABORTED, CONFIRMED, REPEAT, UNAVAILABLE
    from dudecmd.feedback.player import FeedbackPlayer, FeedbackSettings
    from dudecmd.store.config import load_config

    path = tmp_path / "config.json"
    path.write_text(json.dumps({"feedback": {"confirmed_on": False, "repeat_on": True}}))
    fb = load_config(path)["feedback"]
    assert (fb["confirmed_on"], fb["aborted_on"]) == (False, False)
    assert (fb["repeat_on"], fb["unavailable_on"]) == (True, True)

    class Pack:
        def pick(self, name):
            return tmp_path / f"{name}.wav"

    s = FeedbackSettings(Pack(), confirmed_on=True, repeat_on=True, aborted_on=False,
                         unavailable_on=False)  # fmt: skip
    player = FeedbackPlayer(s)
    assert player._path_for(CONFIRMED) and player._path_for(REPEAT)
    assert player._path_for(ABORTED) is None and player._path_for(UNAVAILABLE) is None


def test_color_vision_swaps_the_status_colors(qapp):  # noqa: F811
    from dudecmd.ui import access
    from dudecmd.ui.theme import load_theme

    th = load_theme("nova")
    plain = access.theme_for(th, {"access": {"high_contrast": "off"}})
    assert plain is th
    for mode, colors in access.VISION_COLORS.items():
        cfg = {"access": {"high_contrast": "off", "color_vision": mode}}
        t = access.theme_for(th, cfg)
        assert all(t.palette[k] == v for k, v in colors.items())
        assert t.palette["accent"] == th.palette["accent"]
    hc = access.theme_for(th, {"access": {"high_contrast": "on", "color_vision": "red_green"}})
    assert (
        hc.palette["success"] == "#648FFF" and hc.palette["background"] != th.palette["background"]
    )


def test_long_tooltips_wrap_and_short_ones_stay_as_they_are(qapp):  # noqa: F811
    from PySide6.QtGui import QFontMetrics
    from PySide6.QtWidgets import QToolTip

    from dudecmd.ui.access import TOOLTIP_WIDTH, tooltip_text

    m = QFontMetrics(QToolTip.font())
    assert tooltip_text("Copy", m) == "Copy"
    assert tooltip_text("<b>Bold</b> already", m) == "<b>Bold</b> already"
    long = "With a throttle lever, the speed limit sits wherever you leave the lever & more."
    shown = tooltip_text(long, m)
    assert f'width="{TOOLTIP_WIDTH}"' in shown and "&amp; more" in shown  # wrapped, and safe
    assert tooltip_text("", m) == ""


def test_tooltip_settings_change_without_a_restart(qapp):  # noqa: F811
    from dudecmd.ui.access import install_tooltips

    install_tooltips(qapp, {"access": {"tooltips_stay": True, "tooltip_delay": "slow"}})
    _style, filt = qapp._access_tooltips
    assert filt.stay and qapp.styleHints().toolTipWakeUpDelay() == 1600
    install_tooltips(qapp, {})
    assert not filt.stay and qapp.styleHints().toolTipWakeUpDelay() == 750


def test_scaling_settings_from_outside_nova_are_ignored(monkeypatch):
    for name in access.OUTSIDE_SCALING:
        monkeypatch.delenv(name, raising=False)
    assert access.ignore_outside_scaling() == []
    monkeypatch.setenv("QT_ENABLE_HIGHDPI_SCALING", "0")
    monkeypatch.setenv("QT_SCALE_FACTOR", "1.5")  # a size someone picked: kept
    assert access.ignore_outside_scaling() == ["QT_ENABLE_HIGHDPI_SCALING"]
    assert "QT_ENABLE_HIGHDPI_SCALING" not in os.environ
    assert os.environ["QT_SCALE_FACTOR"] == "1.5"


def test_a_restart_reads_the_new_interface_scale(monkeypatch):
    monkeypatch.setitem(access._scale_set, "by_nova", False)
    monkeypatch.setenv("QT_SCALE_FACTOR", "2")  # not NOVA's: the new copy keeps it
    access.apply_scale_env({"access": {"scale": 150}})
    assert access.restart_env()["QT_SCALE_FACTOR"] == "2"
    monkeypatch.delenv("QT_SCALE_FACTOR")
    access.apply_scale_env({"access": {"scale": 150}})
    assert os.environ["QT_SCALE_FACTOR"] == "1.5"
    assert "QT_SCALE_FACTOR" not in access.restart_env()


def test_device_names_get_more_room_with_bigger_text(qapp):  # noqa: F811
    from dudecmd.ui.settings import DeviceBox, fit_devices

    widths = []
    for size in (10, 13):
        box = DeviceBox()
        box.addItem("Microphone (A Very Long Device Name That Never Fits In The Box)")
        fit_devices(box)
        box.setStyleSheet(f"font-size: {size}pt;")
        box.ensurePolished()
        widths.append(box.sizeHint().width())
        box.resize(box.sizeHint())
        assert not box.grab().isNull()  # draws, with the name shortened
    assert widths[1] > widths[0]


def test_round_corners_fit_the_shortest_box():
    """Qt draws square corners when the radius is over half the height. Windows makes a
    drop-down 26 px tall at normal text size."""
    from dudecmd.ui.theme import load_theme

    qss = load_theme("nova").qss
    for rule in (r"QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox", r"QPushButton, QToolButton"):
        body = re.search(rf"^{rule} \{{(.*?)^\}}", qss, re.S | re.M).group(1)
        assert int(re.search(r"border-radius: (\d+)px", body).group(1)) <= 13
