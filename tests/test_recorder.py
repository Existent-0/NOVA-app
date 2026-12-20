"""Recording sequence steps from real key presses."""

from __future__ import annotations

from dudecmd.importer.model import Action, Bind
from dudecmd.sequences import recorder
from dudecmd.store.commands import (
    ACTION_STEP,
    CLICK_STEP,
    HOLD_DOWN,
    LET_GO,
    MAX_HOLD_MS,
    MIN_MOUSE_GAP_MS,
    SLIDE_STEP,
)
from dudecmd.system.events import HookEvent

SCAN = {
    "w": 0x11, "q": 0x10, "lalt": 0x38, "lshift": 0x2A, "space": 0x39, "f": 0x21,
    "e": 0x12, "r": 0x13, "g": 0x22,
}  # fmt: skip


def key(name: str, down: bool, t: float) -> HookEvent:
    return HookEvent("key", down, t, scan=SCAN[name])


def action(aid: str, inp: str, mods=(), source="default") -> Action:
    return Action(
        aid, "map", aid, "Flight", "Spaceship", aid.title(), aid, "", None,
        [Bind("keyboard", 1, inp, list(mods), source=source)],
    )  # fmt: skip


def test_presses_keep_order_hold_times_and_modifiers():
    events = [
        key("w", True, 0.0),
        key("w", True, 0.5),  # auto-repeat while held
        key("w", False, 2.0),
        key("lalt", True, 2.5),
        key("q", True, 2.6),
        key("q", False, 2.7),
        key("lalt", False, 2.8),
        key("lshift", True, 3.0),  # a modifier on its own
        key("lshift", False, 3.1),
    ]
    found = recorder.presses(events)
    assert [(p.token, p.modifiers) for p in found] == [
        ("w", ()),
        ("q", ("lalt",)),
        ("lshift", ()),
    ]
    assert found[0].held_ms == 2000
    assert found[0].name == "W" and found[1].name == "Left Alt + Q"


def test_keys_still_down_end_when_recording_stops_and_our_presses_are_ignored():
    events = [
        key("w", True, 1.0),
        HookEvent("key", True, 1.1, scan=SCAN["space"], ours=True),
    ]
    (p,) = recorder.presses(events, end_t=4.0)
    assert (p.token, p.held_ms) == ("w", 3000)


def test_mouse_wheel_and_the_click_on_stop():
    events = [
        HookEvent("mouse", True, 0.0, button=4),
        HookEvent("mouse", False, 0.1, button=4),
        HookEvent("wheel", True, 0.5, wheel=-1),
        HookEvent("mouse", True, 1.0, button=1),  # clicking Stop
        HookEvent("mouse", False, 1.1, button=1),
    ]
    found = recorder.drop_stop_click(recorder.presses(events))
    assert [p.token for p in found] == ["mouse4", "mwheel_down"]


def test_presses_become_steps_with_recorded_timings():
    actions = [
        action("forward", "w"),
        action("walk", "w"),
        action("missiles", "q", ["lalt"], source="user"),
    ]
    found = recorder.presses(
        [
            key("w", True, 0.0),
            key("w", False, 45.0),  # longer than any step may hold
            key("space", True, 45.25),  # bound to nothing
            key("space", False, 45.3),
            key("lalt", True, 46.0),
            key("q", True, 46.05),
            key("q", False, 46.1),
            key("lalt", False, 46.2),
        ]
    )
    # Your own commands come first where one key does several things.
    rank = lambda a, b: (a.id != "walk",)  # noqa: E731
    rec = recorder.build(found, actions, rank)
    assert [a.id for a, _ in rec[0].choices] == ["walk", "forward"]
    assert rec[0].hold_ms == MAX_HOLD_MS
    assert not rec[1].usable
    assert rec[2].hold_ms is None  # a quick tap
    steps = recorder.to_steps(rec, picks={0: 1})
    assert [s.action_id for s in steps] == ["forward", "missiles"]
    assert all(s.type == ACTION_STEP for s in steps)
    assert steps[0].bind_choice and steps[1].bind_choice
    # The skipped Space press keeps its time: 250 ms gap + 50 ms held + 750 ms after.
    assert steps[0].delay_after_ms == 250 + 50 + 750


def test_a_key_held_through_others_becomes_hold_down_and_let_go():
    found = recorder.presses(
        [key("w", True, 0.0), key("q", True, 0.5), key("w", False, 1.0), key("q", False, 1.2)]
    )
    rec = recorder.build(found, [action("forward", "w"), action("q", "q")])
    assert [r.kind for r in rec] == [HOLD_DOWN, "press", LET_GO]
    assert rec[0].delay_after_ms == 500 and rec[2].partner is rec[0]
    steps = recorder.to_steps(rec)
    assert [(s.action_id, s.held) for s in steps] == [
        ("forward", HOLD_DOWN),
        ("q", ""),
        ("forward", LET_GO),
    ]
    # Taking out one half takes out the other.
    assert [r.kind for r in recorder.remove(rec, {2})] == ["press"]


