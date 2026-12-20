"""Phrase coach, sequence sharing, short-phrase warning, quick search, replies, tour, guide."""

from __future__ import annotations

from test_ui import qapp, service  # noqa: F401
from test_voice import FakeEngine, FakeFeedback, index  # noqa: F401

from dudecmd.matching.coach import coach
from dudecmd.matching.conflicts import SHORT_WARNING, short_word_warning
from dudecmd.pipeline import LogEntry
from dudecmd.store.commands import CommandSet, SequenceStep
from dudecmd.store.share import FORMAT, ShareError, export_sequences, import_sequences

GEAR = "ship_general/v_toggle_gear"
SELF_DESTRUCT = "ship_general/v_self_destruct"


def _entry(heard, cid, score, *, accepted=False, ok=False, runner=None, runner_score=0.0):
    return LogEntry(
        "12:00:00",
        heard,
        "x",
        score,
        "-",
        400.0 if ok else None,
        "",
        ok=ok,
        command_id=cid,
        runner_up_id=runner,
        runner_up_score=runner_score,
        accepted=accepted,
    )


def test_short_single_words_get_a_warning():
    assert short_word_warning("gear") == SHORT_WARNING
    assert short_word_warning("fire") == SHORT_WARNING
    assert short_word_warning("shields") == ""  # six letters or more
    assert short_word_warning("gear up") == ""  # more than one word
    assert short_word_warning("uh gear") == SHORT_WARNING  # filler words don't count


def test_coach_offers_to_add_a_near_miss_and_spots_lookalikes():
    phrases = {"c1": ["landing gear"], "c2": ["lights on"], "c3": ["lights off"]}
    labels = {"c1": "Landing Gear", "c2": "Lights On", "c3": "Lights Off"}
    miss = _entry("landing gears down", "c1", 72.0)
    ran = _entry("landing gear", "c1", 100.0, accepted=True, ok=True)
    alike = _entry("lights on", "c2", 100.0, accepted=True, ok=True, runner="c3", runner_score=95.0)
    # One miss on its own is just a miss, and one close call isn't a pattern: no tips.
    assert coach([miss, alike], phrases, labels.get) == []
    # Missed, then the same command ran on the next try: offer what was said first.
    tips = coach([miss, ran], phrases, labels.get)
    fix = next(t for t in tips if t.fix)
    assert fix.fix == ("add_phrase", "c1", "landing gears down")
    assert "Landing Gear" in fix.fix_label and "said it again" in fix.text
    # Or the same miss twice.
    assert any(t.fix for t in coach([miss, miss], phrases, labels.get))
    # Already a phrase somewhere: nothing to add.
    assert not [t for t in coach([miss, ran], {"c1": ["landing gears down"]}, labels.get) if t.fix]
    # Two close calls between the same pair: they sound alike.
    assert any("sounding alike" in t.text for t in coach([alike, alike], phrases, labels.get))


def test_coach_mentions_silence_and_short_phrases_only_when_they_matter():
    silent = [_entry("", None, 0.0)] * 3
    assert not coach(silent[:2], {"c1": ["gear"]}, str)  # two empty tries: not yet
    tips = coach(silent, {"c1": ["gear"]}, str)
    assert "didn't pick up any words" in " ".join(t.text for t in tips)
    # A short phrase is only mentioned once that command has had trouble.
    assert not any("short word" in t.text for t in tips)
    tips = coach([_entry("gears", "c1", 40.0)], {"c1": ["gear"]}, str)
    assert any("short word" in t.text for t in tips)


def test_coach_slow_tip_needs_several_and_not_on_light():
    slow = [_entry("gear up", "c1", 100.0, accepted=True, ok=True) for _ in range(5)]
    for e in slow:
        e.latency_ms = 1400.0
    assert any(t.key == "slow" for t in coach(slow, {"c1": ["gear up"]}, str))
    assert not any(t.key == "slow" for t in coach(slow[:4], {"c1": ["gear up"]}, str))
    assert not any(t.key == "slow" for t in coach(slow, {"c1": ["gear up"]}, str, light=True))


