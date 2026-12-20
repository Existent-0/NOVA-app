from __future__ import annotations

import json
import xml.etree.ElementTree as ET

import pytest
from p4kbuilder import write_p4k

from dudecmd.importer import cryxml
from dudecmd.importer.actionmaps import clean_product, parse_actionmaps
from dudecmd.importer.channel import (
    ERR_NOT_CHANNEL,
    WARN_NO_BINDS,
    ImportError_,
    import_channel,
    validate_channel,
)
from dudecmd.importer.cli import main as cli_main
from dudecmd.importer.display import badge
from dudecmd.importer.localization import Labels, parse_global_ini, read_language
from dudecmd.importer.merge import merge
from dudecmd.importer.model import split_input
from dudecmd.importer.p4k import EncryptedEntryError, P4kArchive
from dudecmd.importer.profile import parse_profile


def by_id(index_or_actions, action_id):
    actions = getattr(index_or_actions, "actions", index_or_actions)
    return next(a for a in actions if a.id == action_id)


# -- p4k -----------------------------------------------------------------------


def test_p4k_finds_and_reads_zstd_entries(tmp_path):
    p = tmp_path / "Data.p4k"
    write_p4k(p, {"Data/A/one.txt": b"hello", "Data/B/two.bin": b"x" * 5000})
    arc = P4kArchive(p)
    assert arc.entry_count == 2
    found = arc.find("data/a/ONE.txt", "Data\\B\\two.bin", "Data/missing.txt")
    assert set(found) == {"data/a/ONE.txt", "Data\\B\\two.bin"}
    assert arc.read(found["data/a/ONE.txt"]) == b"hello"
    assert arc.read_file("Data\\B\\two.bin") == b"x" * 5000
    assert [e.name for e in arc.iter_entries()] == ["Data\\A\\one.txt", "Data\\B\\two.bin"]


def test_p4k_name_must_match_whole_entry(tmp_path):
    p = tmp_path / "Data.p4k"
    write_p4k(p, {"Data/X/global.ini.bak": b"no", "Data/X/global.ini": b"yes"})
    assert P4kArchive(p).read_file("Data/X/global.ini") == b"yes"


def test_p4k_encrypted_entry_raises(tmp_path):
    p = tmp_path / "Data.p4k"
    write_p4k(p, {"secret.xml": b"<a/>"}, encrypt={"secret.xml"})
    with pytest.raises(EncryptedEntryError):
        P4kArchive(p).read_file("secret.xml")


# -- CryXmlB ---------------------------------------------------------------------


def test_cryxml_roundtrip(profile_xml):
    plain = ET.fromstring(profile_xml)
    binary = cryxml.build(plain)
    assert cryxml.is_cryxml(binary)
    back = cryxml.parse(binary)

    def shape(el):
        return (el.tag, dict(el.attrib), [shape(c) for c in el])

    assert shape(back) == shape(plain)
    assert len(list(back.iter("action"))) == 11


def test_cryxml_accepts_plain_xml():
    assert cryxml.parse(b"<a x='1'><b/></a>").find("b") is not None


def test_cryxml_rejects_garbage():
    with pytest.raises(cryxml.CryXmlError):
        cryxml.parse(b"not xml at all")


# -- parsing and merge -----------------------------------------------------------------


@pytest.fixture
def merged(profile_xml, actionmaps_xml, global_ini):
    profile = parse_profile(ET.fromstring(profile_xml))
    user = parse_actionmaps(ET.fromstring(actionmaps_xml))
    labels = Labels(parse_global_ini(global_ini))
    return profile, user, merge(profile, user, labels)


def test_split_input_puts_modifiers_first():
    assert split_input("u+lshift") == (["lshift"], "u")
    assert split_input("lalt+lshift+q") == (["lalt", "lshift"], "q")
    assert split_input("lalt") == ([], "lalt")
    assert split_input(" ") == ([], "")


