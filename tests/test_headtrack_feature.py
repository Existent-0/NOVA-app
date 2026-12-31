"""Head tracking inside NOVA: the settings, the recenter watch, and the controller the
service and the page talk to."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from dudecmd import system
from dudecmd.headtrack import feature, install, models, recenter, worker
from dudecmd.importer.model import Action, Bind
from dudecmd.input.keymap import lookup
from dudecmd.store.config import DEFAULTS
from dudecmd.system.events import HookEvent


def _action(*binds, name=recenter.ACTION):
    a = Action.__new__(Action)
    a.name, a.binds = name, list(binds)
    return a


def _key(token, down=True, ours=False):
    info = lookup(token)
    return HookEvent("key", down, 0.0, scan=info.scan, extended=info.extended, ours=ours)


# -- the recenter watch --


def test_the_recenter_binds_come_from_the_games_binds():
    index = SimpleNamespace(
        actions=[
            _action(Bind("keyboard", 1, "f5", ["lalt"]), Bind("joystick", 1, "button14")),
            _action(Bind("joystick", 2, "hat1_up"), Bind("joystick", 1, "x")),  # an axis: no
            _action(Bind("keyboard", 1, "k"), name="something_else"),
        ]
    )
    keys, sticks = recenter.binds_for(index)
    assert len(keys) == 1 and len(keys[0].modifiers) == 1
    assert sticks == [recenter.StickBind(1, "button14"), recenter.StickBind(2, "hat1_up")]
    assert recenter.binds_for(None) == ([], [])


def test_the_recenter_key_fires_once_per_press_and_needs_its_modifier():
    fired = []
    w = recenter.RecenterWatch(lambda: fired.append(1))
    w.set_binds(
        *recenter.binds_for(SimpleNamespace(actions=[_action(Bind("keyboard", 1, "f5", ["lalt"]))]))
    )
    w.key_event(_key("f5"))
    assert not fired  # no Alt
    w.key_event(_key("f5", down=False))
    w.key_event(_key("lalt"))
    w.key_event(_key("f5"))
    w.key_event(_key("f5"))  # the key repeating while held
    assert len(fired) == 1
    w.key_event(_key("f5", down=False))
    w.key_event(_key("f5", ours=True))  # NOVA pressing it for a voice command counts too
    assert len(fired) == 2


def test_the_recenter_stick_button_is_matched_to_the_games_stick_number():
    fired = []
    w = recenter.RecenterWatch(lambda: fired.append(1))
    w.set_binds([], [recenter.StickBind(1, "button14")])
    numbers = {("guid-a", 1, "Stick A"): 1, ("guid-b", 1, "Stick B"): 2}
    w.stick_number = numbers.get
    w.stick_event(("guid-b", 1, "Stick B"), "button14", True)  # the other stick's button 14
    w.stick_event(("guid-a", 1, "Stick A"), "button13", True)
    w.stick_event(("guid-a", 1, "Stick A"), "button14", False)  # a release
    assert not fired
    w.stick_event(("guid-a", 1, "Stick A"), "button14", True)
    assert len(fired) == 1
    w.stick_event(("guid-c", 1, "Unlisted"), "button14", True)  # the game doesn't list it
    assert len(fired) == 2


# -- the controller --


class FakeProcess:
    made: list = []

    def __init__(self, settings):
        self.settings, self.sent, self.queue, self.is_alive, self.stopped = (
            settings,
            [],
            [],
            True,
            False,
        )
        FakeProcess.made.append(self)

    def send(self, command):
        self.sent.append(command)

    def statuses(self):
        out, self.queue = self.queue, []
        return out

    def alive(self):
        return self.is_alive

    def stop(self, wait=3.0):
        self.stopped = True


@pytest.fixture
def nova(monkeypatch, tmp_path):
    """A service stand-in with head tracking on, everything it needs in place, and the
    registry as a dict."""
    FakeProcess.made = []
    registry = {"path": None}
    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(system, "trackir_library_folder", lambda: registry["path"])
    monkeypatch.setattr(
        system, "set_trackir_library_folder", lambda v: registry.__setitem__("path", v)
    )
    monkeypatch.setattr(system, "opentrack_running", lambda: False)
    monkeypatch.setattr(feature, "library_installed", lambda: True)
    monkeypatch.setattr(models, "installed", lambda folder=None, far_turns=True: True)
    seen = []
    service = SimpleNamespace(
        config={"head_tracking": {**DEFAULTS["head_tracking"], "enabled": True}},
        index=SimpleNamespace(actions=[], devices=[]),
        source=SimpleNamespace(observer=None),
        on_headtrack=[seen.append],
        _emit=lambda listeners, value: [fn(value) for fn in listeners],
    )
    game = {"running": False}
    f = feature.Feature(service, spawn=FakeProcess, game_running=lambda: game["running"])
    f._start_thread = lambda: None  # tests call tick() themselves
    return SimpleNamespace(feature=f, service=service, game=game, registry=registry, seen=seen)


def test_head_tracking_is_off_by_default_and_loads_nothing():
    assert DEFAULTS["head_tracking"]["enabled"] is False
    assert DEFAULTS["head_tracking"]["profile"] == {}
    from dudecmd.service import VoiceService

    assert VoiceService.apply_head_tracking  # there, and makes no Feature while off
    assert feature.DEFAULTS.keys() == DEFAULTS["head_tracking"].keys()


def test_turning_it_on_points_the_game_at_the_dll_and_waits_for_the_game(nova):
    f = nova.feature
    f.apply()
    status = f.tick(now=0.0)
    assert install.installed() and status["installed"]
    assert status["state"] == worker.STOPPED and not FakeProcess.made  # no game, no camera
    assert nova.seen[-1] is status and status["note"] == ""
    nova.game["running"] = True
    assert f.tick(now=3.0)["state"] == worker.STARTING_CAMERA
    assert len(FakeProcess.made) == 1 and not FakeProcess.made[0].settings.preview
    nova.game["running"] = False
    assert f.tick(now=6.0)["state"] == worker.STOPPED and FakeProcess.made[0].stopped


def test_the_page_can_show_the_camera_with_the_game_closed(nova):
    f = nova.feature
    f.apply()
    f.set_preview(True)
    f.tick(now=0.0)
    assert len(FakeProcess.made) == 1 and FakeProcess.made[0].settings.preview
    f.set_preview(False)
    f.tick(now=1.0)
    assert FakeProcess.made[0].stopped


def test_it_says_when_the_game_isnt_reading(nova):
    f = nova.feature
    f.apply()
    nova.game["running"] = True
    f.tick(now=0.0)
    process = FakeProcess.made[0]
    process.queue = [{"state": worker.TRACKING, "game_reading": False}]
    assert f.tick(now=3.0)["note"] == ""  # give the game a moment
    assert f.tick(now=20.0)["note"] == feature.NOT_READING
    process.queue = [{"state": worker.TRACKING, "game_reading": True}]
    assert f.tick(now=21.0)["note"] == ""


def test_the_overlay_hears_about_a_lost_face_once_and_about_its_return(nova):
    f = nova.feature
    f.apply()
    nova.game["running"] = True
    f.tick(now=0.0)
    process = FakeProcess.made[0]

    def tick(now, state, **more):
        process.queue = [{"state": state, "game_reading": True, **more}]
        return f.tick(now=now)["marker"]

    assert tick(1.0, worker.TRACKING) == ""
    assert tick(2.0, worker.HOLDING) == ""  # a sip says nothing, however long
    assert tick(9.0, worker.HOLDING) == ""
    assert tick(10.0, worker.FACE_LOST) == ""  # a glance away
    assert tick(11.0, worker.TRACKING) == ""
    assert tick(12.0, worker.FACE_LOST) == ""
    assert tick(15.5, worker.FACE_LOST) == feature.LOST
    assert tick(16.0, worker.FACE_LOST) == ""  # once
    assert tick(20.0, worker.TRACKING) == feature.BACK
    assert tick(21.0, worker.TRACKING) == ""
    said = tick(22.0, worker.CAMERA_PROBLEM, problem="The camera stopped sending pictures.")
    assert said == "The camera stopped sending pictures."
    # Switched off on the page: nothing.
    nova.service.config["head_tracking"]["overlay_notes"] = False
    assert tick(30.0, worker.FACE_LOST) == "" and tick(40.0, worker.FACE_LOST) == ""


def test_what_the_tracker_learned_is_saved_unless_settings_are_kept(nova, monkeypatch):
    from dudecmd.store import config as store

    saved = []
    monkeypatch.setattr(store, "save_config", lambda c: saved.append(dict(c["head_tracking"])))
    f = nova.feature
    f.apply()
    nova.game["running"] = True
    f.tick(now=0.0)
    FakeProcess.made[0].queue = [{"state": worker.TRACKING, "learned": {"noise": 0.52}}]
    f.tick(now=100.0)
    assert saved[-1]["profile"] == {"noise": 0.52}
    assert FakeProcess.made[0].sent == []  # the tracker already has it
    nova.game["running"] = False
    FakeProcess.made[0].last = [{"state": worker.STOPPED, "learned": {"range_left": 46.0}}]
    f.tick(now=103.0)  # the game closed: its parting words are kept too
    assert saved[-1]["profile"] == {"noise": 0.52, "range_left": 46.0}
    # Keep My Settings: the tracker is told not to learn, and nothing is written.
    nova.service.config["head_tracking"]["keep_settings"] = True
    f.apply()
    nova.game["running"] = True
    f.tick(now=106.0)
    assert FakeProcess.made[-1].settings.learn is False
    count = len(saved)
    f.tracker.learned["noise"] = 0.7
    f.tick(now=300.0)
    assert len(saved) == count


def test_it_says_what_is_missing_before_it_opens_a_camera(nova, monkeypatch):
    f = nova.feature
    f.apply()
    f.set_preview(True)
    monkeypatch.setattr(models, "installed", lambda folder=None, far_turns=True: False)
    status = f.tick(now=0.0)
    assert status["missing"] == "models" and status["note"] == feature.NO_MODELS
    assert not FakeProcess.made
    monkeypatch.setattr(feature, "library_installed", lambda: False)
    assert f.tick(now=1.0)["note"] == feature.NO_LIBRARY


def test_it_warns_about_a_running_opentrack(nova, monkeypatch):
    monkeypatch.setattr(system, "opentrack_running", lambda: True)
    nova.feature.apply()
    assert nova.feature.tick(now=0.0)["note"] == feature.OPENTRACK


def test_a_profile_change_goes_to_the_running_tracker_and_a_camera_change_restarts_it(nova):
    f, cfg = nova.feature, nova.service.config["head_tracking"]
    f.apply()
    nova.game["running"] = True
    f.tick(now=0.0)
    process = FakeProcess.made[0]
    cfg["profile"] = {"roll": 1.0, "left_right": 0.6}
    f.apply()
    assert process.sent == [("profile", {"roll": 1.0, "left_right": 0.6})]
    cfg["profile"] = {"left_right": 0.6}
    f.apply()
    assert process.sent[-1] == ("profile", {"roll": 0.0})  # taken out: back to the default
    cfg["camera"] = 1
    f.apply()
    assert process.stopped
    f.tick(now=3.0)
    assert len(FakeProcess.made) == 2 and FakeProcess.made[1].settings.camera == 1


def test_the_recenter_key_reaches_the_tracker(nova):
    f = nova.feature
    nova.service.index = SimpleNamespace(actions=[_action(Bind("keyboard", 1, "f5"))], devices=[])
    f.apply()
    assert nova.service.source.observer is not None
    nova.game["running"] = True
    f.tick(now=0.0)
    nova.service.source.observer(_key("f5"))
    assert FakeProcess.made[0].sent == ["recenter"]
    nova.service.config["head_tracking"]["enabled"] = False
    f.apply()
    assert nova.service.source.observer is None  # off: nothing watches the keyboard for it
    f.tick(now=3.0)
    assert FakeProcess.made[0].stopped


def test_the_key_observer_sees_novas_own_presses_and_holds_nothing_back():
    from dudecmd.triggers.base import HookTriggerSource

    source = HookTriggerSource.__new__(HookTriggerSource)
    source.state = SimpleNamespace(event=lambda key, down: None)
    source.hold_back = lambda: False
    seen = []
    source.observer = seen.append
    assert source._on_event(_key("f5", ours=True)) is False
    assert source._on_event(_key("f5")) is False
    assert len(seen) == 2


# -- the game's own options --

ATTRIBUTES = (
    '<Attributes Version="5">\r\n'
    ' <Attr name="AudioMasterVolume" value="0.8"/>\r\n'
    ' <Attr name="HeadtrackingSource" value="3"/>\r\n'
    ' <Attr name="SomethingPrivate" value="do not touch &amp; keep"/>\r\n'
    ' <Attr name="GForceHeadBobScale" value="0"/>\r\n'
    "</Attributes>\r\n"
)


def test_the_suggested_game_settings_are_read_beside_the_players_own(tmp_path):
    from dudecmd.headtrack import game_settings as gs

    channel = tmp_path / "LIVE"
    path = channel / gs.ATTRIBUTES_REL
    path.parent.mkdir(parents=True)
    path.write_bytes(ATTRIBUTES.encode())
    assert gs.attributes_path(channel) == path and gs.attributes_path(tmp_path) is None
    wanted = gs.options()
    mine = gs.read(path, wanted)
    assert mine["HeadtrackingSource"] == "3" and mine["LookAheadEnabledSpaceship"] is None
    assert "SomethingPrivate" not in mine and "AudioMasterVolume" not in mine
    assert gs.same(mine["GForceHeadBobScale"], "0") and not gs.same(mine["HeadtrackingSource"], "1")
    assert [o.kind for o in wanted[:2]] == [gs.NEEDED, gs.NEEDED]
    # Roll in the seat follows NOVA's own Roll slider.
    assert {o.attr: o.value for o in gs.options(roll=1.0)}["HeadtrackingEnableRollSeat"] == "1"
    assert {o.attr: o.value for o in gs.options()}["HeadtrackingEnableRollSeat"] == "0"


def test_applying_game_settings_changes_only_those_and_can_be_put_back(tmp_path):
    from dudecmd.headtrack import game_settings as gs

    path = tmp_path / "attributes.xml"
    path.write_bytes(ATTRIBUTES.encode())
    chosen = [
        o for o in gs.options() if o.attr in ("HeadtrackingSource", "LookAheadEnabledSpaceship")
    ]
    with pytest.raises(system.SystemProblem):
        gs.apply(path, chosen, game_running=lambda: True)
    assert path.read_bytes() == ATTRIBUTES.encode() and not gs.has_backup(path)

    gs.apply(path, chosen, game_running=lambda: False)
    after = path.read_bytes().decode()
    assert '<Attr name="HeadtrackingSource" value="1"/>' in after
    assert ' <Attr name="LookAheadEnabledSpaceship" value="0"/>\r\n</Attributes>' in after
    # Every other line is exactly as it was.
    kept = [line for line in ATTRIBUTES.split("\r\n") if "HeadtrackingSource" not in line]
    assert all(line in after.split("\r\n") for line in kept)
    assert gs.read(path, chosen) == {"HeadtrackingSource": "1", "LookAheadEnabledSpaceship": "0"}

    # A second change keeps the first backup: the player's own setup.
    gs.apply(path, [gs.options()[1]], game_running=lambda: False)
    assert gs.has_backup(path)
    gs.restore(path, game_running=lambda: False)
    assert path.read_bytes() == ATTRIBUTES.encode() and not gs.has_backup(path)


def test_applied_game_settings_show_a_check_instead_of_an_empty_box(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from PySide6.QtWidgets import QApplication, QLabel

    from dudecmd.headtrack import game_settings as gs
    from dudecmd.ui.headtrack_page import GameSettingsBox

    path = tmp_path / "attributes.xml"
    path.write_bytes(ATTRIBUTES.encode())
    monkeypatch.setattr(gs, "attributes_path", lambda channel: path)
    monkeypatch.setattr(system, "game_running", lambda: False)
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")  # never on the real desktop
    app = QApplication.instance() or QApplication([])
    assert app.platformName() == "offscreen"
    box = GameSettingsBox(SimpleNamespace(config={}))

    def marked() -> int:
        rows = [box.rows.itemAt(i).widget() for i in range(box.rows.count())]
        return sum("(already set)" in [x.text() for x in r.findChildren(QLabel)] for r in rows)

    total, before, picked = box.rows.count(), marked(), len(box.chosen())
    assert before == 1 and picked > 1 and box.use.isEnabled()  # head bob was 0 already
    box.apply()
    assert box.rows.count() == total and marked() == before + picked
    assert box.said.text().startswith(f"✓ {picked} settings applied.")
    # Only the player's own calls still have a box, with nothing to apply until one is ticked.
    assert [o.kind for _b, o in box.boxes] == [gs.YOUR_CALL] * len(box.boxes)
    assert not box.use.isEnabled()
    box.boxes[0][0].setChecked(True)
    assert box.use.isEnabled()
    box.restore()
    assert marked() == before and len(box.chosen()) == picked

    # Lean to zoom goes up: applying the list mustn't turn off the option it needs.
    box.service.config["head_tracking"] = {"profile": {"lean": 1.0}}
    box.follow()
    assert gs.LEAN not in {o.attr for o in box.chosen()}
    assert gs.LEAN in {o.attr for _b, o in box.boxes}


def test_the_wizard_fits_a_range_for_each_direction():
    from dudecmd.headtrack import calibration as cal

    r = cal.Ranges()
    assert not r.complete()
    for yaw, pitch in [(0, 0), (38, 2), (-52, -1), (3, 22), (1, -8), (70, 0)]:
        r.add(yaw, pitch)
    assert r.measured() == {"left": True, "right": True, "up": True, "down": False}
    fit = cal.profile_from(r, noise=0.31)
    assert fit["range_right"] == pytest.approx(60 * 0.9)  # 70 is a stretch: capped
    assert fit["range_left"] == pytest.approx(52 * 0.9)
    assert fit["range_up"] == pytest.approx(22 * 0.9, abs=0.05)
    assert fit["range_down"] == 25.0  # never looked down far enough: the usual range
    assert fit["noise"] == 0.31
    assert cal.changed_from_defaults({"roll": 0.0, "left_right": 0.6, "range_left": 45.0}) == {
        "left_right": 0.6
    }
    assert "dark" in cal.advice({"fps": 30, "light": 30})
    assert "15 fps" in cal.advice({"fps": 15.2, "light": 80})
    assert cal.cover_from(talking=5.0, covered=45.0) == 15.0
    assert cal.cover_from(talking=20.0, covered=25.0) is None  # can't be told apart
    assert cal.cover_from(talking=0.2, covered=4.0) is None  # the sip barely showed
    assert cal.cover_from(talking=0.5, covered=20.0) == 6.0  # never lower than the floor
    assert cal.advice({"fps": 30, "light": 110}) == ""


# -- the page and the wizard --


@pytest.fixture
def ui_service(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from dudecmd.service import VoiceService
    from dudecmd.store.config import load_config

    app = QApplication.instance() or QApplication([])
    FakeProcess.made = []
    registry = {"path": None}
    monkeypatch.setattr(system, "trackir_library_folder", lambda: registry["path"])
    monkeypatch.setattr(
        system, "set_trackir_library_folder", lambda v: registry.__setitem__("path", v)
    )
    monkeypatch.setattr(system, "opentrack_running", lambda: False)
    monkeypatch.setattr(system, "game_running", lambda: False)
    monkeypatch.setattr(system, "game_up", lambda: False)
    monkeypatch.setattr(feature, "library_installed", lambda: True)
    monkeypatch.setattr(models, "installed", lambda folder=None, far_turns=True: True)
    monkeypatch.setattr(
        system, "list_cameras", lambda: [("Cam A", "id-a"), ("Cam B", "id-b"), ("Cam C", "id-c")]
    )
    s = VoiceService(load_config())
    s.pipeline = object()  # apply_config only checks that NOVA has started
    monkeypatch.setattr(
        type(s),
        "apply_config",
        lambda self, new: (
            self.config.clear(),
            self.config.update(new),
            self.apply_head_tracking(),
        )[0],
    )
    f = feature.Feature(s, spawn=FakeProcess, game_running=lambda: False)
    f._start_thread = lambda: None
    s.head_tracking = f
    yield SimpleNamespace(service=s, feature=f, app=app)


def _points(n=478):
    import numpy as np

    return np.full((n, 2), 0.5, np.float32).tobytes()


def _jpeg():
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImage

    image = QImage(64, 48, QImage.Format.Format_RGB888)
    image.fill(0x404040)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "JPG")
    return bytes(buffer.data())


def test_the_page_builds_without_touching_the_camera_and_saves_its_settings(ui_service):
    from dudecmd.ui.settings import SettingsDialog

    d = SettingsDialog(ui_service.service, None, "Head Tracking")
    page = d.headtrack_page
    assert page.built and not FakeProcess.made and not ui_service.feature.preview
    assert page.status.text() == "Off"
    page.enabled.setChecked(True)
    page.sliders["roll"].setValue(100)
    page.sliders["left_right"].setValue(60)
    page.boost.buttons["on"].setChecked(True)
    page.camera.setCurrentIndex(1)
    c = d.result_config()["head_tracking"]
    assert c["enabled"] and c["camera"] == 1 and c["boost"] == "on"
    assert (c["camera_name"], c["camera_id"]) == ("Cam B", "id-b")
    assert c["profile"] == {"roll": 1.0, "left_right": 0.6}  # only what differs
    # A page that was never opened leaves the settings alone.
    e = SettingsDialog(ui_service.service, None, "General")
    assert e.result_config()["head_tracking"] == ui_service.service.config["head_tracking"]


def test_show_camera_runs_the_camera_only_while_its_pressed_and_draws_the_mask(ui_service):
    from dudecmd.ui.settings import SettingsDialog

    d = SettingsDialog(ui_service.service, None, "Head Tracking")
    d.show()
    page, f = d.headtrack_page, ui_service.feature
    page.show_camera.setChecked(True)
    assert f.preview
    f.tick(now=0.0)
    assert FakeProcess.made[0].settings.preview
    FakeProcess.made[0].queue = [
        {
            "state": worker.TRACKING,
            "view": (30.0, -10.0, 0.0),
            "raw": (12.0, -4.0, 0.0),
            "fps": 30.0,
            "picture": _jpeg(),
            "points": _points(),
        }
    ]
    f.tick(now=0.1)
    page.refresh()
    assert page.camera_view.image is not None and len(page.camera_view.points) == 478
    assert page.head_view.view == (30.0, -10.0, 0.0)
    assert "30 fps" in page.status.text()
    page.camera_view.grab()  # paints the mask over the picture
    page.head_view.grab()
    page.center.click()
    assert FakeProcess.made[0].sent[-1] == "find center"
    page.show_camera.setChecked(False)
    assert not f.preview and page.camera_view.image is None
    d.close()


def test_setup_turns_off_the_settings_picture_and_never_opens_the_camera_twice(
    ui_service, monkeypatch
):
    """Some webcams can't be opened twice at once."""
    from dudecmd.ui.headtrack_wizard import HeadTrackWizard
    from dudecmd.ui.settings import SettingsDialog

    d = SettingsDialog(ui_service.service, None, "Head Tracking")
    d.show()
    page, f = d.headtrack_page, ui_service.feature
    page.show_camera.setChecked(True)
    f.tick(now=0.0)
    assert len(FakeProcess.made) == 1
    seen = {}

    def opened(wizard):  # in place of the wizard's window
        f.tick(now=0.1)
        page.refresh()
        seen.update(
            pressed=page.show_camera.isChecked(),
            picture=page.camera_view.image,
            preview=f.preview,
            running=[p for p in FakeProcess.made if not p.stopped],
        )
        wizard.reject()

    monkeypatch.setattr(HeadTrackWizard, "exec", opened)
    page.setup.click()
    assert not seen["pressed"] and seen["picture"] is None  # Settings let go of it
    assert seen["preview"] and len(seen["running"]) == 1  # and only setup has it
    f.tick(now=0.2)
    assert not f.preview and all(p.stopped for p in FakeProcess.made)
    d.close()


