"""Keybinds a game update moved: found, put back in the game, and their commands moved.
Works on a fake game folder that gets "updated" between imports."""

from __future__ import annotations

import json

import pytest
from test_ui import index, qapp, service  # noqa: F401

from dudecmd.binds import moved
from dudecmd.binds.session import BindSession
from dudecmd.importer.channel import ACTIONMAPS_REL, BEFORE_FILE, import_channel
from dudecmd.store.commands import CommandSet, SequenceStep

DOORS = b"""<actionmap name="spaceship_general" UILabel="@ui_CGShipGeneral" UICategory="@ui_CCShip">
    <action name="v_lock_all_doors" activationMode="press" keyboard=" " UILabel="@ui_CIEject" />
    <action name="v_toggle_all_doors" activationMode="press" keyboard=" " UILabel="@ui_CIEject" />
    <action name="v_gone" activationMode="press" keyboard=" " UILabel="@ui_CIEject" />
  </actionmap>
  <actionmap name="vehicle_general" UILabel="@ui_CGShipGeneral" UICategory="@ui_CCShip">
    <action name="v_lock_all_doors" activationMode="press" keyboard=" " UILabel="@ui_CIEject" />
  </actionmap>
"""
SEAT = b"""<actionmap name="seat_general" UILabel="@ui_CGShipGeneral" UICategory="@ui_CCShip">
    <action name="v_lock_all_doors" activationMode="press" keyboard=" " UILabel="@ui_CIEject" />
    <action name="v_toggle_all_doors" activationMode="press" keyboard=" " UILabel="@ui_CIEject" />
  </actionmap>
"""
KEYS = b"""  <actionmap name="spaceship_general">
   <action name="v_lock_all_doors">
    <rebind input="kb1_lctrl+l" activationMode="double_tap"/>
    <rebind input="js2_button7"/>
   </action>
  </actionmap>
 </ActionProfiles>"""
OLD, NEW = "spaceship_general/v_lock_all_doors", "seat_general/v_lock_all_doors"
OTHER = "vehicle_general/v_lock_all_doors"


@pytest.fixture
def game(tmp_path, monkeypatch, profile_xml, actionmaps_xml, global_ini):
    """game.update(profile, actionmaps) writes the folder; game.load() imports it."""
    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    import xml.etree.ElementTree as ET

    from conftest import write_p4k

    from dudecmd.importer import cryxml
    from dudecmd.importer.channel import default_cache_root

    class Game:
        folder = tmp_path / "LIVE"
        maps = folder / ACTIONMAPS_REL
        before = default_cache_root() / "LIVE" / BEFORE_FILE
        plain = actionmaps_xml
        bound = actionmaps_xml.replace(b" </ActionProfiles>", KEYS, 1)

        def update(self, extra: bytes, maps: bytes | None = None) -> None:
            self.maps.parent.mkdir(parents=True, exist_ok=True)
            at = profile_xml.index(b"<actionmap ")
            prof = profile_xml[:at] + extra.strip() + b"\n" + profile_xml[at:]
            write_p4k(
                self.folder / "Data.p4k",
                {
                    "Data/Libs/Config/defaultProfile.xml": cryxml.build(ET.fromstring(prof)),
                    "Data/Localization/english/global.ini": global_ini,
                },
            )
            if maps is not None:
                self.maps.write_bytes(maps)

        def load(self):
            return import_channel(self.folder)

        def find(self, commands, config=None):
            index = self.load()  # noqa: F811
            session = BindSession.build(self.folder, config if config is not None else {})
            return session, moved.find(
                session, [a.id for a in index.actions], commands, self.before
            )

    return Game()


def _commands(*ids) -> CommandSet:
    cs = CommandSet()
    for n, i in enumerate(ids):
        cs.add(i, [f"phrase {n}"])
    return cs


def _inputs(fix):
    return sorted(
        (f"{c.action_map}/{c.action}", c.input_text, c.activation_mode) for c in fix.changes
    )


def test_the_finder_only_takes_a_sure_match():
    find = moved.Finder([NEW, "ship_a/x", "vehicle_a/x", "player/y", "seat_general/y"])
    assert find(OLD) == NEW and find(OTHER) == NEW
    assert find(NEW) is None  # still there
    assert find("ship_b/x") == "ship_a/x"  # two places: its own kind
    assert find("other/y") is None and find("other/z") is None


