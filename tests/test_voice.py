from __future__ import annotations

import json
import xml.etree.ElementTree as ET

import numpy as np
import pytest

from dudecmd.feedback.packs import VoicePack, discover_packs
from dudecmd.importer.actionmaps import parse_actionmaps
from dudecmd.importer.localization import Labels, parse_global_ini
from dudecmd.importer.merge import merge
from dudecmd.importer.model import ActionIndex
from dudecmd.importer.profile import parse_profile
from dudecmd.input.base import RecordingSender
from dudecmd.matching.conflicts import check_phrases
from dudecmd.matching.matcher import PRESETS, Matcher
from dudecmd.matching.normalize import normalize
from dudecmd.pipeline import (
    EXECUTE,
    NOT_AVAILABLE,
    OPEN_MIC_MIN_SCORE,
    REJECT,
    ActivityLog,
    Job,
    VoicePipeline,
    bind_key,
    choose_bind,
)
from dudecmd.speech.capture import (
    BLOCK,
    MAX_CLIP_S,
    PRE_ROLL_S,
    SAMPLE_RATE,
    ClipBuffer,
    UtteranceDetector,
)
from dudecmd.speech.engine import looks_degenerate
from dudecmd.store.commands import Command, CommandSet, load_commands, save_commands
from dudecmd.store.config import load_config, save_config
from dudecmd.triggers.base import PushToTalkState, Trigger

# -- normalize ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Shields to two, please.", "shields to 2"),
        ("shields to 2", "shields to 2"),
        ("Uh, power to one hundred and five!", "power to 105"),
        ("twenty-five", "25"),
        ("set speed one hundred", "set speed 100"),
        ("Okay   deploy   LANDING gear", "deploy landing gear"),
        ("oh no", "oh no"),
        ("", ""),
    ],
)
def test_normalize(text, expected):
    assert normalize(text) == expected


def test_custom_fillers():
    assert normalize("please engage", fillers=["engage"]) == "please"


# -- matcher ---------------------------------------------------------------------------------


@pytest.fixture
def matcher():
    m = Matcher()
    m.set_phrases(
        {
            "gear": ["landing gear", "deploy landing gear"],
            "power": ["power on"],
            "lights": ["lights on"],
            "shields": ["shields to two"],
        }
    )
    return m


def test_exact_after_normalization(matcher):
    r = matcher.match("Shields to 2.")
    assert r.accepted and r.command_id == "shields" and r.reason == "exact"


def test_exact_match_names_the_phrase_that_was_said(matcher):
    r = matcher.match("deploy landing gear")
    assert r.reason == "exact" and r.phrase == "deploy landing gear"


def test_fuzzy_accept(matcher):
    r = matcher.match("the landing gear")
    assert r.accepted and r.command_id == "gear" and r.score >= 85


def test_partial_phrase_inside_other_speech_is_rejected(matcher):
    r = matcher.match("power down the ship")
    assert not r.accepted and r.command_id == "power"  # names the best candidate for the log


def test_margin_rule():
    m = Matcher()
    m.set_phrases({"a": ["shields on"], "b": ["shields of"]})
    r = m.match("shields onf")
    assert not r.accepted and "too close" in r.reason


def test_same_phrase_on_two_commands_rejected():
    m = Matcher()
    m.set_phrases({"a": ["go"], "b": ["go"]})
    assert not m.match("go").accepted


def test_presets_and_empty(matcher):
    assert PRESETS == {"strict": 90.0, "normal": 85.0, "loose": 78.0}
    assert matcher.match("um uh").reason == "empty transcript"
    assert Matcher().match("hello").reason == "no phrases saved"


# -- conflicts --------------------------------------------------------------------------------


def test_conflicts():
    others = {"x": ["deploy landing gear", "shields off"], "y": ["power on"]}
    found = check_phrases("me", ["retract landing gear", "shields on", "Power On!"], others)
    kinds = {(c.phrase, c.other_phrase, c.blocking) for c in found}
    assert ("retract landing gear", "deploy landing gear", False) in kinds
    assert ("shields on", "shields off", False) in kinds
    assert ("Power On!", "power on", True) in kinds
    assert not check_phrases("me", ["mining mode"], {"z": ["stealth mode"]})
    assert not check_phrases("x", ["shields off"], others)  # own phrases ignored


# -- capture buffer ----------------------------------------------------------------------------


def blocks(seconds, value=0.1):
    n = int(seconds * SAMPLE_RATE)
    return np.full(n, value, np.float32)