def test_the_wizard_measures_and_turns_head_tracking_on(ui_service):
    from dudecmd.ui.headtrack_wizard import HeadTrackWizard

    f = ui_service.feature
    w = HeadTrackWizard(ui_service.service)
    assert f.preview and w.page() is w.camera_page and not w.next_btn.isEnabled()
    f.tick(now=0.0)
    process = FakeProcess.made[0]

    def status(**more):
        process.queue = [
            {
                "state": worker.TRACKING,
                "fps": 30.0,
                "light": 120,
                "picture": _jpeg(),
                "points": _points(),
                **more,
            }
        ]
        f.tick(now=1.0)
        w._refresh()

    status()
    assert w.next_btn.isEnabled() and "NOVA can see you" in w.camera_page.said.text()
    w.next()
    assert w.page() is w.still_page and not w.next_btn.isEnabled()
    w.still_page.measure.click()
    assert process.sent[-1] == "find center"
    status(state=worker.FINDING_CENTER)
    status(noise=0.3)
    assert w.still_page.done and w.next_btn.isEnabled()
    w.next()
    assert w.page() is w.look_page and not w.next_btn.isEnabled()
    for raw in [(40.0, 0.0, 0.0), (-50.0, 0.0, 0.0), (0.0, 20.0, 0.0), (0.0, -18.0, 0.0)]:
        status(raw=raw)
    assert w.next_btn.isEnabled() and "Left: 50°" in w.look_page.marks["left"].text()
    w.next()
    assert w.page() is w.habits_page and w.skip.isVisible() is not None
    assert process.sent[-1] == ("profile", {"cover_lower": 1000.0})  # measuring: no holds
    assert "Messer Files" in w.habits_page.text.text()
    w.habits_page.start.click()  # Start Reading
    status(cover=(0.4, 3.0))
    status(cover=(0.5, 5.0))
    status(cover=(20.0, 60.0))  # the whole head moved: says nothing about talking
    w.habits_page.start.click()  # Done
    status(cover=(0.5, 30.0))  # between the two: not counted
    assert not w.next_btn.isEnabled()
    w.habits_page.start.click()  # Start Drinking
    status(cover=(0.6, 45.0))
    w.habits_page.start.click()  # Done
    assert w.habits_page.fitted == 15.0 and w.next_btn.isEnabled()  # between 5 and 45
    assert "Click <b>Next</b>" in w.habits_page.said.text()
    w.next()
    assert ("profile", {"cover_lower": 15.0}) in process.sent
    assert w.page() is w.keys_page and not w.next_btn.isEnabled()  # no recenter key yet
    assert "recenter key" in w.keys_page.recenter_said.text()
    w.skip.click()
    assert w.page() is w.game_page
    w.next()
    assert w.page() is w.try_page and w.next_btn.text() == "Turn On Head Tracking"
    assert (
        "profile",
        {
            "range_left": 45.0,
            "range_right": 36.0,
            "range_up": 18.0,
            "range_down": 16.2,
            "noise": 0.3,
        },
    ) in process.sent
    w.try_page.sliders["left_right"].setValue(70)
    assert process.sent[-1] == ("profile", {"left_right": 0.7})
    w.next()
    saved = ui_service.service.config["head_tracking"]
    assert saved["camera_name"] == "Cam A" and saved["camera_id"] == "id-a"
    assert saved["enabled"] and saved["set_up"] and not f.preview
    assert saved["profile"] == {
        "left_right": 0.7,
        "range_right": 36.0,
        "range_up": 18.0,
        "range_down": 16.2,
        "noise": 0.3,
        "cover_lower": 15.0,
    }