def test_an_update_that_moved_doors_gives_the_same_keys_back(game):
    game.update(DOORS, game.bound)
    game.load()
    game.update(SEAT, game.plain)  # the game dropped the old keys
    cs = _commands(OLD)
    session, fix = game.find(cs)
    assert game.before.is_file()
    assert fix.moves == {OLD: NEW} and fix.commands == 1
    assert _inputs(fix) == [
        (NEW, "js2_button7", None),
        (NEW, "kb1_lctrl+l", "double_tap"),
    ]
    session.apply(fix.changes, "direct", "x", game_running=False)
    text = game.maps.read_text(encoding="utf-8")
    assert '"seat_general"' in text and "kb1_lctrl+l" in text
    moved.apply_commands(cs, fix.moves)
    assert not game.find(cs)[1]  # nothing left to do


def test_keys_still_under_the_old_name_are_used_first(game):
    game.update(SEAT, game.bound)  # updated, but not started since; NOVA is new here
    _s, fix = game.find(CommandSet())
    assert [i for _a, i, _m in _inputs(fix)] == ["js2_button7", "kb1_lctrl+l"]


def test_a_key_set_since_is_never_replaced(game):
    game.update(DOORS, game.bound)
    game.load()
    now = game.plain.replace(
        b" </ActionProfiles>",
        b'<actionmap name="seat_general"><action name="v_lock_all_doors">'
        b'<rebind input="kb1_ralt+j"/></action></actionmap></ActionProfiles>',
    )
    game.update(SEAT, now)
    _s, fix = game.find(_commands(OLD))
    assert _inputs(fix) == [(NEW, "js2_button7", None)]


def test_a_key_something_else_uses_now_is_not_taken(game):
    game.update(DOORS, game.bound)
    game.load()
    now = game.plain.replace(
        b" </ActionProfiles>",
        b'<actionmap name="seat_general"><action name="v_toggle_all_doors">'
        b'<rebind input="kb1_lctrl+l"/></action></actionmap></ActionProfiles>',
    )
    game.update(SEAT, now)
    _s, fix = game.find(_commands(OLD))
    assert [k.keys for k in fix.taken] == ["Left Ctrl + L"]
    keyboard = [c for c in fix.changes if c.device == "keyboard"]
    assert len(keyboard) == 1 and keyboard[0].combo.game_text() != "lctrl+l"  # a free one
    assert len(fix.fresh) == 1


def test_clearing_a_key_yourself_is_not_an_update(game):
    game.update(DOORS, game.bound)
    game.load()
    game.update(DOORS, game.plain)
    assert not game.find(CommandSet())[1]


def test_an_action_with_nowhere_to_go_is_left_alone(game):
    game.update(SEAT, game.plain)
    cs = _commands("spaceship_general/v_gone")
    _s, fix = game.find(cs)
    assert fix.gone == ["spaceship_general/v_gone"] and not fix
    assert cs.commands[0].phrases == ["phrase 0"]


def test_two_commands_on_one_action_become_one():
    cs = _commands(OLD, OTHER)
    cs.commands[1].phrases.append("Phrase 0")
    seq = cs.add_sequence("Doors")
    seq.steps = [SequenceStep(action_id=OTHER), SequenceStep(type="wait")]
    moved.apply_commands(cs, {OLD: NEW, OTHER: NEW})
    assert [(c.action_id, c.phrases) for c in cs.commands] == [(NEW, ["phrase 0", "phrase 1"])]
    assert [s.action_id for s in seq.steps] == [NEW, None]


def test_someone_elses_layout_is_not_the_players():
    from dudecmd.importer.actionmaps import Rebind
    from dudecmd.importer.model import Bind

    def source(keys):
        return moved.Source(
            {f"a/{i}": [Rebind("keyboard", 1, Bind("keyboard", 1, k))] for i, k in enumerate(keys)}
        )

    assert moved.same_player(source("abcde"), source("abcdx"))
    assert not moved.same_player(source("abcde"), source("vwxyz"))
    assert not moved.same_player(source("ab"), source("ab"))  # too few to tell


