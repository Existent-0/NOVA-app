"""Joystick Gremlin starter profiles (B10): made-up devices, the profile shape."""

import xml.etree.ElementTree as ET

from test_builder import FakeHub
from test_ui import qapp  # noqa: F401

from dudecmd.binds import gremlin as G

LOG = """\
10:00:00 DEBUG Added: name= Made-up Stick  L   guid={11111111-0000-0000-0000-000000000001}
10:00:00 DEBUG Added: name= Made-up Stick  R   guid={11111111-0000-0000-0000-000000000002}
2026-12-09 10:00:00 DEBUG Added: name=vJoy Device guid={22222222-0000-0000-0000-000000000001}
2026-12-09 10:00:00 DEBUG Added: name= Made-up Pedals  guid={11111111-0000-0000-0000-000000000003}
2026-12-09 10:00:01 DEBUG Added: name=Old Stick guid={11111111-0000-0000-0000-000000000009}
2026-12-09 10:00:02 DEBUG Removed: name=Old Stick guid={11111111-0000-0000-0000-000000000009}
"""
L = "11111111-0000-0000-0000-000000000001"


def _maps(xml):
    root = ET.fromstring(xml)
    lib = {a.get("id"): a for a in root.find("library")}

    def prop(a, n):
        return next(p.findtext("value") for p in a.findall("property") if p.findtext("name") == n)

    out = {}
    for i in root.find("inputs"):
        key = (i.findtext("device-id")[-1], i.findtext("input-type"), i.findtext("mode"),
               int(i.findtext("input-id")))  # fmt: skip
        root_action = lib[i.find("action-configuration").findtext("root-action")]
        (aid,) = [x.text for x in root_action.find("actions")]
        a = lib[aid]
        if a.get("type") == "change-mode":
            out[key] = ("mode", a.find("target-mode").findtext("property/value"))
        else:
            out[key] = (int(prop(a, "vjoy-device-id")), prop(a, "vjoy-input-type"),
                        int(prop(a, "vjoy-input-id")))  # fmt: skip
    return root, out


def test_devices_from_the_log_leave_out_vjoy_and_removed():
    names = [d.name for d in G.devices_from_log(LOG)]
    assert names == ["Made-up Stick  L", "Made-up Stick  R", "Made-up Pedals"]
    assert G.same_name(" Made-up Stick  L  ", "Made-up Stick L")


def test_starter_profile_follows_the_r14_shape():
    d = G.devices_from_log(LOG)
    plans = [
        G.Plan(d[0], 1, 128, 6, 1),  # reports 128 buttons: only 1-30 go in
        G.Plan(d[1], 2, 20, 6, 1),
        G.Plan(d[2], 1, 0, 1, 0, axis_start=7),
    ]
    assert G.problems(plans, (L, 5)) == []
    root, m = _maps(G.starter_profile(plans, (L, 5)))
    assert root.tag == "profile" and root.get("version") == "14"
    assert [x.text for x in root.find("modes")] == ["Base", "Modifier"]
    assert root.find("modes")[1].get("parent") == "Base"
    assert m[("1", "button", "Base", 5)] == ("mode", "Modifier")
    assert ("1", "button", "Modifier", 5) not in m
    assert m[("1", "button", "Base", 11)] == (1, "button", 11)
    assert m[("1", "button", "Modifier", 11)] == (1, "button", 41)
    assert ("1", "button", "Base", 31) not in m
    assert m[("2", "button", "Modifier", 20)] == (2, "button", 50)
    assert m[("2", "axis", "Base", 3)] == (2, "axis", 3)
    assert m[("2", "hat", "Base", 1)] == (2, "hat", 1)
    assert m[("2", "hat", "Modifier", 1)] == (2, "hat", 2)
    assert m[("3", "axis", "Base", 1)] == (1, "axis", 7)
    assert len(root.find("devices")) == 3


