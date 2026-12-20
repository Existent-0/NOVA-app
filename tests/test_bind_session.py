"""Suggest a Keybind behind the dialog: layout files and the session. Everything works on
a fake channel in tmp_path; no real game folder is touched."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from dudecmd.binds.combo import Combo
from dudecmd.binds.layout import layout_text, safe_name
from dudecmd.binds.session import DIRECT, LAYOUT, BindSession, own_hotkeys
from dudecmd.binds.writer import Change, _parse, _rebinds, apply_text, save_layout
from dudecmd.importer.model import STATUS_READY

BEFORE = (Path(__file__).parent / "samples" / "writer" / "before.xml").read_text(encoding="utf-8")
ADD = [Change("spaceship_general", "v_flight_ready", Combo.parse("rctrl+ralt+np_7"))]


# -- layout files --
def test_a_layout_has_the_games_shape():
    root = ET.fromstring(layout_text(BEFORE, ADD, "My Layout!"))
    assert root.tag == "ActionMaps" and root.get("profileName") == "My_Layout"
    assert root.get("rebindVersion") == "2"
    header = root.find("CustomisationUIHeader")
    assert header.get("label") == "My_Layout"
    devices = [(d.tag, d.get("instance")) for d in header.find("devices")]
    assert devices == [("keyboard", "1"), ("mouse", "1"), ("joystick", "1")]
    assert len(header.find("categories")) == 14
    assert root.find("ActionProfiles") is None  # actionmaps sit at the top, like exports
    assert root.find("modifiers") is not None


def test_a_layout_holds_every_keybind_plus_the_new_ones():
    layout = layout_text(BEFORE, ADD, "x")
    after = apply_text(BEFORE, ADD[0])
    assert _rebinds(_parse(layout)) == _rebinds(_parse(after))
    assert "kb1_rctrl+ralt+np_7" in layout


def test_saving_a_layout_never_replaces_a_file_or_touches_actionmaps(tmp_path):
    am = tmp_path / "actionmaps.xml"
    am.write_text(BEFORE, encoding="utf-8", newline="")
    folder = tmp_path / "Mappings"
    first = save_layout(am, ADD, "NOVA", folder)
    second = save_layout(am, ADD, "NOVA", folder)
    assert first.name == "layout_NOVA.xml" and second.name == "layout_NOVA_2.xml"
    assert am.read_text(encoding="utf-8") == BEFORE


def test_layout_names_are_safe():
    assert safe_name("../../etc/passwd") == "etcpasswd"
    assert safe_name("   ") == "nova"
    assert safe_name("Hauling  Setup v2") == "Hauling_Setup_v2"


# -- the session --
@pytest.fixture
def session(make_channel, tmp_path, monkeypatch):
    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    config = {"push_to_talk": {"triggers": ["capslock"]}, "behavior": {"abort_hotkeys": ["lalt+v"]}}
    return BindSession.build(make_channel(), config, cache_root=tmp_path / "cache")


def _unbound(session):
    return next(
        a for a in session.actions
        if a.status != STATUS_READY and not any(Combo.from_bind(b) for b in a.binds)
    )  # fmt: skip


def test_own_hotkeys_come_from_the_settings():
    config = {
        "push_to_talk": {"triggers": ["capslock", "mouse4"]},
        "behavior": {"abort_hotkeys": ["lalt+v"], "mute_hotkeys": ["rctrl+m"]},
    }
    assert own_hotkeys(config) == ["capslock", "mouse4", "lalt+v", "rctrl+m"]


def test_suggestions_are_free_and_explained(session):
    action = _unbound(session)
    found = session.suggest(action)
    assert found
    for s in found:
        assert session.problem(s.combo, action) is None


def test_problems_say_why(session):
    action = _unbound(session)
    assert session.problem(Combo.parse("escape"), action)
    assert session.problem(Combo.parse("lalt+v"), action)  # NOVA's own Abort key
    taken = next(c for c, uses in session.occupancy.uses.items() if uses and c.modifiers)
    other = next(
        a
        for a in session.actions
        if a.action_map == session.occupancy.uses[taken][0].action_map
        and a.id != session.occupancy.uses[taken][0].action_id
    )  # noqa: E501
    assert session.problem(taken, other).startswith("Already used by")


def test_apply_directly_backs_up_and_writes(session):
    action = _unbound(session)
    combo = session.suggest(action)[0].combo
    before = session.actionmaps.read_bytes()
    out = session.apply([session.change(action, combo)], DIRECT, "Added 1 keybind",
                        game_running=False)  # fmt: skip
    assert out.how == DIRECT and out.result.changed == 1
    assert out.result.backup.read_bytes() == before
    assert f"kb1_{combo.game_text()}" in session.actionmaps.read_text(encoding="utf-8")
    assert session.problem(combo, action) is None  # its own key, not a clash
    other = next(
        a for a in session.actions
        if a.action_map == action.action_map and a.id != action.id
    )  # fmt: skip
    assert session.problem(combo, other).startswith("Already used by")  # taken for the rest


def test_the_first_change_keeps_the_old_keybinds_as_a_game_layout(session):
    """Going back never depends on NOVA: before it first changes a game folder's
    keybinds, they're saved as a layout the game lists ("Before NOVA")."""
    from dudecmd.binds.session import BEFORE_NAME

    action = _unbound(session)
    combo = session.suggest(action)[0].combo
    old = session.actionmaps.read_text(encoding="utf-8")
    out = session.apply([session.change(action, combo)], DIRECT, "Added 1 keybind",
                        game_running=False)  # fmt: skip
    assert out.before is not None and out.before.parent == session.mappings
    kept = out.before.read_text(encoding="utf-8")
    assert f'profileName="{BEFORE_NAME}"' in kept and f"kb1_{combo.game_text()}" not in kept
    assert f"kb1_{combo.game_text()}" not in old
    other = next(a for a in session.actions if a.id != action.id and not a.binds)
    again = session.apply([session.change(other, session.suggest(other)[0].combo)], DIRECT,
                          "Added 1 keybind", game_running=False)  # fmt: skip
    assert again.before is None  # once only: it never replaces the first one
    assert len(list(session.mappings.glob("layout_*.xml"))) == 1