def test_sequences_share_actions_not_keys():
    src = CommandSet()
    seq = src.add_sequence("Attack Mode")
    seq.phrases = ["attack mode"]
    seq.steps = [SequenceStep(action_id=GEAR, bind_choice="keyboard:lalt+g", hold_ms=400)]
    seq.reply = "C:/my sounds/zap.wav"
    data = export_sequences([seq], {GEAR: "Landing Gear"})
    assert data["format"] == FORMAT and data["actions"] == {GEAR: "Landing Gear"}
    assert "bind_choice" not in data["sequences"][0]["steps"][0]
    assert "reply" not in data["sequences"][0]  # a file path wouldn't exist elsewhere

    dst = CommandSet()
    dst.add(SELF_DESTRUCT, ["attack mode"])  # the phrase is taken here
    dst.add_sequence("Attack Mode")
    result = import_sequences(data, dst)
    added = result.added[0]
    assert added.name == "Attack Mode (2)"
    assert added.steps[0].action_id == GEAR and added.steps[0].bind_choice is None
    assert added.steps[0].hold_ms == 400
    assert added.phrases == [] and result.dropped_phrases == [("Attack Mode (2)", "attack mode")]
    assert result.action_ids() == [GEAR]


def test_a_plain_key_step_keeps_its_key_when_shared():
    from dudecmd.store.commands import GENERIC

    seq = CommandSet().add_sequence("Confirm")
    seq.steps = [SequenceStep(action_id=GENERIC, bind_choice="keyboard:enter")]
    data = export_sequences([seq])
    assert data["sequences"][0]["steps"][0]["bind_choice"] == "keyboard:enter"
    added = import_sequences(data, CommandSet()).added[0]
    assert added.steps[0].bind_choice == "keyboard:enter"


def test_import_rejects_other_files():
    import pytest

    with pytest.raises(ShareError):
        import_sequences({"schema": 1, "commands": []}, CommandSet())
    with pytest.raises(ShareError):
        import_sequences({"format": FORMAT, "sequences": []}, CommandSet())


def test_each_command_can_have_its_own_reply(index, tmp_path, monkeypatch):  # noqa: F811
    from test_voice import make_pipeline, run_once

    from dudecmd.feedback.player import FeedbackPlayer, FeedbackSettings
    from dudecmd.store.commands import Command, load_commands, save_commands

    cs = CommandSet([Command("c_01", GEAR, ["landing gear"], reply="silent")])
    p, _sender, fb = make_pipeline(index, "Landing gear.", cs, tmp_path)
    run_once(p)
    assert fb.played == []  # silent
    cs.commands[0].reply = None
    run_once(p)
    assert fb.played == ["confirmed"]
    path = tmp_path / "set.json"
    cs.commands[0].reply = "C:/sounds/zap.wav"
    save_commands(cs, path)
    assert load_commands(path).commands[0].reply == "C:/sounds/zap.wav"

    played = []
    player = FeedbackPlayer(FeedbackSettings(None))
    monkeypatch.setattr(player, "play", lambda name: played.append(name))
    player.acknowledge("silent")
    player.acknowledge(str(tmp_path / "missing.wav"))  # gone: falls back to the pack
    player.settings.confirmed_on = False
    player.acknowledge(None)  # recognized replies switched off
    assert played == ["confirmed"]


def test_quick_search_finds_actions_phrases_sequences_and_settings(service):  # noqa: F811
    from dudecmd.ui.quick_search import search

    service.commands.add(GEAR, ["drop the gear"])
    seq = service.commands.add_sequence("Attack Mode")
    seq.phrases = ["attack mode"]
    assert search(service, "")[:1] == []
    hits = search(service, "drop gear")
    assert hits[0].kind == "action" and hits[0].target == GEAR
    assert search(service, "attack")[0].kind == "sequence"
    assert any(h.kind == "settings" and h.target == "General" for h in search(service, "mute"))