def test_closing_the_wizard_part_way_saves_nothing_and_stops_the_camera(ui_service):
    from dudecmd.ui.headtrack_wizard import HeadTrackWizard

    before = dict(ui_service.service.config["head_tracking"])
    w = HeadTrackWizard(ui_service.service)
    ui_service.feature.tick(now=0.0)
    w.camera_page.camera.setCurrentIndex(2)
    w.reject()
    assert ui_service.service.config["head_tracking"] == before
    assert not ui_service.feature.preview
    ui_service.feature.tick(now=1.0)
    assert not ui_service.feature.tracker.running
    assert ui_service.feature.tracker.settings.camera == 0


def test_skip_leaves_the_habits_page_without_finishing_it(ui_service):
    from dudecmd.ui.headtrack_wizard import HeadTrackWizard

    w = HeadTrackWizard(ui_service.service)
    w.go(w.pages.index(w.habits_page))
    assert not w.next_btn.isEnabled()
    w.habits_page.start.click()  # part way through a test
    w.skip.click()
    assert w.page() is w.keys_page and w.habits_page.fitted is None
    w.reject()


def test_a_habits_test_that_cant_tell_them_apart_still_lets_you_go_on(ui_service):
    from dudecmd.ui.headtrack_wizard import HeadTrackWizard

    w = HeadTrackWizard(ui_service.service)
    page = w.habits_page
    w.go(w.pages.index(page))
    page.start.click()
    page.start.click()  # nothing was seen: the same test again
    assert page.step == 0 and "try again" in page.said.text()
    for level in (20.0, 22.0):
        page.start.click()
        page.update_from({"cover": (0.5, level)})
        page.start.click()
    assert page.fitted is None and w.next_btn.isEnabled() and "Next" in page.said.text()
    page.again.click()
    assert page.step == 0 and not w.next_btn.isEnabled() and page.start.text() == "Start Reading"
    w.reject()