def test_while_the_game_runs_changes_wait(session):
    action = _unbound(session)
    combo = session.suggest(action)[0].combo
    before = session.actionmaps.read_bytes()
    out = session.apply([session.change(action, combo)], DIRECT, "Added 1 keybind",
                        game_running=True)  # fmt: skip
    assert out.how == "queued" and session.actionmaps.read_bytes() == before
    assert session.config["pending_binds"]["changes"]
    assert session.apply_pending(game_running=True) is None  # still running
    result = session.apply_pending(game_running=False, now=10**10)
    assert result.changed == 1 and "pending_binds" not in session.config
    assert f"kb1_{combo.game_text()}" in session.actionmaps.read_text(encoding="utf-8")


def test_a_layout_file_leaves_actionmaps_alone(session):
    action = _unbound(session)
    combo = session.suggest(action)[0].combo
    before = session.actionmaps.read_bytes()
    out = session.apply([session.change(action, combo)], LAYOUT, "x", layout_name="Test",
                        game_running=True)  # fmt: skip
    assert out.how == LAYOUT and out.layout.parent == session.mappings
    assert session.actionmaps.read_bytes() == before
    assert f"kb1_{combo.game_text()}" in out.layout.read_text(encoding="utf-8")


def test_undo_puts_a_direct_change_back(session):
    from dudecmd.binds.writer import WriteError

    action = _unbound(session)
    combo = session.suggest(action)[0].combo
    before = session.actionmaps.read_bytes()
    changes = [session.change(action, combo)]
    out = session.apply(changes, DIRECT, "Added 1 keybind", game_running=False)
    with pytest.raises(WriteError):
        session.undo(out, changes, game_running=True)  # the game would write over it
    assert session.undo(out, changes, game_running=False)
    assert session.actionmaps.read_bytes() == before
    other = next(
        a for a in session.actions
        if a.action_map == action.action_map and a.id != action.id
    )  # fmt: skip
    assert session.problem(combo, other) is None  # free again


def test_undo_takes_a_waiting_change_off_the_list(session):
    action = _unbound(session)
    combo = session.suggest(action)[0].combo
    changes = [session.change(action, combo)]
    out = session.apply(changes, DIRECT, "Added 1 keybind", game_running=True)
    assert session.undo(out, changes, game_running=True)
    assert "pending_binds" not in session.config


def test_a_layout_file_has_nothing_to_undo(session):
    action = _unbound(session)
    changes = [session.change(action, session.suggest(action)[0].combo)]
    out = session.apply(changes, LAYOUT, "x", layout_name="Test", game_running=False)
    assert not session.undo(out, changes, game_running=False) and out.layout.exists()


def test_a_plan_gives_each_action_its_own_free_key(session):
    actions = [a for a in session.actions if not any(Combo.from_bind(b) for b in a.binds)][:12]
    before = {c: list(u) for c, u in session.occupancy.uses.items()}
    plan = session.plan(actions)
    combos = [s.combo for s in plan if s is not None]
    assert len(actions) >= 4 and len(combos) == len(actions)  # the sample has four
    assert len(set(combos)) == len(combos)
    same_map = {}
    for a, s in zip(actions, plan, strict=True):
        if s is not None:
            key = (a.action_map, s.combo)
            assert key not in same_map, (a.id, same_map.get(key))
            same_map[key] = a.id
            assert session.problem(s.combo, a) is None
    assert session.occupancy.uses == before  # planning leaves nothing taken


def test_a_plan_keeps_pairs_side_by_side(session):
    from dataclasses import replace

    from dudecmd.binds.suggest import neighbor

    up = session.action("ship_general/v_cooler_up")
    down = replace(up, id="ship_general/v_cooler_down", name="v_cooler_down", label="Cooler Down")
    paired = BindSession(session.channel, [*session.actions, down], session.actions, session.config)
    assert paired.unbound_partner(up).name == "v_cooler_down"
    plan = paired.plan([up, paired.action(down.id)])
    assert plan[0] and plan[1]
    assert plan[1].combo.key == neighbor(plan[0].combo.key)
    assert plan[1].combo.modifiers == plan[0].combo.modifiers
