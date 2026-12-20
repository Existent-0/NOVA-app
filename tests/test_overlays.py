"""The Overlay System (spec 3.5): one registry, Hide All, Arrange All, snapping, screens."""

from __future__ import annotations

from PySide6.QtCore import QRect
from test_ui import qapp, service  # noqa: F401
from test_voice import index  # noqa: F401


def _manager(service):  # noqa: F811
    from dudecmd.ui.overlay import Overlay
    from dudecmd.ui.overlays.manager import OverlayManager

    m = OverlayManager(service)
    boxes = [Overlay(service, key=k) for k in ("overlay", "message_overlay", "scan_overlay")]
    for box, name in zip(boxes, ("Command Overlay", "Custom Messages", "Mining Signatures"),
                         strict=True):  # fmt: skip
        m.register(box, name)
    return m, boxes


def test_registering_masks_every_overlay_from_the_screen_reader(service, qapp):  # noqa: F811
    m, boxes = _manager(service)
    assert service.overlay_windows == tuple(int(b.winId()) for b in boxes)
    assert m.name_of(boxes[2]) == "Mining Signatures" and boxes[2].manager is m


def test_hide_all_keeps_results_off_screen_then_brings_back_what_showed(service, qapp):  # noqa: F811
    m, (cmd, msg, scan) = _manager(service)
    msg.show_message("Quantum spooling")
    assert msg.isVisible()
    m.set_hidden(True)
    assert not msg.isVisible()
    cmd.show_message("Landing gear down")  # arrives while hidden
    assert not cmd.isVisible() and not cmd.pulse.isActive()
    m.set_hidden(False)
    assert msg.isVisible()  # it was showing, so it comes back
    assert not scan.isVisible()  # it wasn't
    assert m.toggle_hidden() is True and not msg.isVisible()


def test_arrange_all_shows_everything_and_saves_every_position(service, qapp):  # noqa: F811
    m, boxes = _manager(service)
    saved = []
    m.arranged.connect(lambda: saved.append(1))
    m.arrange_all()
    assert all(b.isVisible() and b.arranging for b in boxes)
    assert all(b.bar is None for b in boxes)  # one bar for all, not one each
    assert m.bar.isVisible()
    boxes[0].setGeometry(QRect(100, 100, 400, 120))
    m.end_arrange_all()
    assert saved == [1] and not any(b.isVisible() for b in boxes)
    assert service.config["overlay"]["geometry"] == [100, 100, 400, 120]
    assert all("geometry" in service.config[k] for k in ("message_overlay", "scan_overlay"))


def test_one_overlay_can_be_arranged_on_its_own(service, qapp):  # noqa: F811
    """An overlay's Arrange button in Settings: just that one, with the same bar."""
    from dudecmd.ui.overlays.arrange_all import ONE

    m, (a, b, c) = _manager(service)
    saved = []
    m.arranged.connect(lambda: saved.append(1))
    m.arrange_all([b])
    assert b.arranging and not a.arranging and not c.arranging
    assert m.bar.text.text() == ONE
    b.setGeometry(QRect(300, 300, 400, 120))
    m.end_arrange_all()
    assert saved == [1] and not b.arranging
    assert service.config["message_overlay"]["geometry"] == [300, 300, 400, 120]
    m.arrange_all([])  # nothing to arrange (no notes yet): straight back to Settings
    assert saved == [1, 1] and not m.arranging_all


def test_edges_snap_to_other_overlays(service, qapp):  # noqa: F811
    m, (a, b, c) = _manager(service)
    m.arrange_all()
    a.setGeometry(QRect(200, 200, 300, 100))  # right edge at 500
    c.hide()
    moved = m.snap(b, QRect(505, 400, 200, 80), "")  # left edge 5 px off a's right
    assert moved.left() == 500 and moved.top() == 400
    far = m.snap(b, QRect(530, 400, 200, 80), "")
    assert far.left() == 530  # too far to snap
    grown = m.snap(b, QRect(520, 296, 200, 6), "t")  # top edge 4 px off a's bottom
    assert grown.top() == 300 and grown.bottom() == 301
    m.end_arrange_all()


