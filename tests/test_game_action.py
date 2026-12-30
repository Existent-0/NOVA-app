"""Having the game do what the player asked for, and pressing the key when it can't."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
from test_voice import index  # noqa: F401

from dudecmd.input.activation import HOLD, TAP
from dudecmd.input.game_action import Call, GameActions
from dudecmd.telemetry import client
from dudecmd.telemetry.replay import FakeGame

KEY = SimpleNamespace(family=TAP)
HELD = SimpleNamespace(family=HOLD)
LIGHTS, DECOY = (
    "spaceship_general/v_lights",
    "spaceship_defensive/" + ("v_weapon_countermeasure_decoy_launch"),
)


def until(check, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def game():
    with FakeGame() as g:
        link = client.Link(lambda: [], port=g.port, secret=lambda: g.passphrase)
        link.start()
        assert until(lambda: link.actions)
        g.link = link
        yield g
        link.stop()


def test_which_way_a_command_goes(game):
    a = GameActions(lambda: game.link, lambda: True)
    assert a.call(LIGHTS, KEY) == Call("v_lights")
    assert a.call(LIGHTS, None) == Call("v_lights")  # nothing bound
    assert a.call("spaceship_general/v_eject", KEY) is None  # not on the game's list
    assert a.call(LIGHTS, KEY, kept=True) is None  # stays down until let go
    assert a.call(LIGHTS, KEY, hold_ms=900) is None  # your own hold time
    assert a.call(LIGHTS, HELD) == Call("v_lights")  # the game needs no hold for it
    assert a.call(DECOY, HELD) is None  # Abort can let a key go
    assert a.call(DECOY, None, hold_ms=300).hold_ms == 300
    assert GameActions(lambda: game.link, lambda: False).call(LIGHTS, KEY) is None
    assert GameActions(lambda: None, lambda: True).call(LIGHTS, None) is None


def test_a_refusal_counts_once_the_game_has_done_one(game):
    a = GameActions(lambda: game.link, lambda: True)
    game.filtered = True
    assert a.perform(Call("v_lights")) is None  # maybe its actions are off: press the key
    assert a.perform(Call("v_toggle_landing_system"), has_key=False).status == "refused"
    game.filtered = False
    time.sleep(0.21)
    assert a.status() == "Ready"
    assert a.perform(Call("v_lights")).ok and a.status() == "Working"
    assert a.perform(Call("v_lights")).ok  # straight after: waits, and asks again
    game.filtered = True
    r = a.perform(Call("v_ifcs_toggle_vector_decoupling"))
    assert r.status == "refused" and "blocking" in r.reason
    n = len(game.triggered)
    r = a.perform(Call("v_lights"), guard=lambda: "Star Citizen isn't in front")
    assert r.status == "guard_failed" and len(game.triggered) == n


def test_no_answer_never_presses_the_key_too():
    link = SimpleNamespace(
        connected_at=1.0,
        actions=[SimpleNamespace(action_name="v_lights", holdable=False)],
        can_trigger=lambda name: name == "v_lights",
        trigger=lambda *a, **k: client.Result("TIMEOUT"),
    )
    a = GameActions(lambda: link, lambda: True)
    for _ in range(2):
        assert a.call(LIGHTS, KEY)
        assert a.perform(Call("v_lights")).status == "no_answer"
    assert a.call(LIGHTS, KEY) is None  # keys from here
    link.connected_at = 2.0  # until the game connects again
    assert a.call(LIGHTS, KEY)
    link.trigger = lambda *a, **k: client.Result("ERROR")
    assert a.perform(Call("v_lights")) is None  # never got there: the key is safe


def _pipeline(index, tmp_path, game, cs):  # noqa: F811
    from test_voice import make_pipeline

    p, sender, _fb = make_pipeline(index, "Landing gear.", cs, tmp_path)
    p.game = GameActions(lambda: game.link, lambda: True)
    return p, sender


def test_a_command_goes_to_the_game_or_presses_its_key(index, tmp_path, game):  # noqa: F811
    from test_voice import run_once

    from dudecmd.store.commands import Command, CommandSet

    gear = "ship_general/v_toggle_gear"
    p, sender = _pipeline(index, tmp_path, game, CommandSet([Command("c", gear, ["landing gear"])]))
    run_once(p)
    assert sender.sequence() and not game.triggered  # not on the game's list
    sender.events.clear()
    game.actions["v_toggle_gear"] = False
    game.link.actions.append(SimpleNamespace(action_name="v_toggle_gear", holdable=False))
    run_once(p)
    e = p.activity.entries[-1]
    assert game.triggered == [("v_toggle_gear", None)] and not sender.sequence()
    assert e.ok and e.outcome == "sent game action v_toggle_gear" and e.latency_ms is not None
    # Nothing bound at all: it still works, and in test mode nothing is sent.
    p.actions[gear].binds.clear()
    p.dry_run = True
    run_once(p)
    assert p.activity.entries[-1].outcome.startswith("would have sent game action")
    assert len(game.triggered) == 1
    p.dry_run = False
    time.sleep(0.21)
    run_once(p)
    assert p.activity.entries[-1].ok and len(game.triggered) == 2
    game.link.actions.clear()
    assert run_once(p).kind == "unavailable"


def test_a_sequence_mixes_game_actions_and_keys(index, tmp_path, game):  # noqa: F811
    from dudecmd.sequences.runner import plan_sequence, run_sequence
    from dudecmd.store.commands import ACTION_STEP, GENERIC, CommandSet, Sequence, SequenceStep

    p, sender = _pipeline(index, tmp_path, game, CommandSet())
    game.actions["v_toggle_gear"] = False
    game.link.actions.append(SimpleNamespace(action_name="v_toggle_gear", holdable=False))
    gear = "ship_general/v_toggle_gear"
    p.actions[gear].binds.clear()
    seq = Sequence(
        "s",
        "Go",
        steps=[
            SequenceStep(ACTION_STEP, action_id=gear),
            SequenceStep(ACTION_STEP, action_id=GENERIC, bind_choice="keyboard:k"),
        ],
    )
    sp = plan_sequence(seq, p.actions, p.index.activation_modes, p.timing, p.game)
    assert sp.runnable_actions == 2 and not sp.skipped

    def ask(step, plan):
        return p._ask_game(step.action_id, plan, None, False, tail, None, None, False)

    tail = SimpleNamespace(inner=SimpleNamespace(note=lambda _w: None))
    r = run_sequence(sp, sender, game=ask)
    assert r.ok and len(r.pressed) == 2 and len(game.triggered) == 1
    assert sender.sequence() == ["down k", "up k"]
    game.filtered = True  # the game won't: the rest still runs
    time.sleep(0.21)
    r = run_sequence(sp, sender, game=ask)
    assert r.ok and len(r.pressed) == 1 and "blocking" in r.skipped[0]