def test_going_back_and_forth_keeps_what_was_measured_until_the_camera_changes(ui_service):
    from dudecmd.ui.headtrack_wizard import HeadTrackWizard

    w = HeadTrackWizard(ui_service.service)
    look, page = w.look_page, w.habits_page
    w.still_page.done, w.still_page.noise = True, 0.3
    w.go(w.pages.index(look))
    for raw in [(40.0, 0.0, 0.0), (-50.0, 0.0, 0.0), (0.0, 20.0, 0.0), (0.0, -18.0, 0.0)]:
        look.update_from({"state": worker.TRACKING, "raw": raw})
    w.next()
    for level in (5.0, 45.0):
        page.start.click()
        page.update_from({"cover": (0.5, level)})
        page.start.click()
    w.next()
    w.try_page.sliders["up"].setValue(110)
    said = page.said.text()
    for _ in range(4):
        w.previous()
    assert w.page() is w.camera_page and w.still_page.complete()
    w.go(w.pages.index(look))
    assert look.complete() and "50°" in look.marks["left"].text()
    w.next()
    assert page.finished and page.fitted == 15.0 and page.said.text() == said
    assert w.next_btn.isEnabled() and w.profile["up"] == 1.1
    w.go(0)
    w.camera_page.camera.setCurrentIndex(1)  # another camera sees it all differently
    assert not (w.still_page.complete() or look.complete() or page.complete())
    w.reject()