def test_pre_roll_and_clip():
    b = ClipBuffer()
    b.feed(blocks(1.0, 0.01))  # long before the press
    b.feed(blocks(0.2, 0.02))  # last 300 ms before the press: 0.1 s of 0.01 + 0.2 s of 0.02
    b.start()
    b.feed(blocks(0.5, 0.5))
    clip = b.stop()
    pre = int(PRE_ROLL_S * SAMPLE_RATE)
    assert clip.size == pre + int(0.5 * SAMPLE_RATE)
    assert np.allclose(clip[pre:], 0.5)
    assert np.allclose(clip[pre - int(0.2 * SAMPLE_RATE) : pre], 0.02)


def test_short_tap_is_discarded_and_long_clip_cut():
    b = ClipBuffer()
    b.feed(blocks(0.5))
    b.start()
    b.feed(blocks(0.2))
    assert b.stop() is None
    b.start()
    for _ in range(100):
        b.feed(blocks(0.1))
    assert b.stop().size == int(MAX_CLIP_S * SAMPLE_RATE)


def test_degenerate_detection():
    assert looks_degenerate("open open open open open open")
    assert not looks_degenerate("increase power to engines")
    assert not looks_degenerate("")


# -- push-to-talk -------------------------------------------------------------------------------


def test_trigger_parse():
    assert Trigger.parse("LAlt+V") == Trigger("keyboard", "v", ("lalt",))
    assert Trigger.parse("mouse5").device == "mouse"
    with pytest.raises(ValueError):
        Trigger.parse("mwheel_up")
    with pytest.raises(ValueError):
        Trigger.parse("hmd_yaw")


def test_hold_to_talk_with_two_triggers():
    calls = []
    st = PushToTalkState(
        [Trigger.parse("f10"), Trigger.parse("mouse4"), Trigger.parse("lalt+v")],
        lambda: calls.append("start"),
        lambda: calls.append("stop"),
    )
    f10, m4 = ("key", 0x44, False), ("mouse", 4)
    st.event(f10, True)
    st.event(f10, True)  # auto-repeat
    st.event(m4, True)  # second trigger while held: nothing extra
    st.event(f10, False)
    assert calls == ["start"]
    st.event(m4, False)  # last trigger released
    assert calls == ["start", "stop"]


def test_modifier_trigger():
    calls = []
    st = PushToTalkState(
        [Trigger.parse("lalt+v")], lambda: calls.append(1), lambda: calls.append(0)
    )
    v, lalt = ("key", 0x2F, False), ("key", 0x38, False)
    st.event(v, True)
    st.event(v, False)
    assert calls == []  # v alone does nothing
    st.event(lalt, True)
    st.event(v, True)
    st.event(lalt, False)
    st.event(v, False)
    assert calls == [1, 0]


# -- voice packs --------------------------------------------------------------------------------


def test_beeps_pack_and_fallbacks(tmp_path):
    packs = discover_packs()
    assert any(p.name == "Beeps" for p in packs)
    pack = tmp_path / "mini"
    pack.mkdir()
    beeps = next(p for p in packs if p.name == "Beeps")
    for name in ("confirmed", "repeat"):
        (pack / f"{name}.wav").write_bytes(beeps.clips[name][0].read_bytes())
    (pack / "confirmed_2.wav").write_bytes(beeps.clips["confirmed"][0].read_bytes())
    (pack / "pack.json").write_text(json.dumps({"name": "Mini"}))
    vp = VoicePack.load(pack)
    assert vp.valid and len(vp.clips["confirmed"]) == 2
    assert vp.pick("unavailable").name == "repeat.wav"
    assert vp.pick("aborted") is None
    (pack / "repeat.wav").unlink()
    assert not VoicePack.load(pack).valid


# -- stores -------------------------------------------------------------------------------------


def test_stores_roundtrip_and_backup(tmp_path, monkeypatch):
    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path))
    cfg = load_config()
    assert cfg["recognition"]["sensitivity"] == "loose"
    assert cfg["recognition"]["tier"] == "light"
    cfg["push_to_talk"]["triggers"] = ["f10"]
    save_config(cfg)
    save_config(cfg)
    assert (tmp_path / "config.json.bak").is_file()
    assert load_config()["push_to_talk"]["triggers"] == ["f10"]

    cs = CommandSet([Command("c_01", "a/b", ["hi"], uses=3)])
    save_commands(cs)
    (tmp_path / "commands.json.bak").write_text((tmp_path / "commands.json").read_text())
    (tmp_path / "commands.json").write_text("{broken")
    assert load_commands().commands[0].uses == 3  # falls back to .bak