def test_activation_mode_table(merged):
    profile, _, _ = merged
    m = profile.activation_modes["delayed_press_long"]
    assert m.press_trigger_threshold == 1.5 and m.on_press
    assert profile.activation_modes["double_tap"].multi_tap == 2
    inline = profile.activation_modes["inline:ship_general/v_cooler_up"]
    assert inline.on_press and inline.on_hold and not inline.on_release


def test_labels_and_categories(merged):
    _, _, actions = merged
    gear = by_id(actions, "ship_general/v_toggle_gear")
    assert gear.label == "Landing Gear (Toggle)"
    assert gear.description == "Raise or lower the gear"
    assert gear.category == "Ship - General" and gear.category_group == "SHIP"
    assert by_id(actions, "ship_general/v_fire").label == "Fire Weapons"  # ",P" key


def test_hidden_actions_left_out(merged, profile_xml):
    _, _, actions = merged
    ids = {a.id for a in actions}
    assert "ship_general/v_hidden_internal" not in ids
    assert not any(a.action_map == "debug" for a in actions)
    profile = parse_profile(ET.fromstring(profile_xml))
    everything = merge(profile, None, Labels(), include_hidden=True)
    assert by_id(everything, "debug/debug_thing").label == "Debug Thing"


def test_rebind_replaces_slot_and_adds_second_joystick(merged):
    _, user, actions = merged
    gear = by_id(actions, "ship_general/v_toggle_gear")
    badges = [badge(b, user.devices) for b in gear.binds]
    # Keyboard default "n" replaced; js default replaced by js2; gamepad default kept.
    assert badges == [
        "[PAD] Dpad Down",
        "[KB] Left Alt + G",
        "[JS2 Thrustmaster TWCS Throttle] Button 19",
    ]
    assert all(b.activation_mode == "tap" for b in gear.binds)
    assert gear.is_toggle and gear.status == "ready"


def test_cleared_keyboard_bind(merged):
    _, user, actions = merged
    eject = by_id(actions, "ship_general/v_eject")
    assert [badge(b, user.devices) for b in eject.binds] == [
        "[JS1 VKB-Sim Gladiator NXT R] Button 5"
    ]
    assert eject.status == "joystick_only"


def test_statuses(merged):
    _, _, actions = merged
    assert by_id(actions, "ship_general/v_self_destruct").status == "ready"
    assert by_id(actions, "ship_general/v_look_x").status == "joystick_only"  # axis only
    assert by_id(actions, "ship_general/v_cooler_up").status == "unbound"
    fire = by_id(actions, "ship_general/v_fire")
    assert [b.input for b in fire.binds] == ["button1", "mouse4"]
    assert fire.status == "ready"


def test_rebind_activation_mode_override(merged):
    _, _, actions = merged
    nothing = by_id(actions, "ship_general/v_nothing")
    (b,) = nothing.binds
    assert (b.modifiers, b.input, b.activation_mode, b.source) == (
        ["rctrl"],
        "np_add",
        "double_tap",
        "user",
    )
    assert badge(b) == "[KB] Right Ctrl + Num +"


def test_child_element_binds(merged):
    _, _, actions = merged
    roll = by_id(actions, "on_foot/prone_roll_left")
    kb = next(b for b in roll.binds if b.device == "keyboard")
    assert (kb.input, kb.activation_mode) == ("q", "double_tap")
    wave = by_id(actions, "on_foot/wave")
    assert [(b.modifiers, b.input, b.activation_mode) for b in wave.binds] == [
        (["lalt"], "w", "press")
    ]


def test_devices_and_product_names(merged):
    _, user, _ = merged
    js = [(d.instance, d.product) for d in user.devices if d.device == "joystick"]
    assert js == [(1, "VKB-Sim Gladiator NXT R"), (2, "Thrustmaster TWCS Throttle")]
    assert clean_product("Foo  {AB-12}") == "Foo"


# -- channel import ----------------------------------------------------------------


