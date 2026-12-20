"""Keybind Builder data: situations and essentials (spec B0)."""

from __future__ import annotations

from dudecmd.binds.situations import Situations


def _known(s: Situations) -> dict[str, set[str]]:
    """The game as the data describes it, so tests don't need Data.p4k."""
    known: dict[str, set[str]] = {m: set() for sit in s.situations for m in sit.maps}
    known.update({m: set() for m in s.left_out})
    for sit in s.situations:
        for aid in list(sit.essentials) + [a for c in sit.choices for a in c.ids]:
            m, _, name = aid.partition("/")
            known[m].add(name)
    return known


def test_situations_load_and_have_no_problems():
    s = Situations.load()
    assert len(s.situations) == 10
    assert s.problems() == []
    assert s.problems(_known(s)) == []


def test_ship_flight_starts_with_movement():
    flight = Situations.load().get("ship_flight")
    assert flight.essentials[0] == "spaceship_movement/v_strafe_forward"
    assert "spaceship_movement/v_toggle_landing_system" in flight.essentials
    gear = next(c for c in flight.choices if c.name == "Landing gear")
    assert (gear.on_word, gear.off_word) == ("Deploy", "Retract")


def test_of_map():
    s = Situations.load()
    assert s.of_map("player").id == "on_foot"
    assert s.of_map("debug") is None


def test_problems_catch_a_new_map_and_a_renamed_action():
    s = Situations.load()
    known = _known(s)
    known["spaceship_new_thing"] = {"x"}
    known["spaceship_movement"].discard("v_space_brake")
    p = s.problems(known)
    assert "spaceship_new_thing: in the game, but in no situation and not left_out" in p
    assert "ship_flight: spaceship_movement/v_space_brake isn't in the game" in p


def test_problems_catch_a_map_in_two_situations():
    s = Situations.load()
    s.situations[1] = type(s.situations[1])(
        **{**s.situations[1].__dict__, "maps": s.situations[1].maps + ("player",)}
    )
    assert any("player: in both" in p for p in s.problems())
