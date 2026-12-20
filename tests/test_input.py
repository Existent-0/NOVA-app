from __future__ import annotations

import os
import sys
import threading
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from dudecmd.importer.model import Bind
from dudecmd.importer.profile import parse_profile
from dudecmd.input import keymap
from dudecmd.input.activation import (
    CONTINUOUS,
    DOUBLE_TAP,
    HOLD,
    TAP,
    TimingSettings,
    UnsupportedBind,
    build_plan,
    classify,
)
from dudecmd.input.base import RecordingSender
from dudecmd.input.player import ABORTED, GUARD_FAILED, OK, play

SAMPLES = Path(__file__).parent / "samples"

# Tokens that aren't buttons: axes, head tracking, and a mouse chord we don't send.
NOT_PRESSABLE = {"hmd_pitch", "hmd_roll", "hmd_yaw", "maxis_x", "maxis_y", "maxis_z", "mouse1_2"}


def fixture_tokens() -> list[str]:
    lines = (SAMPLES / "sc_key_tokens.txt").read_text().splitlines()
    return [t for t in lines if t and not t.startswith("#")]


# -- keymap ------------------------------------------------------------------------


@pytest.mark.parametrize("token", fixture_tokens())
def test_every_game_token_is_mapped(token):
    info = keymap.lookup(token)
    if token in NOT_PRESSABLE:
        assert info is None
    else:
        assert info is not None, token


def _real_profile_paths() -> list[Path]:
    roots = [Path(__file__).parents[1] / "out" / "cache"]
    if os.environ.get("APPDATA"):
        roots.append(Path(os.environ["APPDATA"]) / "NOVA" / "cache")
    return [p for r in roots if r.is_dir() for p in r.glob("*/defaultProfile.xml")]


@pytest.mark.skipif(not _real_profile_paths(), reason="no cached game profile on this machine")
def test_every_token_in_cached_game_profile_is_mapped():
    for path in _real_profile_paths():
        profile = parse_profile(ET.parse(path).getroot())
        for amap in profile.action_maps:
            for action in amap.actions:
                for b in action.binds:
                    if b.slot not in ("keyboard", "mouse"):
                        continue
                    for t in [*b.modifiers, b.input]:
                        if keymap.normalize_token(t) not in NOT_PRESSABLE:
                            assert keymap.is_supported(t), (path, action.name, t)


def test_scan_codes_and_extended_flags():
    def sc(t):
        k = keymap.lookup(t)
        return k.scan, k.extended

    assert sc("a") == (0x1E, False)
    assert sc("lalt") == (0x38, False)
    assert sc("ralt") == (0x38, True)
    assert sc("rctrl") == (0x1D, True)
    assert sc("np_enter") == (0x1C, True)
    assert sc("enter") == (0x1C, False)
    assert sc("np_divide") == (0x35, True)
    for t in ("up", "down", "left", "right", "insert", "delete", "home", "end", "pgup", "pgdn"):
        assert keymap.lookup(t).extended, t
    assert keymap.lookup("]").token == "rbracket"
    assert keymap.lookup("K").scan == 0x25
    assert keymap.lookup("mouse4").button == 4
    assert keymap.lookup("mwheel_down").wheel == -1


def test_scan_codes_are_unique():
    seen = {}
    for t in keymap.known_tokens():
        k = keymap.lookup(t)
        if k.kind != keymap.KIND_KEY or t == "pause":
            continue
        code = (k.scan, k.extended)
        assert code not in seen, (t, seen.get(code))
        seen[code] = t


# -- activation planning ----------------------------------------------------------------


@pytest.fixture
def modes(profile_xml):
    return parse_profile(ET.fromstring(profile_xml)).activation_modes


def kb(text, mode=None, **kw):
    *mods, key = text.split("+")
    return Bind("keyboard", 1, key, mods, activation_mode=mode, **kw)