def test_the_camera_page_doesnt_swap_its_text_back_and_forth(ui_service, monkeypatch):
    from dudecmd.ui import headtrack_wizard as hw

    clock = {"now": 100.0}
    monkeypatch.setattr(hw.time, "monotonic", lambda: clock["now"])
    w = hw.HeadTrackWizard(ui_service.service)
    page, seen = w.camera_page, set()

    def show(seconds, fps, points=b"x"):
        for i in range(int(seconds * 15)):
            clock["now"] += 1 / 15
            page.update_from({"picture": b"x", "points": points, "light": 100, "fps": fps(i)})
            seen.add(page.said.text())

    show(5, lambda i: 15 if i % 2 else 30)
    show(0.5, lambda i: 30, points=b"")  # a blink of no face
    assert len(seen) == 1 and page.complete()
    show(3, lambda i: 15 + i % 2)  # really slow: said once, with one number
    assert len(seen) == 2 and "fps" in page.said.text()
    show(2, lambda i: 30, points=b"")
    assert not page.complete() and "not a face" in page.said.text()
    w.reject()


def test_setup_asks_for_a_press_of_the_recenter_key(ui_service):
    from dudecmd.ui.headtrack_wizard import HeadTrackWizard

    s = ui_service.service
    s.index = SimpleNamespace(actions=[_action(Bind("keyboard", 1, "f5"))], devices=[])
    s.source = SimpleNamespace(observer=None)
    w = HeadTrackWizard(s)
    w.go(w.pages.index(w.keys_page))
    assert w.next_btn.isEnabled() and "Press it now" in w.keys_page.recenter_said.text()
    s.source.observer(_key("f5"))  # heard before head tracking has ever been on
    w._refresh()
    assert "NOVA saw it" in w.keys_page.recenter_said.text()
    w.reject()
    assert s.source.observer is None


