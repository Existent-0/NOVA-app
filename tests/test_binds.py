"""Suggest a Keybind (Epic A): combos, occupancy, reserved keys, contexts, suggestions."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from dudecmd.binds.combo import Combo, layer_label
from dudecmd.binds.contexts import Contexts, default_contexts
from dudecmd.binds.occupancy import Occupancy
from dudecmd.binds.reserved import WHY_ALTGR, WHY_OWN, Reserved, is_f_key
from dudecmd.binds.suggest import (
    HANDS,
    VOICE,
    Suggester,
    all_layers,
    explain_taken,
    find_partner,
    neighbor,
)
from dudecmd.importer.actionmaps import parse_actionmaps
from dudecmd.importer.localization import Labels, parse_global_ini
from dudecmd.importer.merge import merge
from dudecmd.importer.model import Action, Bind
from dudecmd.importer.profile import parse_profile

SAMPLES = Path(__file__).parent / "samples"
REAL = Path(__file__).parent.parent / "out"  # a real extracted profile, on a dev PC only


def _actions(profile: bytes, actionmaps: bytes | None, ini: bytes) -> list[Action]:
    user = parse_actionmaps(ET.fromstring(actionmaps)) if actionmaps else None
    labels = Labels(parse_global_ini(ini))
    return merge(parse_profile(ET.fromstring(profile)), user, labels, include_hidden=True)


@pytest.fixture
def sample_actions(profile_xml, actionmaps_xml, global_ini) -> list[Action]:
    return _actions(profile_xml, actionmaps_xml, global_ini)


def _act(name: str, amap: str = "spaceship_general", binds=(), category="Flight") -> Action:
    return Action(
        id=f"{amap}/{name}",
        action_map=amap,
        name=name,
        category=category,
        category_group="Spaceship",
        label=name.replace("_", " ").title(),
        label_key="",
        description="",
        activation_mode="press",
        binds=list(binds),
    )


def _kb(text: str) -> Bind:
    c = Combo.parse(text)
    return Bind("keyboard", 1, c.key, sorted(c.modifiers))


# -- combos --
def test_combo_parse_and_text():
    c = Combo.parse("np_8+rctrl")
    assert c == Combo.make("np_8", "rctrl")
    assert c.game_text() == "rctrl+np_8"
    assert c.label() == "Right Ctrl + Num 8"
    assert Combo.parse("lalt+lshift+q").game_text() == "lshift+lalt+q"
    assert Combo.parse("lshift").key == "lshift" and not Combo.parse("lshift").modifiers
    assert Combo.parse("esc").key == "escape"  # aliases match the key table


def test_layer_labels():
    assert layer_label(frozenset()) == "No modifier"
    assert layer_label(frozenset({"lalt", "rctrl"})) == "Right Ctrl + Left Alt"
    assert len(all_layers()) == 27


# -- occupancy --
def test_occupancy_counts_defaults_and_the_players_own(sample_actions):
    occ = Occupancy.build(sample_actions)
    gear = occ.users(Combo.parse("lalt+g"))  # the player moved Landing Gear here
    assert [(u.action_id, u.source) for u in gear] == [("ship_general/v_toggle_gear", "user")]
    assert not occ.users(Combo.make("n"))  # so its default is free again
    assert occ.users(Combo.make("backspace"))[0].source == "default"  # untouched default
    assert not occ.users(Combo.parse("lshift+u"))  # Eject's keyboard bind was cleared


def test_occupancy_finds_modifiers_bound_alone():
    acts = [_act("boost", binds=[_kb("lshift")]), _act("fire", binds=[_kb("lshift+f")])]
    occ = Occupancy.build(acts)
    assert set(occ.lone_modifiers()) == {"lshift"}
    assert occ.layers()[frozenset({"lshift"})] == 1


# -- contexts --
def test_strict_counts_a_combo_used_anywhere_as_taken():
    acts = [_act("wave", "player", [_kb("lalt+k")])]
    occ = Occupancy.build(acts)
    assert not occ.is_free(Combo.parse("lalt+k"), "spaceship_general")


def test_contexts_let_on_foot_and_cockpit_share_keys():
    ctx = default_contexts()
    assert not ctx.can_clash("player", "spaceship_weapons")
    assert ctx.can_clash("spaceship_weapons", "seat_general")
    assert ctx.can_clash("spaceship_power", "spaceship_shields_new_map_from_a_patch")
    assert ctx.can_clash("default", "player")  # always on
    assert ctx.can_clash("made_up_map", "player")  # unknown: assume the worst
    assert not ctx.can_clash("ui_textfield", "player")
    acts = [_act("wave", "player", [_kb("lalt+k")])]
    occ = Occupancy.build(acts)
    assert occ.is_free(Combo.parse("lalt+k"), "spaceship_general", ctx)


def test_contexts_file_covers_every_real_action_map():
    """Every map in the game is placed somewhere, so none is left to "assume the worst"
    by accident. Only runs where a real profile has been extracted."""
    real = REAL / "defaultProfile.xml"
    if not real.exists():
        pytest.skip("no extracted game profile on this PC")
    names = {m.get("name") for m in ET.fromstring(real.read_bytes()).iter("actionmap")}
    ctx = Contexts.load()
    assert sorted(n for n in names if not ctx.known(n)) == []


# -- reserved --
def test_reserved_keys_and_combos():
    r = Reserved.load(default_keys={"f1", "f4", "n"}, own_hotkeys=["capslock", "lalt+v"])
    assert r.why(Combo.make("escape"))
    assert r.why(Combo.make("grave", "lalt"))  # in any combo
    assert r.why(Combo.parse("lalt+tab"))
    assert r.why(Combo.parse("lalt+f4"))
    assert r.why(Combo.make("f2"))  # never a bare F key
    assert r.why(Combo.make("f4", "rctrl"))  # the game uses F4
    assert r.allows(Combo.make("f2", "rctrl"))  # the game never uses F2 here
    assert r.why(Combo.parse("lalt+v")) == WHY_OWN
    assert r.why(Combo.make("capslock")) is not None
    assert r.allows(Combo.make("k", "ralt"))


def test_f_keys_the_letter_f_and_the_interact_key_are_never_suggested():
    r = Reserved.load(interact_keys={"g"})
    for combo in ("lalt+f2", "rctrl+f13", "f24", "lctrl+f", "f", "g", "lalt+g"):
        assert not r.suggestable(Combo.parse(combo)), combo
    assert r.allows(Combo.parse("lctrl+f"))  # a player may still pick it themselves
    assert r.suggestable(Combo.parse("lalt+k"))


def test_the_interact_key_follows_the_players_binds():
    from types import SimpleNamespace

    from dudecmd.binds.session import interact_keys
    from dudecmd.importer.model import Bind

    def act(aid, *binds):
        return SimpleNamespace(id=aid, binds=list(binds))

    moved = act("player_choice/pc_interaction_mode", Bind("keyboard", 1, "g", source="user"))
    seat = act("spaceship_view/v_view_interact", Bind("keyboard", 1, "f"))
    other = act("spaceship_general/v_eject", Bind("keyboard", 1, "y", ["ralt"]))
    assert interact_keys([moved, seat, other]) == {"g", "f"}


def test_altgr_layouts_never_get_right_alt():
    r = Reserved.load(altgr=True)
    assert r.why(Combo.make("k", "ralt")) == WHY_ALTGR
    assert r.allows(Combo.make("k", "lalt"))


# -- pairs --
def test_pairs_are_found_by_name():
    up = _act("v_shield_raise_level_front")
    down = _act("v_shield_lower_level_front")
    nxt = _act("v_target_cycle_next")
    prv = _act("v_target_cycle_prev")
    other = _act("v_target_cycle_prev", amap="player")
    acts = [up, down, nxt, prv, other]
    assert find_partner(up, acts) is down
    assert find_partner(nxt, acts) is prv
    assert find_partner(_act("v_eject"), acts) is None


def test_neighbors():
    assert neighbor("np_8") == "np_2"
    assert neighbor("pgup") == "pgdn"
    assert neighbor("q") == "w"
    assert neighbor("backslash") is None or neighbor("backslash") != "backslash"


# -- suggestions --
def _suggester(acts, **kw):
    occ = Occupancy.build(acts)
    res = Reserved.load(default_keys=occ.keys_in_any_form(), **kw)
    return Suggester(acts, occ, res), occ, res


def test_hands_prefers_few_modifiers_and_voice_prefers_awkward(sample_actions):
    sg, _occ, _res = _suggester(sample_actions)
    target = next(a for a in sample_actions if a.status == "unbound")
    hands = sg.suggest(target, HANDS)
    voice = sg.suggest(target, VOICE)
    assert hands and voice and len(hands) <= 5
    assert len(hands[0].combo.modifiers) <= 1
    assert len(voice[0].combo.modifiers) >= 2
    assert all(s.reasons for s in voice)


def test_siblings_pull_toward_their_layer():
    sibs = [
        _act("v_shield_front", binds=[_kb("rctrl+np_8")], category="Shields"),
        _act("v_shield_back", binds=[_kb("rctrl+np_2")], category="Shields"),
        _act("v_shield_left", binds=[_kb("rctrl+np_4")], category="Shields"),
    ]
    new = _act("v_shield_right", category="Shields")
    sg, _o, _r = _suggester([*sibs, new])
    best = sg.suggest(new, VOICE)[0]
    assert best.combo.layer == frozenset({"rctrl"}) or "rctrl" in best.combo.modifiers
    assert best.combo.key.startswith("np_")


def test_a_pair_lands_next_to_its_other_half():
    up = _act("v_power_increase", binds=[_kb("rctrl+lalt+pgup")])
    down = _act("v_power_decrease")
    sg, _o, _r = _suggester([up, down])
    best = sg.suggest(down, VOICE)[0]
    assert best.combo == Combo.parse("rctrl+lalt+pgdn")
    assert "Next to" in best.reasons[0]


def test_two_unbound_halves_get_a_matched_pair():
    up, down = _act("v_power_increase"), _act("v_power_decrease")
    sg, _o, _r = _suggester([up, down])
    a, b = sg.suggest_pair(up, down, VOICE)[0]
    assert a.combo.layer == b.combo.layer
    assert neighbor(a.combo.key) == b.combo.key


def test_activation_mode_is_the_actions_own(sample_actions):
    sg, _o, _r = _suggester(sample_actions)
    for a in sample_actions:
        if a.status == "unbound":
            for s in sg.suggest(a, VOICE, 2):
                assert s.activation_mode == a.activation_mode


def test_explain_taken_names_the_action(sample_actions):
    occ = Occupancy.build(sample_actions)
    target = next(a for a in sample_actions if a.status == "unbound")
    why = explain_taken(occ, Combo.parse("lalt+g"), target)
    assert why and why.startswith("Already used by")
    assert explain_taken(occ, Combo.make("k", "rctrl", "ralt"), target) is None


# -- the promise: no suggestion ever collides (spec 5.3) --
def _check_never_collides(acts, altgr=False):
    own = ["capslock", "lalt+v", "rctrl+rshift+k"]
    sg, occ, res = _suggester(acts, own_hotkeys=own, altgr=altgr)
    fresh = Occupancy.build(acts)
    targets = [a for a in acts if a.status != "ready"][:80]
    for a in targets:
        for purpose in (HANDS, VOICE):
            for s in sg.suggest(a, purpose):
                assert fresh.is_free(s.combo, a.action_map, None, ignore=a.id), s
                assert res.allows(s.combo), s
                assert not is_f_key(s.combo.key) and s.combo.key != "f", s  # never F
                assert s.combo.game_text() not in own
                assert not (altgr and "ralt" in s.combo.modifiers)
    picks = Suggester(acts, Occupancy.build(acts), res).suggest_many(targets, VOICE)
    combos = [p.combo for p in picks.values()]
    assert len(combos) == len(set(combos))  # no two picks share a combo
    for c in combos:
        assert fresh.is_free(c, "", None)
        assert not is_f_key(c.key) and c.key != "f", c


@pytest.mark.parametrize("altgr", [False, True])
def test_suggestions_never_collide_on_the_sample_profile(sample_actions, altgr):
    _check_never_collides(sample_actions, altgr)


@pytest.mark.parametrize("altgr", [False, True])
def test_suggestions_never_collide_on_the_real_profile(altgr):
    real = REAL / "defaultProfile.xml"
    if not real.exists() or not (REAL / "global.ini").exists():
        pytest.skip("no extracted game profile on this PC")
    acts = _actions(real.read_bytes(), None, (REAL / "global.ini").read_bytes())
    _check_never_collides(acts, altgr)