def test_damaged_files_load_with_defaults_instead_of_failing(tmp_path, monkeypatch):
    """Hand-edited or broken files: wrong types fall back to defaults, never a crash."""
    import json

    from dudecmd.store.commands import is_command_set

    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path))
    p = tmp_path / "set.json"
    for data in ("x", [], {"commands": ["x", None]}, {"commands": "x"}):
        p.write_text(json.dumps(data))
        assert load_commands(p).commands == []
    p.write_text(json.dumps({"commands": [
        {"id": "c_01", "action_id": "a", "phrases": "gear up", "uses": "lots", "hold_ms": "x"},
        {"id": "c_01", "action_id": "b", "phrases": ["dupe"]},  # the same id again
    ], "sequences": [{"id": "s_01", "steps": "nope", "uses": None}]}))  # fmt: skip
    cs = load_commands(p)
    assert [(c.id, c.phrases, c.uses, c.hold_ms) for c in cs.commands] == [
        ("c_01", ["gear up"], 0, 0)
    ]
    assert cs.sequences[0].steps == [] and cs.phrases_by_use() == ["gear up"]
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"recognition": "x", "audio": {"input_device": None}}))
    c = load_config()
    assert c["recognition"]["sensitivity"] == "loose" and c["audio"]["input_device"] is None
    cfg.write_text(json.dumps({"recognition": {"sensitivity": "weird", "fillers": "um"}}))
    assert load_config()["recognition"]["sensitivity"] == "loose"
    assert isinstance(load_config()["recognition"]["fillers"], list)
    # Only real command sets can be opened (opening anything else would save over it).
    assert is_command_set(p)
    p.write_text(json.dumps({"format": "void-command-sequences", "sequences": []}))
    assert not is_command_set(p)
    p.write_text(json.dumps({"hello": 1}))
    assert not is_command_set(p)


def test_a_damaged_active_set_is_kept_before_anything_saves_over_it(tmp_path, monkeypatch):
    from dudecmd.service import VoiceService

    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path))
    cfg = load_config()
    path = tmp_path / "mine.json"
    path.write_text("{this isn't json")
    cfg["command_set"] = str(path)
    VoiceService(cfg)
    kept = [f for f in tmp_path.iterdir() if "damaged" in f.name]
    assert len(kept) == 1 and kept[0].read_text() == "{this isn't json"


def test_example_commands_json_from_spec():
    data = {
        "schema": 1,
        "commands": [
            {
                "id": "c_01",
                "action_id": "spaceship_general/v_toggle_landing_system",
                "phrases": ["landing gear", "deploy landing gear", "retract landing gear"],
                "enabled": True,
            }
        ],
        "macros": [{"id": "m_01", "name": "Stealth mode", "phrases": [], "steps": []}],
    }
    cs = CommandSet.from_json(data)
    assert cs.phrases() == {"c_01": data["commands"][0]["phrases"]}
    # Older "macros" files load as sequences.
    assert cs.to_json()["sequences"] == [
        {"id": "m_01", "name": "Stealth mode", "phrases": [], "steps": [], "enabled": True}
    ]


# -- pipeline (fakes for engine and feedback) ---------------------------------------------


class FakeEngine:
    def __init__(self, text):
        self.text = text
        self.vocab = None

    def set_vocabulary(self, phrases):
        self.vocab = phrases

    def transcribe(self, audio):
        from dudecmd.speech.engine import Transcript

        return Transcript(self.text, 1.0, 5.0)


class FakeFeedback:
    def __init__(self):
        self.played = []

    def play(self, name):
        self.played.append(name)

    def has(self, _clip):
        return True

    def answered(self, actions):
        self.asked = actions

    def acknowledge(self, reply=None):
        if reply != "silent":
            self.played.append(reply or "confirmed")


@pytest.fixture
def index(profile_xml, actionmaps_xml, global_ini):
    profile = parse_profile(ET.fromstring(profile_xml))
    user = parse_actionmaps(ET.fromstring(actionmaps_xml))
    actions = merge(profile, user, Labels(parse_global_ini(global_ini)))
    return ActionIndex("LIVE", "english", actions, profile.activation_modes, user.devices)