def test_the_camera_list_keeps_a_camera_thats_unplugged(ui_service, monkeypatch):
    from dudecmd.ui.headtrack_page import CameraPicker

    saved = {"camera": 1, "camera_name": "Cam B", "camera_id": "id-b"}
    assert CameraPicker(saved).currentText() == "Cam B"
    monkeypatch.setattr(system, "list_cameras", lambda: [("Cam C", "id-c"), ("Cam B", "id-b")])
    assert CameraPicker({**saved, "camera": 0}).currentIndex() == 1
    monkeypatch.setattr(system, "list_cameras", lambda: [("Cam C", "id-c")])
    picker = CameraPicker(saved)
    assert picker.currentText() == "Cam B (not connected)" and picker.choice() == saved
    monkeypatch.setattr(system, "list_cameras", lambda: [])
    assert CameraPicker({"camera": 2}).currentText() == "Camera 3"


def test_the_games_on_off_key_pauses_nova_and_then_closes_the_camera(nova, monkeypatch):
    f, clock = nova.feature, {"now": 1000.0}
    monkeypatch.setattr(feature.time, "monotonic", lambda: clock["now"])
    focused = {"on": True}
    monkeypatch.setattr(system, "game_focused", lambda: focused["on"])
    toggle = _action(Bind("keyboard", 1, "f6"), name=recenter.ON_OFF)
    nova.service.index = SimpleNamespace(actions=[toggle], devices=[])
    f.apply()

    def press():
        nova.service.source.observer(_key("f6"))
        nova.service.source.observer(_key("f6", down=False))

    press()
    assert not f.paused  # no game: nothing to follow
    nova.game["running"] = True
    f.tick(now=0.0)
    process = FakeProcess.made[0]
    focused["on"] = False
    press()
    assert not f.paused  # the game didn't get that press
    focused["on"] = True
    press()
    assert f.paused and process.sent[-1] == ("paused", True)
    assert f.tick(now=1.0)["marker"] == feature.PAUSED and not process.stopped
    press()
    assert process.sent[-1] == ("paused", False)
    assert f.tick(now=2.0)["marker"] == feature.RESUMED
    press()
    clock["now"] += feature.CAMERA_OFF_AFTER + 1
    assert f.tick(now=70.0)["state"] == worker.STOPPED and process.stopped
    press()  # back on: the camera opens again
    f.tick(now=71.0)
    assert len(FakeProcess.made) == 2 and not FakeProcess.made[1].settings.paused
    press()
    nova.game["running"] = False
    f.tick(now=75.0)
    assert not f.paused  # the next game starts with it on
    nova.service.config["head_tracking"]["follow_game_key"] = False
    f.apply()
    assert nova.service.source.observer is None


def test_leaning_is_always_suggested_off_but_never_forced_on_someone_using_it():
    from dudecmd.headtrack import game_settings as gs

    off = {o.attr: o for o in gs.options()}
    on = {o.attr: o for o in gs.options(lean=1.0)}
    assert off[gs.LEAN].value == on[gs.LEAN].value == "0"
    assert off[gs.LEAN].kind != gs.YOUR_CALL and on[gs.LEAN].kind == gs.YOUR_CALL
    assert all(on[k] == off[k] for k in off if k != gs.LEAN)