def test_tap_with_modifiers_exact_sequence(modes):
    plan = build_plan(kb("lalt+lshift+q", "press"), modes)
    assert plan.family == TAP
    assert plan.describe() == [
        "down lalt",
        "wait 15",
        "down lshift",
        "wait 15",
        "down q",
        "wait 40",
        "up q",
        "wait 15",
        "up lshift",
        "wait 15",
        "up lalt",
    ]


def test_double_tap(modes):
    plan = build_plan(kb("q", "double_tap"), modes)
    assert plan.family == DOUBLE_TAP
    assert plan.describe() == ["down q", "wait 40", "up q", "wait 60", "down q", "wait 40", "up q"]


def test_long_hold_uses_profile_threshold(modes):
    plan = build_plan(kb("backspace", "delayed_press_long"), modes)
    assert plan.family == HOLD
    assert plan.describe() == ["down backspace", "wait 1600", "up backspace"]  # 1.5 s + 100 ms


def test_tap_stays_under_release_threshold(modes):
    settings = TimingSettings(tap_ms=400)
    plan = build_plan(kb("n", "tap"), modes, settings)  # tap: releaseTriggerThreshold 0.25
    assert plan.describe() == ["down n", "wait 220", "up n"]


def test_continuous_hold_default_and_override(profile_xml):
    profile = parse_profile(ET.fromstring(profile_xml))
    modes = profile.activation_modes
    inline = "inline:ship_general/v_cooler_up"  # onPress + onHold
    assert build_plan(kb("x", inline), modes).describe() == ["down x", "wait 1000", "up x"]
    p = build_plan(kb("x", inline), modes, hold_ms=2500)
    assert (p.family, p.duration_ms) == (CONTINUOUS, 2500)


def test_unknown_mode_is_tap_with_warning(modes):
    plan = build_plan(kb("n", "brand_new_mode"), modes)
    assert plan.family == TAP
    assert plan.warnings == ["Unknown activation mode 'brand_new_mode'; sending a tap."]


def test_rebind_multitap_forces_double_tap(modes):
    assert build_plan(kb("n", "press", multi_tap=2), modes).family == DOUBLE_TAP


def test_classify_real_mode_names():
    from dudecmd.importer.model import ActivationMode as M

    assert classify("hold", M("hold", on_press=True, on_release=True)) == CONTINUOUS
    assert classify("all", M("all", True, True, True)) == CONTINUOUS
    assert classify("smart_toggle", M("smart_toggle", True, False, True)) == TAP
    assert classify("delayed_hold", M("delayed_hold", True, press_trigger_threshold=0.25)) == HOLD
    assert (
        classify("press_quicker", M("p", True, False, True, release_trigger_threshold=0.15)) == TAP
    )
    assert classify(None, None) == TAP


def test_mouse_binds(modes):
    p = build_plan(Bind("mouse", 1, "mouse4", ["lalt"], "press"), modes)
    assert p.describe() == ["down lalt", "wait 15", "down mouse4", "wait 40", "up mouse4",
                            "wait 15", "up lalt"]  # fmt: skip
    w = build_plan(Bind("mouse", 1, "mwheel_up", [], "press"), modes)
    assert w.describe() == ["wheel mwheel_up"]


@pytest.mark.parametrize(
    "bind",
    [
        Bind("joystick", 1, "button3"),
        Bind("mouse", 1, "maxis_x"),
        Bind("keyboard", 1, "hmd_yaw"),
        Bind("keyboard", 1, "q", ["shoulderl"]),
    ],
)
def test_unsupported_binds(modes, bind):
    with pytest.raises(UnsupportedBind):
        build_plan(bind, modes)


def test_hmd_axis_is_not_ready():
    assert not Bind("keyboard", 1, "hmd_yaw").is_voice_usable
    assert Bind("keyboard", 1, "]").is_voice_usable


# -- player ------------------------------------------------------------------------------


def no_sleep(_s, abort=None):
    return not (abort and abort.is_set())


def test_player_sends_plan(modes):
    s = RecordingSender()
    r = play(build_plan(kb("lctrl+q", "press"), modes), s, sleep=no_sleep)
    assert r.status == OK
    assert s.sequence() == ["down lctrl", "down q", "up q", "up lctrl"]