def make_pipeline(index, text, commands, tmp_path):
    fb = FakeFeedback()
    sender = RecordingSender()
    p = VoicePipeline(
        engine=FakeEngine(text),
        matcher=Matcher(),
        commands=commands,
        index=index,
        sender=sender,
        guard=None,
        feedback=fb,
        activity=ActivityLog(tmp_path / "activity.log"),
    )
    return p, sender, fb


def run_once(p):
    d = p.process(np.zeros(16000, np.float32), 0.0)
    if d.kind == EXECUTE:
        job = p._exec_q.get_nowait()
        p.run_job(Job(job.decision, job.t_release))
    return d


def test_pipeline_executes_and_confirms(index, tmp_path):
    cs = CommandSet([Command("c_01", "ship_general/v_toggle_gear", ["landing gear"])])
    p, sender, fb = make_pipeline(index, "Landing gear.", cs, tmp_path)
    d = run_once(p)
    assert d.kind == EXECUTE
    assert sender.sequence() == ["down lalt", "down g", "up g", "up lalt"]  # the user's rebind
    assert fb.played == ["confirmed"]
    assert cs.commands[0].uses == 1
    entry = p.activity.entries[-1]
    assert entry.command == "Landing Gear (Toggle)" and entry.outcome.startswith("sent tap")
    assert (tmp_path / "activity.log").read_text().count("\n") == 1


def test_confirm_sound_plays_on_recognition_before_keys(index, tmp_path):
    cs = CommandSet([Command("c_01", "ship_general/v_toggle_gear", ["landing gear"])])
    p, sender, fb = make_pipeline(index, "Landing gear.", cs, tmp_path)
    assert p.process(np.zeros(16000, np.float32), 0.0).kind == EXECUTE
    assert fb.played == ["confirmed"] and sender.events == []  # queued, nothing sent yet
    job = p._exec_q.get_nowait()
    p.run_job(Job(job.decision, job.t_release))
    assert fb.played == ["confirmed"] and sender.events  # no second sound after the keys


def test_pipeline_rejects_with_repeat(index, tmp_path):
    cs = CommandSet([Command("c_01", "ship_general/v_toggle_gear", ["landing gear"])])
    p, sender, fb = make_pipeline(index, "what time is it", cs, tmp_path)
    assert run_once(p).kind == REJECT
    assert sender.events == [] and fb.played == ["repeat"]
    assert p.activity.entries[-1].command.startswith("no match")


def test_pipeline_unavailable_and_missing(index, tmp_path):
    cs = CommandSet(
        [
            Command("c_01", "ship_general/v_eject", ["eject"]),  # joystick only
            Command("c_02", "ship_general/v_removed_by_patch", ["old thing"]),
        ]
    )
    p, sender, fb = make_pipeline(index, "eject", cs, tmp_path)
    assert run_once(p).kind == NOT_AVAILABLE
    p.engine.text = "old thing"
    d = run_once(p)
    assert d.kind == NOT_AVAILABLE and d.note.startswith("Missing action")
    assert sender.events == [] and fb.played == ["unavailable", "unavailable"]


def test_disabled_commands_are_not_matched(index, tmp_path):
    cs = CommandSet([Command("c_01", "ship_general/v_toggle_gear", ["landing gear"], False)])
    p, sender, _ = make_pipeline(index, "landing gear", cs, tmp_path)
    assert run_once(p).kind == REJECT


def test_bind_choice(index):
    fire = next(a for a in index.actions if a.id == "ship_general/v_fire")
    assert bind_key(choose_bind(fire, None)) == "mouse:mouse4"
    gear = next(a for a in index.actions if a.id == "ship_general/v_toggle_gear")
    assert bind_key(choose_bind(gear, "keyboard:lalt+g")) == "keyboard:lalt+g"
    assert bind_key(choose_bind(gear, "keyboard:gone")) == "keyboard:lalt+g"


def test_vocabulary_most_used_first(index, tmp_path):
    cs = CommandSet(
        [Command("a", "x/a", ["rare"], uses=1), Command("b", "x/b", ["common", "often"], uses=9)]
    )
    p, _, _ = make_pipeline(index, "", cs, tmp_path)
    assert p.engine.vocab == ["common", "often", "rare"]


def test_clip_buffer_copies_reused_callback_buffer():
    """The audio callback reuses one array; the clip must keep every block's own samples."""
    import numpy as np

    from dudecmd.speech.capture import BLOCK, ClipBuffer

    buf = ClipBuffer()
    shared = np.zeros((BLOCK, 1), dtype=np.float32)
    buf.start()
    for i in range(20):
        shared[:, 0] = i / 100
        buf.feed(shared[:, 0])
    audio = buf.stop()
    blocks = audio[-20 * BLOCK :].reshape(20, BLOCK)
    assert [round(float(b[0]), 2) for b in blocks] == [i / 100 for i in range(20)]