def test_validate_channel(tmp_path, make_channel):
    assert validate_channel(tmp_path).errors == [ERR_NOT_CHANNEL]
    ch = make_channel(with_actionmaps=False)
    v = validate_channel(ch)
    assert v.ok and v.warnings == [WARN_NO_BINDS]


@pytest.mark.parametrize("binary", [True, False])
def test_import_channel_end_to_end(tmp_path, make_channel, binary):
    ch = make_channel(binary=binary)
    index = import_channel(ch, cache_root=tmp_path / "cache")
    assert index.channel == "LIVE" and index.language == "english"
    assert index.used_custom_binds
    assert by_id(index, "ship_general/v_eject").status == "joystick_only"
    cache = tmp_path / "cache" / "LIVE"
    assert {p.name for p in cache.iterdir()} >= {
        "defaultProfile.xml",
        "global.ini",
        "fingerprint.json",
        "actions.json",
    }


def test_import_without_actionmaps_uses_defaults(tmp_path, make_channel):
    ch = make_channel(with_actionmaps=False)
    index = import_channel(ch, cache_root=tmp_path / "cache")
    assert WARN_NO_BINDS in index.warnings
    gear = by_id(index, "ship_general/v_toggle_gear")
    assert [b.input for b in gear.binds] == ["n", "button12", "dpad_down"]


def test_new_badge_on_second_import(tmp_path, make_channel):
    ch = make_channel()
    cache = tmp_path / "cache"
    first = import_channel(ch, cache_root=cache)
    assert not any(a.is_new for a in first.actions)
    idx = cache / "LIVE" / "actions.json"
    data = json.loads(idx.read_text())
    data["actions"] = [a for a in data["actions"] if a["name"] != "wave"]
    idx.write_text(json.dumps(data))
    second = import_channel(ch, cache_root=cache)
    assert [a.name for a in second.actions if a.is_new] == ["wave"]


def test_falls_back_to_last_good_cache(tmp_path, make_channel, profile_xml, global_ini):
    ch = make_channel()
    cache = tmp_path / "cache"
    import_channel(ch, cache_root=cache)
    # A "patch" that makes the profile unreadable.
    write_p4k(
        ch / "Data.p4k",
        {"Data/Libs/Config/defaultProfile.xml": b"garbage", "x": b"y"},
    )
    index = import_channel(ch, cache_root=cache)
    assert any("last good import" in w for w in index.warnings)
    assert by_id(index, "ship_general/v_toggle_gear")


def test_import_fails_cleanly_without_cache(tmp_path, make_channel):
    ch = make_channel(encrypt={"Data/Libs/Config/defaultProfile.xml"})
    with pytest.raises(ImportError_):
        import_channel(ch, cache_root=tmp_path / "cache")


def test_language_from_user_cfg(tmp_path, make_channel):
    ch = make_channel(language="french_(france)")
    assert read_language(ch) == "french_(france)"
    index = import_channel(ch, cache_root=tmp_path / "cache")
    assert any("using English" in w for w in index.warnings)
    assert by_id(index, "ship_general/v_eject").label == "Eject"


def test_cli_writes_json(tmp_path, make_channel, capsys):
    ch = make_channel()
    out = tmp_path / "actions.json"
    assert cli_main([str(ch), "--cache", str(tmp_path / "c"), "-o", str(out)]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["schema"] == 1
    assert any(a["id"] == "on_foot/wave" for a in data["actions"])
    assert cli_main([str(tmp_path / "nope")]) == 2
    assert ERR_NOT_CHANNEL in capsys.readouterr().err


def test_picking_the_parent_folder_finds_live(tmp_path, make_channel):
    from dudecmd.importer.channel import resolve_channel

    ch = make_channel(with_actionmaps=False)  # tmp_path / "LIVE"
    assert resolve_channel(tmp_path) == ch  # picked ...\StarCitizen
    assert resolve_channel(ch) == ch
    other = tmp_path / "elsewhere"
    other.mkdir()
    assert resolve_channel(other) == other  # nothing found: left as picked