def test_problems_are_said():
    d = G.devices_from_log(LOG)
    assert G.problems([G.Plan(d[2], 1, 0, 3, 0, axis_start=7)], None)  # past axis 8
    assert G.problems([G.Plan(d[0], 1, 20, 6, 1)], (L, 25))  # not a mapped button


def test_starter_step_by_pressing(qapp, tmp_path, monkeypatch):  # noqa: F811
    from dudecmd.ui.stick_guide import StarterStep, StickSetupGuide

    hub = FakeHub([("03000000aaaa00000100000000000000", "Made-up Stick L"),
                   ("03000000aaaa00000200000000000000", "Made-up Stick R"),
                   ("03000000aaaa00000300000000000000", "Made-up Pedals")])  # fmt: skip
    hub.table.axes = {0: 6, 1: 6, 2: 3}
    hub.table.sizes = {0: (128, 1), 1: (24, 1), 2: (0, 0)}
    monkeypatch.setattr(StickSetupGuide, "gremlin_log", lambda self: LOG)
    g = StickSetupGuide(2, hub=hub)
    g.go(3)
    page = g.page()
    assert isinstance(page, StarterStep) and hub.listeners
    hub.press(0)  # the left stick
    hub.press(0)  # the same stick again, when the right one is asked for
    qapp.processEvents()
    assert "same stick" in page.lines["right"].text()
    hub.press(1)
    hub.press(0, "hat1_up")  # a hat can't be the Modifier
    qapp.processEvents()
    assert "not a hat" in page.lines["modifier"].text()
    hub.press(0, "button5")
    qapp.processEvents()
    assert not page.save.isEnabled() and "Button 5" in page.lines["modifier"].text()
    hub.press(0, "button6")  # not the same: asked again
    qapp.processEvents()
    assert "different button" in page.lines["confirm"].text() and not page.save.isEnabled()
    hub.press(0, "button5")  # the second press confirms it
    qapp.processEvents()
    assert "Confirmed: Button 5" in page.lines["confirm"].text()
    assert page.save.isEnabled() and not hub.listeners
    plans, modifier = page.plans()
    assert [(p.device.name, p.vjoy, p.axes, p.axis_start, p.first_axis) for p in plans] == [
        ("Made-up Stick  L", 1, 6, 1, 1), ("Made-up Stick  R", 2, 6, 1, 1),
        ("Made-up Pedals", 1, 2, 7, 1), ("Made-up Pedals", 2, 1, 7, 3),
    ]  # three pedal axes: two fit on vJoy 1, the third goes on vJoy 2  # fmt: skip
    assert modifier == (L, 5)
    out = tmp_path / "starter.xml"
    from dudecmd.binds import gremlin as GR

    page.write(str(out), GR.starter_profile(plans, modifier))
    assert out.is_file() and "Saved starter.xml" in page.status.text()
    assert not page.status.isHidden()


def test_clear_stick_defaults_writes_a_layout(make_channel, tmp_path, monkeypatch):
    from dudecmd.binds import builder as B
    from dudecmd.binds.session import LAYOUT, BindSession
    from dudecmd.importer.model import Bind

    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    config = {"push_to_talk": {"triggers": ["capslock"]}, "behavior": {"abort_hotkeys": []}}
    s = BindSession.build(make_channel(), config, cache_root=tmp_path / "cache")
    aid, a = next(iter(s.defaults.items()))
    a.binds.append(Bind("joystick", 1, "button1"))
    a.binds.append(Bind("joystick", 1, "button2"))  # one change per action and stick
    mine = next(x for x in s.actions if x.id not in s.defaults or x.id != aid)
    mine.binds.append(Bind("joystick", 2, "button7"))  # the player's own: cleared too
    keys = [b for b in s.actions[0].binds if b.slot != "joystick"]
    changes = B.clear_stick_defaults(s)
    got = [(c.action, c.device, c.instance, c.combo) for c in changes]
    assert got.count((a.name, "joystick", 1, None)) == 1
    assert (mine.name, "joystick", 2, None) in got
    assert all(c.device == "joystick" and c.combo is None for c in changes)
    out = s.apply(changes, LAYOUT, "test", layout_name="no_sticks")
    assert out.layout.is_file() and "js1_ " in out.layout.read_text()
    assert [b for b in s.actions[0].binds if b.slot != "joystick"] == keys  # keys untouched