# -- Open Mic ------------------------------------------------------------------------------


def feed_all(det, audio):
    """Feed audio in 30 ms blocks; return the utterances that came out."""
    out = []
    for i in range(0, audio.size, BLOCK):
        u = det.feed(audio[i : i + BLOCK])
        if u is not None:
            out.append(u)
    return out


def test_open_mic_cuts_one_utterance():
    det = UtteranceDetector()
    audio = np.concatenate([blocks(1.0, 0.001), blocks(0.8, 0.1), blocks(1.0, 0.001)])
    (u,) = feed_all(det, audio)
    # Pre-roll + the speech + the quiet tail that ended it.
    assert 0.8 * SAMPLE_RATE < u.size < 2.0 * SAMPLE_RATE
    assert not det.active


def test_open_mic_ignores_clicks_long_talk_and_steady_noise():
    det = UtteranceDetector()
    quiet = blocks(1.0, 0.001)
    assert feed_all(det, np.concatenate([quiet, blocks(0.06, 0.2), quiet])) == []  # a click
    assert feed_all(det, np.concatenate([quiet, blocks(0.15, 0.2), quiet])) == []  # too short
    assert feed_all(det, np.concatenate([quiet, blocks(5.0, 0.1), quiet])) == []  # talk
    # Steady loud sound: never an utterance, and the bar rises above it.
    assert feed_all(det, blocks(20.0, 0.05)) == []
    assert det.threshold > 0.05


def test_open_mic_stays_silent_unless_a_command_runs(index, tmp_path):
    cs = CommandSet([Command("c_01", "ship_general/v_toggle_gear", ["landing gear"])])
    p, sender, fb = make_pipeline(index, "what time is it", cs, tmp_path)
    d = p.process(np.zeros(16000, np.float32), 0.0, open_mic=True)
    assert d.kind == REJECT and fb.played == [] and not p.activity.entries
    assert p.last_transcript is None
    # Opted in to seeing misses: listed, still silent.
    p.open_mic_history = True
    p.process(np.zeros(16000, np.float32), 0.0, open_mic=True)
    assert fb.played == [] and p.activity.entries[-1].outcome.startswith("Open Mic")

    p, sender, fb = make_pipeline(index, "Landing gear.", cs, tmp_path)
    d = p.process(np.zeros(16000, np.float32), 0.0, open_mic=True)
    assert d.kind == EXECUTE
    job = p._exec_q.get_nowait()
    p.run_job(job)
    assert fb.played == ["confirmed"]


def test_open_mic_needs_a_closer_match(index, tmp_path):
    cs = CommandSet([Command("c_01", "ship_general/v_toggle_gear", ["landing gear"])])
    p, _, fb = make_pipeline(index, "landing gir", cs, tmp_path)
    assert p.matcher.match("landing gir").accepted  # fine for push-to-talk...
    assert p.matcher.match("landing gir").score < OPEN_MIC_MIN_SCORE
    d = p.process(np.zeros(16000, np.float32), 0.0, open_mic=True)
    assert d.kind == REJECT and fb.played == []  # ...not for Open Mic


def test_open_mic_never_queues_a_backlog(index, tmp_path):
    cs = CommandSet([Command("c_01", "ship_general/v_toggle_gear", ["landing gear"])])
    p, _, _ = make_pipeline(index, "x", cs, tmp_path)
    assert p.heard(np.zeros(16000, np.float32))
    assert not p.heard(np.zeros(16000, np.float32))  # first one still waiting
    p.muted = True
    p._recog_q.get_nowait()
    assert not p.heard(np.zeros(16000, np.float32))


def test_variants_never_repeat_back_to_back(tmp_path):
    import random

    beeps = next(p for p in discover_packs() if p.name == "Beeps")
    pack = tmp_path / "v"
    pack.mkdir()
    for name in ("confirmed", "confirmed_2", "confirmed_3", "repeat"):
        (pack / f"{name}.wav").write_bytes(beeps.clips["confirmed"][0].read_bytes())
    vp = VoicePack.load(pack)
    rng = random.Random(1)
    picks = [vp.pick("confirmed", rng) for _ in range(200)]
    assert all(a != b for a, b in zip(picks, picks[1:], strict=False))
    assert len(set(picks)) == 3
    assert vp.pick("repeat", rng) == vp.pick("repeat", rng)  # only one: it may repeat