def test_tour_walks_every_stop_and_remembers(service, qapp):  # noqa: F811
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow
    from dudecmd.ui.settings import SUB_PAGES
    from dudecmd.ui.theme import load_theme
    from dudecmd.ui.tour import TOURS, Tour, _resolve

    w = MainWindow(service, Bridge(service), load_theme("nova"))
    w.resize(1360, 820)
    w.show()
    for key, info in TOURS.items():
        stops = info.stops
        for stop in stops:
            for path in stop.target or ():
                assert _resolve(w, path) is not None, path
        t = Tour(w, key)
        t.start()
        for i in range(len(stops)):
            t.go(i)
            stop = stops[i]
            assert t.title.text() == stop.title
            assert t.card.geometry().right() <= t.host.width()
            assert t.card.geometry().bottom() <= t.host.height()
            # The lit box stays inside the window, and the card never covers it.
            for hole in [t.hole, *t.holes]:
                if not hole.isNull():
                    assert t.rect().contains(hole), (stop.title, hole)
            if stop.target:
                assert not t.hole.isNull(), stop.title
                card, W, H = t.card.geometry(), t.width(), t.height()
                room = (
                    t.hole.width() < W - card.width() - 40
                    or t.hole.height() < H - card.height() - 40
                )
                if room:  # (a box filling the window gets the card inside it)
                    assert not card.intersects(t.hole), stop.title
            # The whole paragraph fits: nothing is cut off at the bottom of the card.
            need = t.text.heightForWidth(t.text.width())
            assert t.text.height() >= need, (stop.title, t.text.height(), need)
            if stop.settings:  # Settings is open at that page, with the tour drawn over it
                assert t.dialog is not None and t.host is t.dialog
                if stop.settings in SUB_PAGES:  # the page inside a page
                    assert t.dialog.stack.currentWidget() is t.dialog.subs[stop.settings]
                else:
                    page = t.dialog.pages[stop.settings]
                    assert t.dialog.stack.currentIndex() == page, stop.title
                assert len(t.holes) == 2
            else:
                assert t.dialog is None and t.host is w
        t.go(len(stops))  # finishing, from inside Settings or not, closes it again
        assert t.dialog is None
        assert key in service.config["ui"]["tours_done"]
    assert service.config["ui"]["toured"] is True
    # The menu lists every tour, ticked once taken.
    w._fill_tours()
    acts = w.tours_menu.actions()
    assert [a.text() for a in acts] == [t.title for t in TOURS.values()]
    assert all(a.isChecked() for a in acts)
    w.close()


def test_guide_has_its_sections():
    from dudecmd.ui.guide import guide_path, sections

    names = sections(guide_path().read_text(encoding="utf-8"))
    for want in ("Getting Started", "The Commands Page", "Sequences", "The Diagnostics Page"):
        assert want in names


def test_key_names_read_naturally():
    from dudecmd.importer.display import key_name
    from dudecmd.triggers.joystick import trigger_label

    assert trigger_label("capslock") == "Caps Lock"
    assert trigger_label("ctrl+f1") == "Ctrl + F1"
    assert key_name("lalt") == "Left Alt" and key_name("pgdn") == "Page Down"


def test_coach_tips_can_be_dismissed_for_now_or_for_good(service, qapp):  # noqa: F811
    entries = [_entry("", None, 0.0)] * 3 + [_entry("gears", "c1", 40.0)]
    tips = coach(entries, {"c1": ["gear"]}, str)
    keys = {t.key for t in tips}
    assert "silent" in keys and "short:c1:gear" in keys
    assert not coach(entries, {"c1": ["gear"]}, str, dismissed=keys)

    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.test_tab import TestTab

    tab = TestTab(service, Bridge(service))
    tab.entries = entries
    tab._coach()
    tab._dismiss("silent", False)  # for now: this run only
    assert "silent" in tab.dismissed_now
    assert "silent" not in service.config["ui"].get("coach_dismissed", [])
    tab._dismiss("short:c1:gear", True)  # for good: saved with the settings
    assert service.config["ui"]["coach_dismissed"] == ["short:c1:gear"]
    tab._restore_tips()
    assert service.config["ui"]["coach_dismissed"] == []


def test_recognized_counts_matches_not_game_results(service, qapp):  # noqa: F811
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.test_tab import TestTab

    tab = TestTab(service, Bridge(service))
    tab.entries = [
        _entry("landing gear", "c1", 100.0, accepted=True, ok=True),
        _entry("lights on", "c2", 95.0, accepted=True, ok=False),  # no keybind: still heard
        _entry("mumble", "c1", 30.0),
        _entry("power", "c3", 98.0, accepted=True, ok=False),
    ]
    tab._stats()
    assert tab.s_rate.value.text() == "75%"