def test_player_skips_keys_user_is_holding(modes):
    s = RecordingSender(held={"lshift"})
    r = play(build_plan(kb("lshift+u", "press"), modes), s, sleep=no_sleep)
    assert s.sequence() == ["down u", "up u"]
    assert r.skipped_held == ["lshift"]


def test_player_guard_stops_and_releases(modes):
    s = RecordingSender()
    calls = iter([None, None, "Star Citizen isn't the active window."])
    r = play(
        build_plan(kb("lalt+lshift+q", "press"), modes),
        s,
        guard=lambda: next(calls),
        sleep=no_sleep,
    )
    assert r.status == GUARD_FAILED
    assert s.sequence() == ["down lalt", "down lshift", "up lshift", "up lalt"]


def test_player_abort_releases_held_keys(modes):
    s = RecordingSender()
    abort = threading.Event()

    def sleep(sec, ab):
        if sec > 1:  # the long hold
            abort.set()
        return not abort.is_set()

    r = play(build_plan(kb("lctrl+backspace", "delayed_press_long"), modes), s,
             abort=abort, sleep=sleep)  # fmt: skip
    assert r.status == ABORTED
    assert s.sequence() == ["down lctrl", "down backspace", "up backspace", "up lctrl"]


def test_player_real_timing(modes):
    s = RecordingSender()
    play(build_plan(kb("q", "double_tap"), modes), s)
    t = [e[2] for e in s.events]
    gaps = [round((b - a) * 1000) for a, b in zip(t, t[1:], strict=False)]
    for got, want in zip(gaps, [40, 60, 40], strict=True):
        assert abs(got - want) <= 5, gaps


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_windows_struct_size():
    import ctypes

    from dudecmd.system.windows_input import INPUT

    assert ctypes.sizeof(INPUT) == (40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)


# -- holdTriggerDelay (inline onHold actions) ------------------------------------------


def _inline(**kw):
    from dudecmd.importer.model import ActivationMode

    return {"m": ActivationMode("m", **kw)}


def _bind(key):
    return Bind("keyboard", 1, key, activation_mode="m")


def test_hold_trigger_delay_is_a_real_hold():
    """ "Shields - Set to Max (Hold)": onHold, holdTriggerDelay 0.25 -> hold 250 + margin."""
    from dudecmd.input.activation import HOLD, build_plan

    modes = _inline(on_hold=True, hold_trigger_delay=0.25)
    plan = build_plan(_bind("f7"), modes)
    assert plan.family == HOLD and plan.game_hold_ms == 250 and plan.press_ms == 350
    assert "after 250 ms" in plan.press_text()
    # An override can lengthen a hold but never shorten it below the game's need.
    assert build_plan(_bind("f7"), modes, hold_ms=800).press_ms == 800
    assert build_plan(_bind("f7"), modes, hold_ms=100).press_ms == 350


def test_press_and_hold_on_one_key_sends_the_press():
    """Decoy: tap launches, hold past 0.25 s does something else -> a short tap."""
    from dudecmd.input.activation import TAP, build_plan

    modes = _inline(on_press=True, on_hold=True, on_release=True, hold_trigger_delay=0.25)
    plan = build_plan(_bind("h"), modes)
    assert plan.family == TAP and plan.press_ms < 250


def test_repeating_hold_is_continuous():
    from dudecmd.input.activation import CONTINUOUS, build_plan

    modes = _inline(on_hold=True, hold_trigger_delay=0.15, hold_repeat_delay=0.15)
    assert build_plan(_bind("up"), modes).family == CONTINUOUS


def test_profile_reads_hold_trigger_delay():
    root = ET.fromstring(
        b'<profile><actionmap name="p"><action name="a" onHold="1" holdTriggerDelay="0.25" '
        b'holdRepeatDelay="0.05" keyboard="f7"/></actionmap></profile>'
    )
    prof = parse_profile(root)
    mode = prof.activation_modes["inline:p/a"]
    assert mode.hold_trigger_delay == 0.25 and mode.hold_repeat_delay == 0.05