def test_bundled_tone_packs():
    names = {p.name: p for p in discover_packs()}
    assert {"Beeps", "Cockpit", "Radio"} <= set(names)
    for name in ("Beeps", "Cockpit", "Radio"):
        p = names[name]
        for clip in ("confirmed", "repeat", "unavailable", "aborted"):
            assert len(p.clips[clip]) >= 2, (name, clip)


def test_bundled_voice_packs_match_the_script():
    """Every scripted line has a clip in its character's pack."""
    import csv
    from collections import Counter
    from pathlib import Path

    csv_path = Path(__file__).parents[1] / "voice-lines" / "cast2" / "lines.csv"
    with open(csv_path, encoding="utf-8") as f:
        want = Counter((r["pack"], r["clip"]) for r in csv.DictReader(f))
    names = {p.name: p for p in discover_packs()}
    for (pack, clip), n in want.items():
        assert pack in names, pack
        assert len(names[pack].clips.get(clip, [])) == n, (pack, clip)
        files = {f.name.lower() for f in names[pack].folder.glob("*.ogg")}
        assert files == set(names[pack].captions), pack  # a caption for every clip


# -- voice-line import (post-processing) -----------------------------------------------


def _voice(seconds, freq=220.0, rate=48_000):
    """A stand-in for a spoken line: a buzzy tone with a syllable-like envelope."""
    t = np.arange(int(seconds * rate)) / rate
    x = np.sign(np.sin(2 * np.pi * freq * t)) * 0.3 * (0.6 + 0.4 * np.sin(2 * np.pi * 4 * t))
    return x.astype(np.float32)


def test_split_uses_the_longest_breaks_when_the_count_is_known():
    from dudecmd.feedback import postprocess as pp

    silence = lambda s: np.zeros(int(s * pp.RATE), np.float32)  # noqa: E731
    # Three lines; the second has a long pause inside ("Copy. ... Executing.").
    take = np.concatenate(
        [
            silence(0.3),
            _voice(0.4),
            silence(1.5),
            _voice(0.3),
            silence(0.9),
            _voice(0.4),
            silence(1.5),
            _voice(0.5),
            silence(0.3),
        ]
    )
    assert len(pp.split_on_silence(take)) == 4  # every pause over 0.8 s
    parts = pp.split_on_silence(take, expected=3)
    assert len(parts) == 3
    assert 1.4 < parts[1].size / pp.RATE < 1.8  # both halves of line 2 kept together
    assert pp.split_margin(take, 3) > 1.5


def test_loudness_matches_the_standard_and_normalize_hits_the_target():
    from dudecmd.feedback import postprocess as pp

    t = np.arange(pp.RATE * 2) / pp.RATE
    sine = np.sin(2 * np.pi * 997 * t).astype(np.float32)  # 0 dBFS 997 Hz = -3.01 LUFS
    assert abs(pp.loudness(sine) - (-3.01)) < 0.2
    out = pp.normalize(_voice(0.8) * 0.05)
    assert abs(pp.loudness(out) - pp.TARGET_LUFS) < 1.5
    assert np.max(np.abs(out)) <= pp.PEAK_LIMIT + 1e-6


def test_trim_and_wav_roundtrip(tmp_path):
    from dudecmd.feedback import postprocess as pp
    from dudecmd.feedback.packs import read_wav

    a = np.concatenate([np.zeros(pp.RATE), _voice(0.5), np.zeros(pp.RATE)])
    out = pp.process(a)
    assert 0.5 <= out.size / pp.RATE < 0.65
    pp.write_wav(tmp_path / "x.wav", out)
    clip = read_wav(tmp_path / "x.wav")
    assert clip.rate == 48_000 and clip.samples.size == out.size
    assert pp.decode(tmp_path / "x.wav").size == out.size


def _write_wav(path, samples, rate):
    import wave

    data = np.round(np.clip(samples, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1 if data.ndim == 1 else data.shape[1])
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data.tobytes())


def _tones(rate, seconds, freqs):
    t = np.arange(int(rate * seconds)) / rate
    return sum(0.3 * np.sin(2 * np.pi * f * t) for f in freqs)


def _db(a, b):
    a, b = a[2000:-2000], b[2000:-2000]  # leave out the edges
    return 20 * np.log10(np.sqrt(np.mean((a - b) ** 2)) / np.sqrt(np.mean(b**2)))