def test_common_categories():
    from dudecmd.importer.groups import OTHER, common_category

    assert common_category("Vehicles - Cockpit", "FLIGHT") == "Cockpit and Displays"
    assert common_category("Flight - Power", "FLIGHT") == "Power and Lights"
    assert common_category("Vehicles - Target Cycling", "FLIGHT") == "Targeting"
    assert common_category("Social - Emotes", "ON FOOT") == "Emotes"
    assert common_category("Something New", "FLIGHT") == "Flight"  # falls back on the group
    assert common_category("Something New", "") == OTHER


def test_category_views_and_docks(service, qapp):  # noqa: F811
    from dudecmd.importer.groups import CATEGORIZED, IN_GAME
    from dudecmd.ui.commands_tab import CommandsTab

    tab = CommandsTab(service, None)
    tab.split.slide_ms = 0
    tab.resize(1300, 700)
    tab.show()
    assert tab.view == CATEGORIZED  # the default
    cats = tab.categories
    names = [cats.topLevelItem(i).text(0) for i in range(cats.topLevelItemCount())]
    assert names[0] == "All" and names[1:] == sorted(names[1:], key=str.lower)
    tab.set_view(IN_GAME)
    assert service.config["ui"]["category_view"] == IN_GAME
    qapp.processEvents()
    before = tab.split.sizes()
    tab.cat_dock.set_shown(False)
    qapp.processEvents()
    after = tab.split.sizes()
    assert after[0] < 40 and after[1] > before[1]  # the list takes the room
    assert service.config["ui"]["categories_hidden"] is True
    tab.cat_dock.set_shown(True)
    tab.close()


def test_test_mode_shows_a_warning_over_the_page(service, qapp):  # noqa: F811
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow
    from dudecmd.ui.theme import load_theme

    w = MainWindow(service, Bridge(service), load_theme("nova"))
    w.show()
    w.test_tab.test_mode.setChecked(True)
    assert w.test_overlay.isVisible() and w.test_overlay.text == "TEST MODE"
    w.set_muted(True)
    qapp.processEvents()
    assert w.muted_overlay.isVisible() and not w.test_overlay.isVisible()
    w.set_muted(False)
    qapp.processEvents()
    assert w.test_overlay.isVisible()
    w.test_tab.test_mode.setChecked(False)
    assert not w.test_overlay.isVisible()
    menu = [a.text() for a in w.file_btn.menu().actions()]
    assert not any("Sequences" in t for t in menu)
    w.close()


def _tone(path, seconds=0.3, rate=44100, channels=2):
    import wave

    import numpy as np

    t = np.arange(int(rate * seconds)) / rate
    wave_ = (np.sin(2 * np.pi * 440 * t) * 8000).astype("<i2")
    data = np.repeat(wave_[:, None], channels, axis=1) if channels > 1 else wave_
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data.tobytes())
    return path


def test_custom_voices_are_made_edited_and_deleted(tmp_path):
    import json
    import wave

    import pytest

    from dudecmd.feedback.custom import VoiceError, delete_voice, is_custom, save_voice
    from dudecmd.feedback.packs import VoicePack

    a = _tone(tmp_path / "a.wav")
    b = _tone(tmp_path / "b.wav", channels=1, rate=22050)
    root = tmp_path / "voices"
    with pytest.raises(VoiceError):
        save_voice("  ", {"confirmed": [a], "repeat": [a]}, root=root)
    with pytest.raises(VoiceError):
        save_voice("Wingman", {"confirmed": [], "repeat": []}, root=root)  # no sounds at all
    with pytest.raises(VoiceError):
        save_voice("Wingman", {"confirmed": [tmp_path / "nope.txt"], "repeat": [a]}, root=root)
    assert not root.exists() or not any(root.iterdir())  # a bad file changes nothing

    folder = save_voice("Wing  man", {"confirmed": [a, b], "repeat": [b]}, root=root)
    pack = VoicePack.load(folder)
    assert pack.name == "Wing man" and is_custom(pack)
    assert len(pack.clips["confirmed"]) == 2 and len(pack.clips["repeat"]) == 1
    with wave.open(str(pack.clips["confirmed"][1]), "rb") as w:
        assert w.getframerate() == 48000 and w.getnchannels() == 1
    meta = json.loads((folder / "pack.json").read_text(encoding="utf-8"))
    assert meta["custom"] is True

    folder2 = save_voice("Wing man", {"confirmed": [a], "repeat": [a]}, root=root)
    assert folder2 != folder  # same name, its own folder
    again = save_voice(
        "Renamed", {"confirmed": [a], "repeat": [a], "aborted": [b]}, replace=pack, root=root
    )
    assert again == folder and VoicePack.load(again).name == "Renamed"
    assert len(VoicePack.load(again).clips["confirmed"]) == 1
    delete_voice(VoicePack.load(again))
    assert not folder.exists()