def mouse(down: bool, t: float, x: int, y: int) -> HookEvent:
    return HookEvent("mouse", down, t, button=1, x=x, y=y)


def test_left_clicks_and_drags_record_their_spots_while_f_is_held():
    events = [
        key("f", True, 0.0),
        mouse(True, 0.2, 100, 200),
        mouse(False, 0.25, 101, 200),  # a click (moved 1 px)
        mouse(True, 0.6, 300, 400),
        mouse(False, 1.0, 500, 380),  # a drag
        key("f", False, 1.3),
    ]
    rec = recorder.build(recorder.presses(events), [action("interact", "f")])
    assert [r.kind for r in rec] == [HOLD_DOWN, CLICK_STEP, SLIDE_STEP, LET_GO]
    steps = recorder.to_steps(rec)
    assert (steps[1].x, steps[1].y) == (100, 200)
    assert (steps[2].x, steps[2].y, steps[2].x2, steps[2].y2) == (300, 400, 500, 380)
    assert steps[1].delay_after_ms >= MIN_MOUSE_GAP_MS and steps[0].held == HOLD_DOWN
    # Mouse spots off: the left button is the game action bound to it again.
    rec = recorder.build(
        recorder.presses(events[1:3]), [action("fire", "mouse1")], mouse_spots=False
    )
    assert rec[0].kind == "press" and rec[0].choices[0][0].id == "fire"


def test_combos_with_several_modifiers_and_sloppy_timing():
    SCAN.update({"lctrl": 0x1D, "rctrl": 0x1D, "ralt": 0x38, "rshift": 0x36, "g": 0x22})
    rctrl = HookEvent("key", True, 0, scan=0x1D, extended=True)
    events = [
        # Ctrl + Alt + Shift + G, all held first
        key("lctrl", True, 0.0),
        key("lalt", True, 0.02),
        key("lshift", True, 0.04),
        key("g", True, 0.10),
        key("g", False, 0.20),
        key("lshift", False, 0.21),
        key("lalt", False, 0.22),
        key("lctrl", False, 0.23),
        # Q pressed a hair before Right Ctrl: still Right Ctrl + Q
        key("q", True, 1.00),
        HookEvent("key", True, 1.05, scan=rctrl.scan, extended=True),
        key("q", False, 1.20),
        HookEvent("key", False, 1.25, scan=rctrl.scan, extended=True),
        # W, then Left Alt much later on its own: two separate presses
        key("w", True, 2.00),
        key("w", False, 2.10),
        key("lalt", True, 2.60),
        key("lalt", False, 2.70),
    ]
    found = recorder.presses(events)
    assert [(p.token, p.modifiers) for p in found] == [
        ("g", ("lalt", "lctrl", "lshift")),
        ("q", ("rctrl",)),
        ("w", ()),
        ("lalt", ()),
    ]
    assert found[0].name == "Left Ctrl + Left Alt + Left Shift + G"
    combo = action("combo", "g", ["lctrl", "lshift", "lalt"])  # order doesn't matter
    rec = recorder.build(found[:1], [combo, action("plain", "g")])
    assert [a.id for a, _ in rec[0].choices] == ["combo"]


def test_removing_a_press_keeps_the_timing_of_the_rest():
    found = recorder.presses(
        [
            key("w", True, 0.0),
            key("w", False, 1.0),
            key("q", True, 1.5),  # a stray key
            key("q", False, 1.6),
            key("w", True, 2.0),
            key("w", False, 2.1),
        ]
    )
    rec = recorder.build(found, [action("forward", "w"), action("q", "q")])
    # W was held a full second (a hold); the stray Q was a tap, so the wait after it
    # runs from when it went down.
    assert rec[0].hold_ms == 1000 and rec[1].hold_ms is None
    assert [r.delay_after_ms for r in rec] == [500, 500, 0]
    left = recorder.remove(rec, {1})
    assert [r.press.token for r in left] == ["w", "w"]
    assert left[0].delay_after_ms == 500 + 500  # the second W still comes at 2.0 s
    last = recorder.remove(left, {1})
    assert len(last) == 1 and last[0].delay_after_ms == 0  # nothing after it now
    assert recorder.remove(last, {0}) == []


def test_any_key_can_be_kept_as_a_generic_key():
    from dudecmd.input.base import RecordingSender
    from dudecmd.sequences.runner import plan_sequence, run_sequence
    from dudecmd.store.commands import GENERIC, Sequence, SequenceStep

    found = recorder.presses(
        [
            key("lalt", True, 0.0),
            key("q", True, 0.1),  # Left Alt + Q: no keybind
            key("q", False, 0.2),
            key("lalt", False, 0.3),
            key("w", True, 0.5),  # bound to an action, made generic anyway
            key("w", False, 0.6),
            key("space", True, 0.8),  # no keybind, left out
            key("space", False, 0.9),
        ]
    )
    rec = recorder.build(found, [action("forward", "w")])
    assert [r.usable for r in rec] == [False, True, False]  # unbound keys start left out
    rec[0].generic = rec[1].generic = True
    steps = recorder.to_steps(rec)
    assert [(s.action_id, s.bind_choice) for s in steps] == [
        (GENERIC, "keyboard:lalt+q"),
        (GENERIC, "keyboard:w"),
    ]
    # Saved and loaded like any step, and pressed as it is.
    steps = [SequenceStep.from_json(s.to_json()) for s in steps]
    sp = plan_sequence(Sequence("s_01", "Test", steps=steps), {}, {})
    assert [s.label for s in sp.steps] == ["Press Left Alt + Q", "Press W"]
    sender = RecordingSender()
    assert run_sequence(sp, sender, sleep=lambda s, a=None: True).ok
    assert sender.sequence() == ["down lalt", "down q", "up q", "up lalt", "down w", "up w"]