def test_custom_voice_decode_resamples_cleanly(tmp_path):
    from dudecmd.feedback import custom

    stereo = np.stack([_tones(44100, 1.5, [440, 6000]), _tones(44100, 1.5, [1000])], axis=1)
    _write_wav(tmp_path / "s.wav", stereo, 44100)
    out = custom.decode(tmp_path / "s.wav")
    assert out.shape == (72000, 2) and out.dtype == np.int16
    assert _db(out[:, 0] / 32767, _tones(48000, 1.5, [440, 6000])) < -60
    assert _db(out[:, 1] / 32767, _tones(48000, 1.5, [1000])) < -60

    _write_wav(tmp_path / "m.wav", _tones(22050, 1.0, [300]), 22050)
    mono = custom.decode(tmp_path / "m.wav")
    assert mono.shape == (48000,)


def test_resample_down_drops_what_cannot_fit():
    from dudecmd.feedback.audiofile import resample

    out = resample(_tones(96000, 1.0, [1000, 30000]).astype(np.float32), 96000, 48000)
    assert out.shape == (48000,)
    assert _db(out, _tones(48000, 1.0, [1000])) < -50  # 30 kHz is gone, 1 kHz untouched


def test_custom_voice_decode_rejects_other_files(tmp_path):
    from dudecmd.feedback import custom

    bad = tmp_path / "phone.m4a"
    bad.write_bytes(b"\0\0\0\x20ftypM4A " + bytes(200))
    with pytest.raises(custom.VoiceError, match="Couldn't read phone.m4a"):
        custom.decode(bad)
    _write_wav(tmp_path / "empty.wav", np.zeros(0), 48000)
    with pytest.raises(custom.VoiceError):
        custom.decode(tmp_path / "empty.wav")


def test_cast2_lines_batches_and_captions():
    import csv
    import sys
    from collections import Counter
    from pathlib import Path

    sys.path.insert(0, "tools")
    import voice_lines as vl

    rows = list(csv.DictReader(open(Path("voice-lines/cast2/lines.csv"), encoding="utf-8")))
    packs = {r["pack"] for r in rows}
    assert len(packs) == 9
    counts = Counter((r["pack"], r["clip"]) for r in rows)
    for pack in packs - {"Burnout"}:  # his replies came before these scripts
        for clip in ("confirmed", "repeat", "unavailable", "aborted"):
            assert counts[(pack, clip)] >= 5, (pack, clip)
    assert all(r["text"].startswith("[") for r in rows)  # every line has a delivery tag
    assert vl.caption("[Calm, dry] Done,  sir.") == "Done, sir."
    try:
        vl.use_cast("cast2")
        assert set(vl.PACKS) == packs and vl.BATCH == 0  # one take per kind of line
        assert vl.batches(list(range(12))) == [("", list(range(12)))]
        vl.BATCH = 5
        parts = vl.batches(list(range(12)))
        assert [s for s, _ in parts] == ["_a", "_b", "_c"] and parts[-1][1] == [10, 11]
    finally:
        sys.modules.pop("voice_lines", None)