def test_a_custom_voice_can_be_any_moments_you_like_with_named_lines(tmp_path):
    """Every moment is optional; what each line says is saved like the built-in voices."""
    import json

    from dudecmd.feedback.custom import save_voice, words_from_file
    from dudecmd.feedback.packs import VoicePack, discover_packs

    root = tmp_path / "voices"
    a, b = _tone(tmp_path / "copy_that.wav"), _tone(tmp_path / "b.wav")
    folder = save_voice(
        "Quiet One",
        {"aborted": [a, b]},
        captions={"aborted": ["Standing down.", ""]},
        root=root,
    )
    pack = VoicePack.load(folder)
    assert pack.valid and pack.custom
    assert [pk.name for pk in discover_packs(root)] == ["Quiet One"]
    assert pack.pick("confirmed") is None and pack.pick("repeat") is None  # silent
    meta = json.loads((folder / "pack.json").read_text(encoding="utf-8"))
    assert meta["captions"] == {"aborted.wav": "Standing down."}
    assert pack.caption(pack.clips["aborted"][0], "aborted") == "Standing down."
    assert words_from_file(tmp_path / "copy_that.mp3") == "Copy that"
    assert words_from_file(tmp_path / "Roger-roger (2).wav") == "Roger roger"
    assert words_from_file(tmp_path / "confirmed_3.wav") == ""  # a voice's own numbering


def test_voice_editor_adds_many_sounds_names_them_and_saves(tmp_path, monkeypatch, qapp):  # noqa: F811
    from dudecmd.feedback import custom
    from dudecmd.feedback.packs import VoicePack
    from dudecmd.ui.voice_editor import VoiceEditor

    root = tmp_path / "voices"
    monkeypatch.setattr(custom, "user_voices_dir", lambda: root)
    files = [_tone(tmp_path / n) for n in ("on_it.wav", "copy-that.wav", "roger.wav")]
    e = VoiceEditor()
    assert not e.save.isEnabled()  # no name, no sounds
    e.name.setText("Wingman")
    assert not e.save.isEnabled()
    confirmed = e.slots[0]
    confirmed.add_files(files)  # several at once
    confirmed.add_files(files[:1])  # the same file twice is one line
    assert len(confirmed.rows) == 3 and e.save.isEnabled()
    assert [r.words.text() for r in confirmed.rows] == ["On it", "Copy that", "Roger"]
    confirmed.rows[2].words.setText("Roger, roger.")
    confirmed._remove(confirmed.rows[1])
    e.accept()
    assert e.saved_name == "Wingman"
    pack = VoicePack.load(root / "wingman")
    assert len(pack.clips["confirmed"]) == 2 and "repeat" not in pack.clips
    assert sorted(pack.captions.values()) == ["On it", "Roger, roger."]
    # Editing keeps each line's words.
    again = VoiceEditor(None, pack)
    assert sorted(r.words.text() for r in again.slots[0].rows) == ["On it", "Roger, roger."]