def test_buttons_and_risky_commands_follow(tmp_path):
    config = {"access": {"confirm_actions": [OLD, "x/y"]}}
    assert moved.remember(config, [NEW, "x/y"], tmp_path / "none.json")
    assert config["access"]["confirm_actions"] == [NEW, "x/y"]
    assert moved.current(config, OLD) == NEW and moved.current(config, "x/y") == "x/y"
    assert not moved.remember(config, [NEW, "x/y"], tmp_path / "none.json")  # settled


@pytest.mark.parametrize("running", [False, True])
def test_one_click_fixes_it_and_undo_puts_it_back(game, service, qapp, monkeypatch, running):  # noqa: F811
    import dudecmd.ui.moved_banner as mb
    from dudecmd import system
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow
    from dudecmd.ui.theme import load_theme

    def now(fn, done):
        done(fn(), None)

    monkeypatch.setattr(mb, "run_in_thread", now)
    monkeypatch.setattr(system, "game_running", lambda: running)
    monkeypatch.setattr(service, "reload_binds", lambda: None)
    service.config["active_channel"] = str(game.folder)
    game.update(DOORS, game.bound)
    service.import_index()
    service.commands.add(OLD, ["lock up"])
    service.commands_changed()
    w = MainWindow(service, Bridge(service), load_theme("nova"))
    w.moved_banner.look()
    assert w.moved_banner.isHidden()

    game.update(SEAT, game.plain)
    service.import_index()
    w.moved_banner.look()
    assert not w.moved_banner.isHidden()
    assert w.moved_banner.text.text() == "A game update moved 1 keybind you use."
    assert "Left Ctrl + L" in mb.details_html(w.moved_banner.fix)

    w.moved_banner.fix_btn.click()
    assert w.moved_banner.isHidden() and not game.before.exists()
    assert [(c.action_id, c.phrases) for c in service.commands.commands] == [(NEW, ["lock up"])]
    saved = json.loads(service.commands_path.read_text(encoding="utf-8"))
    assert saved["commands"][0]["action_id"] == NEW
    written = "seat_general" in game.maps.read_text(encoding="utf-8")
    assert written is not running
    assert bool(service.config.get("pending_binds")) is running
    end = "2 keys added when Star Citizen closes." if running else "2 keys added."
    assert w.message_label.text() == f"1 command moved. {end}"

    w.message_undo.click()
    assert service.commands.commands[0].action_id == OLD
    assert "seat_general" not in game.maps.read_text(encoding="utf-8")
    assert not service.config.get("pending_binds") and game.before.exists()
    w.moved_banner.later_btn.click()
    w.moved_banner.look()
    assert w.moved_banner.isHidden()


def test_undo_outlives_the_reload(service, qapp):  # noqa: F811
    from dudecmd.service import RELOADED
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow
    from dudecmd.ui.theme import load_theme

    w = MainWindow(service, Bridge(service), load_theme("nova"))
    w.show_undoable("Keybind added.", lambda: "Taken back.")
    w._message(f"{RELOADED} 745 actions.")
    assert w.message_label.text() == "Keybind added."
    w._message("Something else")
    assert w.message_label.text() == "Something else"


def test_the_shipped_lists_know_where_doors_are():
    from pathlib import Path

    from dudecmd.streamdeck import keyart

    lists = Path(moved.__file__).with_name("essentials.json").read_text(encoding="utf-8")
    for old in moved.KNOWN:
        assert old not in lists and not keyart.has_key(old)
        assert keyart.has_key("seat_general/" + old.split("/")[1])


def test_an_old_macro_pad_button_shows_and_presses_the_new_action(service):  # noqa: F811
    from dudecmd.streamdeck import link

    service.config.setdefault("binds", {})["moved"] = {"old/gear": "ship_general/v_toggle_gear"}
    keys = link.catalog(service)["keybinds"]
    assert keys["items"]["old/gear"] == keys["items"]["ship_general/v_toggle_gear"]
    assert not any("old/gear" in g["ids"] for v in keys["views"].values() for g in v)
    pressed = []
    service.pipeline.queue_action = lambda i, *a, **k: pressed.append(i)
    link.run(service, "keybind", "old/gear")
    assert pressed == ["ship_general/v_toggle_gear"]