def test_one_take_of_every_line_splits_into_named_clips(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace

    from dudecmd.feedback import postprocess as pp

    monkeypatch.syspath_prepend("tools")
    import voice_lines as vl

    try:
        vl.use_cast("cast3")
        order = vl.in_order(vl.read_lines()["C-H4L"])
        monkeypatch.setattr(vl, "REC_DIR", tmp_path / "recordings")
        # Each line gets its own length, and every third has a pause inside it.
        lengths = [0.5 + 0.02 * i for i in range(len(order))]
        pieces = []
        for i, secs in enumerate(lengths):
            if i % 3 == 0:
                half = _voice(secs / 2)
                pieces += [half, np.zeros(int(0.5 * 48_000), np.float32), half]
            else:
                pieces.append(_voice(secs))
            pieces.append(np.zeros(int(1.2 * 48_000), np.float32))
        take = tmp_path / "all.wav"
        pp.write_wav(take, np.concatenate(pieces[:-1]))
        vl.cmd_split(SimpleNamespace(file=str(take), pack="C-H4L"))
        out = tmp_path / "recordings" / "C-H4L"
        assert len(list(out.iterdir())) == len(order)
        for i, (clip, n, _text) in enumerate(order):
            want = lengths[i] + (0.5 if i % 3 == 0 else 0)
            got = pp.decode(out / f"{clip}_{n}.wav").size / pp.RATE
            assert abs(got - want) < 0.15, (clip, n)
        # A take with a line missing is refused, not misnamed.
        short = tmp_path / "short.wav"
        pp.write_wav(short, np.concatenate([_voice(0.5), np.zeros(48_000, np.float32)] * 5))
        monkeypatch.setattr(vl, "REC_DIR", tmp_path / "none")
        with pytest.raises(SystemExit):
            vl.cmd_split(SimpleNamespace(file=str(short), pack="C-H4L"))
        assert not (tmp_path / "none").exists()
    finally:
        sys.modules.pop("voice_lines", None)


def test_retired_voices_move_to_the_new_cast(tmp_path):
    import json

    from dudecmd.feedback.player import FeedbackPlayer, FeedbackSettings
    from dudecmd.store.config import load_config

    names = {p.name for p in discover_packs()}
    for old, new in (("Commander", "Jeeves"), ("Deckhand", "Joe"), ("Ops", "Officer")):
        assert old not in names and new in names
        path = tmp_path / f"{old}.json"
        path.write_text(json.dumps({"feedback": {"pack": old}}))
        assert load_config(path)["feedback"]["pack"] == new
    player = FeedbackPlayer(FeedbackSettings(pack=None))
    assert player.pack_named("Commander").name == "Jeeves"  # a command's own reply voice


def test_a_pack_of_ogg_clips_loads_and_plays(tmp_path):
    soundfile = pytest.importorskip("soundfile")
    from dudecmd.feedback.packs import VoicePack, read_clip

    t = np.arange(24_000) / 48_000
    for name in ("confirmed.ogg", "confirmed_2.ogg", "repeat.ogg"):
        soundfile.write(tmp_path / name, 0.3 * np.sin(2 * np.pi * 440 * t), 48_000, format="OGG")
    (tmp_path / "pack.json").write_text('{"name": "Test", "captions": {"repeat.ogg": "Again?"}}')
    pack = VoicePack.load(tmp_path)
    assert pack.valid and len(pack.clips["confirmed"]) == 2
    assert pack.caption(pack.pick("repeat"), "repeat") == "Again?"
    clip = read_clip(pack.pick("confirmed"))
    assert clip.rate == 48_000 and clip.samples.ndim == 1 and clip.samples.size == 24_000


def test_voice_gallery_groups_and_sorts_voices():
    import os
    from types import SimpleNamespace

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])

    from dudecmd.ui.widgets.voice_gallery import VoiceGallery

    def pack(name, words=True, mine=False):
        return SimpleNamespace(
            name=name, description="", captions={"a": "b"} if words else {}, mine=mine
        )

    g = VoiceGallery()
    packs = [
        pack("zed"),
        pack("Radio", False),
        pack("Alpha"),
        pack("Beeps", False),
        pack("me", mine=True),
    ]
    g.set_voices(packs, lambda p: p.mine)
    groups = [[t.name for t in tiles] for _h, _g, tiles in g._sections]
    assert groups == [["Alpha", "zed"], ["Beeps", "Radio"], ["me"]]
    got = []
    g.changed.connect(got.append)
    g.set_current("Radio")
    assert g.current() == "Radio" and got == ["Radio"]


@pytest.mark.parametrize(
    "heard",
    [
        "Stealth, stealth.",
        "stealth stealth stealth",
        "Landing gear, landing gear.",
        "landing landing gear",
    ],
)
def test_a_command_heard_twice_still_matches(heard):
    from dudecmd.matching.normalize import collapse_repeats

    m = Matcher()
    m.set_phrases({"c_01": ["stealth"], "c_02": ["landing gear"], "c_03": ["fire fire"]})
    r = m.match(heard)
    assert r.accepted and r.command_id in ("c_01", "c_02")
    # A phrase saved with a doubled word still matches as saved.
    assert m.match("fire fire").command_id == "c_03"
    assert collapse_repeats("power on power on") == "power on"


@pytest.mark.parametrize("voice_has_it", [True, False])
def test_status_report_is_its_own_answer(index, tmp_path, voice_has_it):
    """No "Done." in front of the spoken report. A voice that can't say it still replies."""
    p, _sender, fb = make_pipeline(index, "status report", CommandSet([]), tmp_path)
    fb.has = lambda _clip: voice_has_it
    asked = []
    p.on_app = asked.append
    p.process(np.zeros(16000, np.float32), 0.0)
    assert asked == ["status"]
    assert fb.played == ([] if voice_has_it else ["confirmed"])