def test_commands_can_answer_in_another_voice(tmp_path, monkeypatch, qapp):  # noqa: F811
    from dudecmd.feedback.custom import save_voice
    from dudecmd.feedback.packs import VoicePack
    from dudecmd.feedback.player import FeedbackPlayer, FeedbackSettings, pack_reply
    from dudecmd.ui.widgets.reply import ReplyPicker

    folder = save_voice(
        "Ship AI",
        {"confirmed": [_tone(tmp_path / "a.wav")], "repeat": [_tone(tmp_path / "b.wav")]},
        root=tmp_path / "voices",
    )
    pack = VoicePack.load(folder)
    played = []
    player = FeedbackPlayer(FeedbackSettings(None))
    player._packs = {pack.name: pack}
    monkeypatch.setattr(player, "_play_clip", lambda clip, name: played.append(name))
    monkeypatch.setattr(player, "play", lambda name: played.append("main:" + name))
    player.acknowledge(pack_reply("Ship AI"))
    assert played == ["confirmed.wav"]
    monkeypatch.setattr(player, "pack_named", lambda name: None)
    player.acknowledge(pack_reply("Gone"))  # deleted voice: the main voice answers
    assert played[-1] == "main:confirmed"

    picker = ReplyPicker(voices=lambda: ["Ship AI"])
    labels = [picker.combo.itemText(i) for i in range(picker.combo.count())]
    assert "Ship AI voice" in labels and labels[0] == "Your main voice"
    got = []
    picker.changed.connect(got.append)
    picker.combo.setCurrentIndex(picker.combo.findData(pack_reply("Ship AI")))
    picker._picked(picker.combo.currentIndex())
    assert got == [pack_reply("Ship AI")] and picker.value() == "pack:Ship AI"
    picker.set_value(pack_reply("Gone"))
    assert picker.combo.currentText() == "Gone voice (missing)"


def test_command_editor_has_no_toggle_switch(service, qapp):  # noqa: F811
    from dudecmd.ui.commands_tab import CommandsTab

    tab = CommandsTab(service, None)
    assert not hasattr(tab.editor, "toggle_box")


def test_a_command_can_answer_with_one_line_in_particular(tmp_path, monkeypatch, qapp):  # noqa: F811
    from dudecmd.feedback.custom import save_voice
    from dudecmd.feedback.packs import VoicePack
    from dudecmd.feedback.player import FeedbackPlayer, FeedbackSettings, pack_reply
    from dudecmd.ui.widgets import reply as reply_mod
    from dudecmd.ui.widgets.reply import ReplyPicker

    folder = save_voice(
        "Ship AI",
        {
            "confirmed": [_tone(tmp_path / "a.wav"), _tone(tmp_path / "b.wav")],
            "repeat": [_tone(tmp_path / "c.wav")],
        },
        root=tmp_path / "voices",
    )
    pack = VoicePack.load(folder)
    second = pack.clips["confirmed"][1].name
    monkeypatch.setattr(reply_mod, "_packs", lambda: {"Ship AI": pack})

    heard = []

    class Player:
        def play_file(self, path):
            heard.append(path.name)

    picker = ReplyPicker(voices=lambda: ["Ship AI"], player=lambda: Player())
    got = []
    picker.changed.connect(got.append)
    picker.set_value(pack_reply("Ship AI"))
    assert picker.lines.isVisibleTo(picker) and picker.lines.count() == 3  # any + 2 lines
    picker.lines.setCurrentIndex(2)
    picker._line_picked(2)
    assert got[-1] == pack_reply("Ship AI", second) == f"pack:Ship AI|{second}"
    picker._play()
    assert heard == [second]
    picker.lines.setCurrentIndex(0)  # back to any line
    picker._line_picked(0)
    assert got[-1] == "pack:Ship AI"
    picker.set_value("silent")
    assert not picker.lines.isVisibleTo(picker) and not picker.hear.isEnabled()

    # The main voice, one line in particular: the line is kept with its voice.
    main = ReplyPicker(voices=lambda: ["Ship AI"], main_voice=lambda: "Ship AI")
    main.set_value(None)
    assert main.lines.isVisibleTo(main)
    main.changed.connect(got.append)
    main.lines.setCurrentIndex(2)
    main._line_picked(2)
    assert got[-1] == f"pack:Ship AI|{second}" and main.combo.currentText() == "Ship AI voice"

    played = []
    player = FeedbackPlayer(FeedbackSettings(None))
    player._packs = {pack.name: pack}
    monkeypatch.setattr(player, "_play_clip", lambda clip, name: played.append(name))
    for _ in range(5):
        player.acknowledge(pack_reply("Ship AI", second))
    assert played == [second] * 5
    player.acknowledge(pack_reply("Ship AI", "confirmed_9.wav"))  # gone: any line plays
    assert played[-1] in {p.name for p in pack.clips["confirmed"]}