def test_a_box_covering_another_gets_a_warning_edge(service, qapp):  # noqa: F811
    m, (a, b, c) = _manager(service)
    m.arrange_all()
    a.setGeometry(QRect(200, 200, 300, 100))
    b.setGeometry(QRect(250, 250, 300, 100))
    c.setGeometry(QRect(900, 600, 300, 100))
    m.moved()
    assert a.overlap and b.overlap and not c.overlap
    b.setGeometry(QRect(250, 400, 300, 100))
    m.moved()
    assert not a.overlap and not b.overlap
    m.end_arrange_all()
    assert not a.overlap  # the warning never outlives Arrange All


def test_a_box_left_on_a_lost_screen_comes_back(service, qapp):  # noqa: F811
    m, (a, _b, _c) = _manager(service)
    a.show_message("Hello")
    assert a.isVisible()
    a.setGeometry(QRect(-20000, -20000, 300, 100))  # where a screen used to be
    m.refit()
    from PySide6.QtGui import QGuiApplication

    assert any(s.availableGeometry().intersects(a.geometry()) for s in QGuiApplication.screens())


def test_hide_overlays_is_a_spoken_app_command():
    from dudecmd.pipeline import APP_LABELS, APP_PHRASES

    assert "hide overlays" in APP_PHRASES["app:overlays"]
    assert APP_LABELS["app:overlays"]


def test_settings_keeps_hide_overlay_keys_apart_from_the_others(service, qapp):  # noqa: F811
    from dudecmd.ui.settings import SettingsDialog

    d = SettingsDialog(service, None, "General")
    d.ensure_all()
    d.hide_keys.set_texts(["f8"])
    assert d.result_config()["behavior"]["hide_overlay_hotkeys"] == ["f8"]
    d.mute_keys.add_text("f8")
    page, why = d._hotkey_clash()
    assert page == "Hotkeys" and "Hide overlays key" in why


def test_layouts_keep_places_and_switch_back(service, qapp, tmp_path):  # noqa: F811
    m, (a, b, c) = _manager(service)
    service.config["overlay"]["geometry"] = [100, 100, 400, 120]
    service.config["overlay"]["enabled"] = True
    assert m.save_layout("  Hauling ") == "Hauling"
    service.config["overlay"]["geometry"] = [700, 500, 400, 120]
    service.config["overlay"]["enabled"] = False
    m.save_layout("Mining")
    assert m.apply_layout("Hauling")
    assert service.config["overlay"]["geometry"] == [100, 100, 400, 120]
    assert service.config["overlay"]["enabled"] is True
    assert service.config["overlay_layout"] == "Hauling"
    assert not m.apply_layout("Nope")
    m.delete_layout("Hauling")
    assert list(m.layouts()) == ["Mining"] and "overlay_layout" not in service.config


def test_a_layouts_name_is_a_phrase_with_voice_control(service, qapp):  # noqa: F811
    m, _boxes = _manager(service)
    m.save_layout("Hauling")
    p = service.pipeline
    p.layout_names = lambda: list(
        service.config.get("overlay_layouts") or {}
    )  # as the service does
    p.voice_control = True
    p.reload_phrases()
    assert p.matcher.match("hauling layout").command_id == "app:layout:Hauling"


def test_settings_uses_a_layout_straight_away_and_keeps_it(service, qapp):  # noqa: F811
    from PySide6.QtWidgets import QWidget

    from dudecmd.ui.settings import SettingsDialog

    host = QWidget()
    host.overlays, _boxes = _manager(service)
    service.config["overlay"]["enabled"] = True
    host.overlays.save_layout("Hauling")
    service.config["overlay"]["enabled"] = False
    d = SettingsDialog(service, host, "Overlays")
    d.ensure_all()
    assert d.layout_pick.currentText() == "Hauling" and not d.layout_use.isHidden()
    d._use_layout()
    assert d.ov_enabled.isChecked()
    c = d.result_config()
    assert c["overlay_layout"] == "Hauling" and "Hauling" in c["overlay_layouts"]
