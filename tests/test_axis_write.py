"""B4: axis binds, invert and curves in actionmaps.xml, in the shape the game writes
(learned from a real file, read locally; names and products made up here)."""

from dudecmd.binds.combo import Combo
from dudecmd.binds.writer import (
    Change,
    OptionChange,
    WriteError,
    apply_text,
    change_from_json,
    check,
    read_options,
)

BEFORE = """<ActionMaps>
 <ActionProfiles version="1" optionsVersion="2" rebindVersion="2" profileName="default">
  <deviceoptions name="Made-up Stick">
   <option input="x" deadzone="0.05"/>
  </deviceoptions>
  <options type="keyboard" instance="1" Product="Keyboard {0}">
   <mgv_view_pitch exponent="1.2"/>
  </options>
  <options type="joystick" instance="1" Product="Made-up Stick {1}">
   <flight_strafe_longitudinal invert="1"/>
  </options>
  <options type="joystick" instance="2" Product="Made-up Stick {2}"/>
  <modifiers />
  <actionmap name="spaceship_movement">
   <action name="v_pitch">
    <rebind input="js2_y"/>
   </action>
  </actionmap>
 </ActionProfiles>
</ActionMaps>
"""


def _write(changes, text=BEFORE):
    after = text
    for c in changes:
        after = apply_text(after, c)
    assert check(text, after, changes) == []
    return after


def test_invert_and_curve_on_an_existing_group():
    c = OptionChange("joystick", 1, "flight_strafe_longitudinal", invert=False, exponent=1.5)
    after = _write([c])
    assert read_options(after)[("joystick", "1", "flight_strafe_longitudinal")] == {
        "invert": "0", "exponent": "1.5"
    }  # fmt: skip
    assert after.count("<options") == BEFORE.count("<options")


def test_invert_on_a_self_closing_device_slot():
    c = OptionChange("joystick", 2, "flight_move_pitch", invert=True, action="v_pitch")
    after = _write([c])
    assert read_options(after)[("joystick", "2", "flight_move_pitch")] == {"invert": "1"}
    assert 'Product="Made-up Stick {2}"' in after  # the device slot keeps its product


def test_a_device_with_no_options_gets_some():
    c = OptionChange("joystick", 3, "flight_move_yaw", invert=True)
    after = _write([c])
    assert read_options(after)[("joystick", "3", "flight_move_yaw")] == {"invert": "1"}
    assert after.index('instance="3"') < after.index("<actionmap")


def test_axis_bind_and_its_invert_together_crlf():
    text = BEFORE.replace("\n", "\r\n")
    changes = [
        Change("spaceship_movement", "v_roll", Combo.parse("rotz"), "joystick", 2),
        OptionChange("joystick", 2, "flight_move_roll", invert=True),
    ]
    after = _write(changes, text)
    assert "\r\n" in after and "\n" not in after.replace("\r\n", "")
    assert '<rebind input="js2_rotz"/>' in after


def test_check_catches_a_lost_option():
    c = OptionChange("joystick", 2, "flight_move_pitch", invert=True)
    broken = BEFORE.replace('<mgv_view_pitch exponent="1.2"/>', "")
    problems = check(BEFORE, apply_text(broken, c), [c])
    assert any("mgv_view_pitch" in p for p in problems)


def test_option_changes_survive_the_queue():
    c = OptionChange("joystick", 2, "flight_move_pitch", invert=True, action="v_pitch")
    assert change_from_json(c.to_json()) == c
    k = Change("spaceship_movement", "v_pitch", None, "joystick", 2)
    assert change_from_json(k.to_json()) == k


def test_write_changes_with_options(tmp_path):
    from dudecmd.binds.backups import Backups
    from dudecmd.binds.writer import write_changes

    path = tmp_path / "actionmaps.xml"
    path.write_text(BEFORE, encoding="utf-8")
    c = OptionChange("joystick", 2, "flight_move_pitch", invert=True)
    r = write_changes(path, [c], Backups(tmp_path / "b"), "invert pitch")
    assert r.changed == 1 and r.backup is not None
    assert read_options(path.read_text())[("joystick", "2", "flight_move_pitch")]["invert"] == "1"
    assert WriteError  # imported for callers


def test_axis_watch_holds_until_settled():
    from dudecmd.binds.axes import AxisWatch

    w = AxisWatch()
    k = ("g", 1, "Stick", 6)  # slider1, resting at the back
    assert w.feed(k, -1.0) is None
    m = w.feed(k, -0.2)
    assert m.token == "slider1" and not m.invert
    assert w.feed(k, 0.9) is None  # held until it's back near rest
    assert w.feed(k, -0.95) is None
    assert w.feed(k, -0.3).sign == 1
    assert w.feed(("g", 1, "Stick", 9), 0.0) is None
    assert w.feed(("g", 1, "Stick", 9), 1.0) is None  # past the axes the game names


def test_a_layout_file_keeps_axis_settings(tmp_path):
    from dudecmd.binds.writer import save_layout

    path = tmp_path / "actionmaps.xml"
    path.write_text(BEFORE, encoding="utf-8")
    changes = [
        Change("spaceship_movement", "v_roll", Combo.parse("rotz"), "joystick", 2),
        OptionChange("joystick", 2, "flight_move_roll", invert=True),
    ]
    out = save_layout(path, changes, "axes", tmp_path / "Mappings")
    got = read_options(out.read_text(encoding="utf-8"))
    assert got[("joystick", "2", "flight_move_roll")] == {"invert": "1"}
    assert path.read_text(encoding="utf-8") == BEFORE  # the player's file stays as it was