def test_settings_make_a_voice_picks_it_then_edit_and_delete(service, tmp_path, monkeypatch, qapp):  # noqa: F811
    """Sound › Replies: Make a Voice saves it and picks it as the reply voice; Edit Voice
    only works on one of yours; deleting it goes back to the voice you had."""

    from dudecmd.feedback import custom, packs
    from dudecmd.ui.settings import SettingsDialog
    from dudecmd.ui.voice_editor import VoiceEditor

    root = tmp_path / "voices"
    monkeypatch.setattr(custom, "user_voices_dir", lambda: root)
    monkeypatch.setattr(packs, "user_voices_dir", lambda: root)
    clip = _tone(tmp_path / "say_again.wav")

    def make(self):
        self.name.setText("Ship AI")
        self.slots[1].add_files([clip])  # only "Didn't Catch That"
        self.accept()
        return 1

    d = SettingsDialog(service, None, "Sound")
    d.ensure_all()
    before = d.pack.current()
    assert not d.edit_voice.isEnabled()  # a built-in voice
    monkeypatch.setattr(VoiceEditor, "exec", make)
    d.make_voice.click()
    assert d.pack.current() == "Ship AI" and d.edit_voice.isEnabled()
    assert d.voices_row.name == "Custom Voices"
    assert d.result_config()["feedback"]["pack"] == "Ship AI"

    seen = []

    def delete(self):
        seen.append(self.pack.name)
        self._delete()
        return 1

    import dudecmd.ui.voice_editor as ve

    monkeypatch.setattr(ve, "confirm", lambda *a, **k: True)
    monkeypatch.setattr(VoiceEditor, "exec", delete)
    d.edit_voice.click()
    assert seen == ["Ship AI"] and not (root / "ship-ai").exists()
    assert d.pack.current() == before and not d.edit_voice.isEnabled()
    d.reject()


def test_custom_voice_lines_keep_their_file_names_when_edited(tmp_path):
    """A command set to answer with one exact line keeps getting that line after the
    voice is edited: kept lines keep their names, new ones never reuse a removed one's."""
    import json

    from dudecmd.feedback.custom import save_voice
    from dudecmd.feedback.packs import VoicePack

    root = tmp_path / "voices"
    a, b, c, d, e = (_tone(tmp_path / f"{n}.wav") for n in "abcde")
    pack = VoicePack.load(
        save_voice(
            "Wingman",
            {"confirmed": [a, b, c]},
            captions={"confirmed": ["One", "Two", "Three"]},
            root=root,
        )
    )
    first, second, third = pack.clips["confirmed"]
    assert [f.name for f in (first, second, third)] == [
        "confirmed.wav",
        "confirmed_2.wav",
        "confirmed_3.wav",
    ]
    # Take out the middle line and the last, add two new ones.
    pack = VoicePack.load(
        save_voice(
            "Wingman",
            {"confirmed": [first, d, e]},
            captions={"confirmed": ["One", "Four", "Five"]},
            replace=pack,
            root=root,
        )
    )
    names = [f.name for f in pack.clips["confirmed"]]
    assert names == ["confirmed.wav", "confirmed_4.wav", "confirmed_5.wav"]  # 2 and 3 retired
    assert pack.captions == {
        "confirmed.wav": "One",
        "confirmed_4.wav": "Four",
        "confirmed_5.wav": "Five",
    }
    # Remove the newest; the next new line still doesn't reuse its number.
    pack = VoicePack.load(
        save_voice("Wingman", {"confirmed": pack.clips["confirmed"][:2]}, replace=pack, root=root)
    )
    pack = VoicePack.load(
        save_voice("Renamed", {"confirmed": [*pack.clips["confirmed"], a]}, replace=pack, root=root)
    )
    assert [f.name for f in pack.clips["confirmed"]] == [
        "confirmed.wav",
        "confirmed_4.wav",
        "confirmed_6.wav",
    ]
    meta = json.loads((pack.folder / "pack.json").read_text(encoding="utf-8"))
    assert meta["numbered"] == {"confirmed": 6} and pack.name == "Renamed"
    assert pack.captions == {"confirmed.wav": "One", "confirmed_4.wav": "Four"}  # kept
    assert pack.line("confirmed", "confirmed_4.wav").name == "confirmed_4.wav"


