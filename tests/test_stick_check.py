"""The stick Setup Check (B11): plain findings from what the game and SDL see."""

from dudecmd.binds.devices import GameStick
from dudecmd.binds.stick_check import SeenStick, check

VJOY = (0x1234, 0xBEAD)
VJOY_GUID = "0300f80034120000adbe000000000000"


def _keys(found):
    return [f.key for f in found]


def test_a_clean_gremlin_setup_says_nothing():
    game = [GameStick(1, "vJoy Device", VJOY), GameStick(2, "vJoy Device", VJOY)]
    seen = [SeenStick(VJOY_GUID, "vJoy Device", 8), SeenStick(VJOY_GUID, "vJoy Device", 8)]
    assert check(game, seen, gremlin=True) == []


def test_real_sticks_and_vjoy_both_seen():
    game = [GameStick(1, "vJoy Device", VJOY), GameStick(2, "VKB Gladiator R", (0x231D, 0x0201))]
    found = check(game, [], gremlin=True)
    assert _keys(found) == ["sticks:twice"]
    assert "VKB Gladiator R" in found[0].text and "HidHide" in found[0].text


def test_vjoy_without_gremlin_running():
    seen = [SeenStick(VJOY_GUID, "vJoy Device", 8)]
    game = [GameStick(1, "vJoy Device", VJOY)]
    assert _keys(check(game, seen, gremlin=False)) == ["sticks:no_gremlin"]
    assert check(game, seen, gremlin=None) == []  # not Windows: can't tell, says nothing


def test_gremlin_running_but_the_game_never_saw_vjoy():
    seen = [SeenStick(VJOY_GUID, "vJoy Device", 8)]
    game = [GameStick(1, "VKB Gladiator R", (0x231D, 0x0201))]
    assert "sticks:not_seen" in _keys(check(game, seen, gremlin=True))


def test_vjoy_with_no_axes():
    seen = [SeenStick(VJOY_GUID, "vJoy Device", 0)]
    game = [GameStick(1, "vJoy Device", VJOY)]
    assert _keys(check(game, seen, gremlin=True)) == ["sticks:no_axes"]


def test_plain_sticks_without_gremlin_are_fine():
    game = [GameStick(1, "T16000M", (0x044F, 0xB10A))]
    seen = [SeenStick("030000004f0400000ab1000000000000", "T16000M", 4)]
    assert check(game, seen, gremlin=False) == []