def test_every_stick_guide_picture_is_there_and_shows(qapp):  # noqa: F811
    from dudecmd.ui.stick_guide import Picture, StickSetupGuide, picture_path

    g = StickSetupGuide(2, hub=FakeHub([]))
    pics = [p for page in g.pages for p in page.findChildren(Picture)]
    assert len(pics) >= 8  # vJoy x2, HidHide x2, toolbar x2, Swap Devices x2
    for p in pics:
        assert p.pixmap() is not None or p.sizeHint().width() > 0
        assert p.accessibleName()  # said aloud by a screen reader
    for name in ("vjoy_device_1", "vjoy_device_2", "hidhide_applications",
                 "hidhide_devices", "gremlin_toolbar", "gremlin_tools_menu",
                 "gremlin_swap"):  # fmt: skip
        assert picture_path(name).is_file(), name
    one = StickSetupGuide(1, hub=FakeHub([]))  # one stick: no device 2 picture
    names = [p.accessibleName() for p in one.pages[1].findChildren(Picture)]
    assert len(names) == 1 and "128" in names[0]
    g.reject()
    one.reject()


def test_vjoy_devices_never_share_a_button_count():
    from dudecmd.ui.stick_guide import _button_counts

    assert _button_counts(1) == "128."
    assert _button_counts(2).startswith("128 on device 1, 127 on device 2.")
    assert "126 on device 3" in _button_counts(3)


def test_a_profile_from_elsewhere_names_its_swap():
    """Gremlin's Swap Devices, From and To: by name, left to left."""
    prof = (
        "<profile><devices>"
        "<device><device-id>{AAAAAAAA-0000-0000-0000-000000000001}</device-id>"
        "<device-name> VKB Gladiator  L </device-name></device>"
        "<device><device-id>aaaaaaaa-0000-0000-0000-000000000002</device-id>"
        "<device-name>VKB Gladiator R</device-name></device>"
        "<device><device-id>aaaaaaaa-0000-0000-0000-000000000003</device-id>"
        "<device-name>VKB T-Rudder</device-name></device>"
        "<device><device-id>aaaaaaaa-0000-0000-0000-000000000009</device-id>"
        "<device-name>vJoy Device</device-name></device>"
        "</devices></profile>"
    )
    devices = G.profile_devices(prof)
    assert [d.name for d in devices] == ["VKB Gladiator L", "VKB Gladiator R", "VKB T-Rudder"]
    assert devices[0].guid == "aaaaaaaa-0000-0000-0000-000000000001"
    here = [
        G.GremlinDevice("aaaaaaaa-0000-0000-0000-000000000002", "VKB Gladiator R"),
        G.GremlinDevice("bbbbbbbb-0000-0000-0000-000000000001", " VKB Gladiator L "),
        G.GremlinDevice("bbbbbbbb-0000-0000-0000-000000000005", "VKB Gladiator R"),
    ]
    out = [(d.name, to and to.guid) for d, to in G.unmatched(devices, here)]
    # R is already right; L goes to the plugged-in L; the pedals aren't plugged in.
    assert out == [
        ("VKB Gladiator L", "bbbbbbbb-0000-0000-0000-000000000001"),
        ("VKB T-Rudder", None),
    ]
    assert G.unmatched(devices[1:2], here) == []


def test_gremlins_last_profile_is_read_safely():
    good = '{"global": {"internal": {"last-profile": {"value": "C:/x/Mine.xml"}}}}'
    assert G.last_profile(good) == "C:/x/Mine.xml"
    for bad in ("", "not json", "{}", '{"global": {"internal": {"last-profile": {"value": 3}}}}'):
        assert G.last_profile(bad) == ""