def test_tours_are_short_and_setup_questions_are_not_asked_again():
    from dudecmd.ui.tour import STOPS, TOURS

    assert len(STOPS) <= 8  # the first one is light; the rest wait in the menu
    every = [s for t in TOURS.values() for s in t.stops]
    titles = [s.title for s in every]
    assert "Optical Character Recognition" not in titles
    assert "start on" in next(s.text for s in every if s.title == "Your Overlays")
    # Setup already asked about the microphone and voice.
    assert not {"Voice", "Sound"} & {s.settings for s in STOPS}
    assert {"UEX Lookup", "Contract Board", "Notes"} <= {s.settings for s in every}


def test_status_bar_undo_shows_with_its_message_only(service, qapp):  # noqa: F811
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow
    from dudecmd.ui.theme import load_theme

    w = MainWindow(service, Bridge(service), load_theme("nova"))
    w.show()
    calls = []
    w.show_undoable("Keybind added: Left Alt + 5.", lambda: calls.append(1) or "Took it back.")
    assert not w.message_undo.isHidden()
    w.message_undo.click()
    assert calls == [1] and w.message_label.text() == "Took it back."
    assert w.message_undo.isHidden()
    w.show_undoable("Keybind added.", lambda: "x")
    w._message("Something else")  # a new message takes the Undo with it
    assert w.message_undo.isHidden() and w._undo_fn is None


def test_status_bar_offers_to_bind_voiced_unbound_actions_once(service, qapp, monkeypatch):  # noqa: F811
    from dudecmd.binds.combo import Combo
    from dudecmd.importer.model import STATUS_UNBOUND
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow
    from dudecmd.ui.theme import load_theme

    w = MainWindow(service, Bridge(service), load_theme("nova"))
    w._clear_message()
    unbound = [a for a in service.index.actions if a.status == STATUS_UNBOUND]
    assert unbound and not any(Combo.from_bind(b) for b in unbound[0].binds)
    w._offer_binds()
    assert w.message_undo.isHidden()  # no commands on them yet: nothing to offer
    service.commands.add(unbound[0].id, ["cool it down"])
    w._offer_binds()
    assert "1 action has commands" in w.message_label.text()
    assert w.message_undo.text() == "Bind Them" and not w.message_undo.isHidden()
    called = []
    monkeypatch.setattr(w.commands_tab, "bind_unbound", lambda: called.append(1))
    w.message_undo.click()
    assert called == [1]
    w._clear_message()
    w._offer_binds()
    assert w.message_undo.isHidden()  # once a session


def test_stick_setup_check_shows_as_a_tip(service, qapp, monkeypatch):  # noqa: F811
    from dudecmd import system
    from dudecmd.triggers.joystick import DeviceTable
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.test_tab import TestTab

    class Hub:
        table = DeviceTable()

    Hub.table.add(0, "0300f80034120000adbe000000000000", "vJoy Device", axes=8)
    monkeypatch.setattr(system, "gremlin_running", lambda: False)
    tab = TestTab(service, Bridge(service))
    tab.stick_hub = Hub()
    tab.check_sticks()
    assert [t.key for t in tab.stick_tips] == ["sticks:no_gremlin"]
    texts = [w.text() for w in tab.coach.findChildren(type(tab.coach.intro))]
    assert any("Joystick Gremlin isn't running" in t for t in texts)
    tab._dismiss("sticks:no_gremlin", True)
    tab._coach()
    assert "sticks:no_gremlin" in service.config["ui"]["coach_dismissed"]


def test_a_settings_change_reaches_the_app_while_settings_is_open(service, qapp):  # noqa: F811
    from PySide6.QtCore import QTimer

    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow
    from dudecmd.ui.settings import SettingsDialog
    from dudecmd.ui.theme import load_theme

    w = MainWindow(service, Bridge(service), load_theme("nova"))
    seen = {}

    def flip() -> None:
        d = qapp.activeModalWidget()  # the one open now, not one left from a test before
        assert isinstance(d, SettingsDialog)
        d.ensure_all()
        d.contracts_on.setChecked(not d.contracts_on.isChecked())
        d.save_now()
        seen["live"] = service.config["contracts"]["enabled"]
        seen["was"] = d.contracts_on.isChecked()
        d.accept()

    calls = []
    w._contracts_changed = lambda: calls.append(1)  # the app catching up, per save
    QTimer.singleShot(0, flip)
    w.open_settings("Overlays")
    assert seen["live"] is seen["was"] and calls  # saved, and the app told, before Close
    w.close()
    w.deleteLater()