def test_generic_keys_held_down_let_go_of_their_own_key():
    from dudecmd.input.base import RecordingSender
    from dudecmd.sequences.runner import plan_sequence, run_sequence
    from dudecmd.store.commands import GENERIC, Sequence, SequenceStep

    def step(k, held):
        return SequenceStep(ACTION_STEP, GENERIC, f"keyboard:{k}", delay_after_ms=0, held=held)

    seq = Sequence(
        "s_01",
        "Test",
        steps=[step("w", HOLD_DOWN), step("q", HOLD_DOWN), step("w", LET_GO), step("f", "")],
    )
    sender = RecordingSender()
    sp = plan_sequence(seq, {}, {})
    assert run_sequence(sp, sender, sleep=lambda s, a=None: True).ok
    assert sender.sequence() == [
        "down w",
        "down q",
        "up w",  # W's let go doesn't touch Q
        "down f",
        "up f",
        "up q",  # still down at the end: let go then
    ]


def test_only_a_long_press_is_a_hold():
    """Under 350 ms is a tap, however slowly the key came up; a quick key pressed
    while another is still down doesn't turn it into Hold Down and Let Go."""
    found = recorder.presses(
        [
            key("g", True, 0.0),
            key("g", False, 0.3),  # a lazy tap
            key("f", True, 1.0),
            key("e", True, 1.1),  # pressed before F came up
            key("e", False, 1.2),
            key("f", False, 1.3),
            key("r", True, 2.0),
            key("r", False, 3.2),  # a real hold
        ]
    )
    rec = recorder.build(
        found, [action("g", "g"), action("f", "f"), action("e", "e"), action("r", "r")]
    )
    assert [r.kind for r in rec] == ["press"] * 4
    assert [r.hold_ms for r in rec] == [None, None, None, 1200]
    assert [r.delay_after_ms for r in rec] == [1000, 100, 900, 0]


def test_a_hold_down_can_become_a_tap():
    found = recorder.presses(
        [
            key("f", True, 0.0),
            key("e", True, 0.5),
            key("e", False, 0.6),
            key("f", False, 1.5),
            key("r", True, 2.0),
            key("r", False, 2.1),
        ]
    )
    rec = recorder.build(found, [action("f", "f"), action("e", "e"), action("r", "r")])
    assert [r.kind for r in rec] == ["down", "press", "up", "press"]
    out = recorder.as_tap(rec, 0)
    assert [(r.press.token, r.kind) for r in out] == [
        ("f", "press"),
        ("e", "press"),
        ("r", "press"),
    ]
    # R still comes 2.0 s after F went down.
    assert sum(r.delay_after_ms for r in out[:2]) == 2000


def test_switching_windows_is_left_out():
    """Alt+Tab, the taskbar click and the click on Stop aren't steps: once anything is
    pressed in the game, only what was pressed there is kept."""
    G, A, E = recorder.IN_GAME, recorder.IN_APP, recorder.ELSEWHERE
    SCAN["tab"] = 0x0F
    click = lambda down, t, x: HookEvent("mouse", down, t, button=1, x=x, y=5)  # noqa: E731
    events = [
        (click(True, 0.0, 900), A), (click(False, 0.05, 900), None),  # a click here
        (key("lalt", True, 0.2), A), (key("tab", True, 0.25), A),  # Alt+Tab to the game
        (key("tab", False, 0.3), None), (key("lalt", False, 0.35), None),
        (key("w", True, 1.0), G), (key("w", False, 1.1), None),
        (click(True, 1.5, 300), G), (click(False, 1.55, 300), None),  # a real click
        (click(True, 2.0, 40), E), (click(False, 2.05, 40), None),  # the taskbar
        (click(True, 3.0, 900), A), (click(False, 3.05, 900), None),  # Stop
    ]  # fmt: skip
    evs, where = [e for e, _w in events], [w for _e, w in events]
    kept, dropped = recorder.in_game_only(evs, where)
    found = recorder.drop_switching(recorder.presses(kept, 3.1))
    assert [(p.token, p.pos_down) for p in found] == [("w", None), ("mouse1", (300, 5))]
    assert dropped == 5
    # Never in the game (trying keys out right here): keys stay, our own clicks go.
    here = [A if w else None for w in where]
    kept, _ = recorder.in_game_only(evs, here)
    tokens = [p.token for p in recorder.drop_switching(recorder.presses(kept, 3.1))]
    assert tokens == ["w"]  # Alt+Tab gone too
