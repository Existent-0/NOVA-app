"""Location: when a place is said, what it says, and the text over the game."""

from __future__ import annotations

from datetime import datetime

from test_ui import qapp, service  # noqa: F401
from test_voice import index  # noqa: F401

from dudecmd.telemetry.arrivals import REPEAT_S, Arrivals, Place, stardate
from dudecmd.telemetry.schema import api_pb2, types_pb2

# Names and ids as Star Citizen 5.0 sends them.
PYRO = [("PyroSolarSystem", "Pyro System"), ("PyroStar", "Pyro")]
CHECKMATE = [*PYRO, ("RR_P2_L4", "Checkmate")]
NYX_GATEWAY = [*PYRO, ("RR_JP_PyroNyx", "Nyx Gateway")]
HURSTON = [("StantonSolarSystem", "Stanton System"), ("StantonStar", "Stanton"),
           ("Stanton1", "Hurston")]  # fmt: skip
LORVILLE = [*HURSTON, ("Stanton1_Lorville", "Lorville")]


def frame(where=(), state="IN_GAME", health=100.0, traveling=False, actor=True):
    f = api_pb2.TelemetryStreamResponse()
    f.game.state = getattr(types_pb2, f"GAME_STATE_{state}")
    if actor:
        f.actor.vitals.health.current, f.actor.vitals.health.max = health, 100.0
        for ident, name in where:
            f.actor.state.location.hierarchy.add(id=ident, display_name=name)
    if traveling:
        f.vehicle.state.quantum_travel.state = types_pb2.QUANTUM_TRAVEL_STATE_TRAVELING
    return f


class Clock:
    """Feeds one report for a while, four looks a second, and collects what's said."""

    def __init__(self):
        self.a, self.t = Arrivals(), 1000.0

    def stay(self, f, seconds=2.0, ready=True):
        said = []
        for _ in range(int(seconds * 4)):
            p = self.a.update(f, self.t, ready)
            self.t += 0.25
            if p:
                said.append(p)
        return said


def test_loading_in_says_where_you_are_once():
    c = Clock()
    assert c.stay(frame(state="FRONT_END", actor=False)) == []
    assert c.stay(frame(CHECKMATE, state="LOADING")) == []  # known already, but not in yet
    assert c.stay(frame(CHECKMATE), 30) == [Place("Checkmate", "Pyro")]
    c.stay(frame(state="LOADING", actor=False))  # out to the menu and straight back in
    assert c.stay(frame(CHECKMATE)) == [Place("Checkmate", "Pyro")]


def test_deep_space_says_nothing_and_arriving_does():
    c = Clock()
    c.stay(frame(CHECKMATE))
    assert c.stay(frame(PYRO)) == [] and c.stay(frame(PYRO[:1])) == []
    assert c.stay(frame(NYX_GATEWAY)) == [Place("Nyx Gateway", "Pyro")]


def test_leaving_a_city_for_its_planet_is_not_arriving():
    c = Clock()
    c.stay(frame(PYRO))
    assert c.stay(frame(HURSTON)) == [Place("Hurston", "Stanton")]
    assert c.stay(frame(LORVILLE)) == [Place("Lorville", "Hurston")]
    assert c.stay(frame(HURSTON)) == []


def test_waking_up_after_dying_says_it_even_in_the_same_place():
    c = Clock()
    c.stay(frame(LORVILLE))
    assert c.stay(frame(LORVILLE, health=0.0)) == []
    assert c.stay(frame(LORVILLE)) == [Place("Lorville", "Hurston")]
    c.stay(frame(actor=False))  # or the game drops the character in between
    assert c.stay(frame(LORVILLE)) == [Place("Lorville", "Hurston")]


def test_a_border_does_not_repeat_or_flicker():
    c = Clock()
    c.stay(frame(CHECKMATE))
    c.stay(frame(PYRO))
    assert c.stay(frame(CHECKMATE)) == []  # back within the minute
    c.stay(frame(PYRO), REPEAT_S + 1)
    assert c.stay(frame(NYX_GATEWAY), 0.25) == []  # one stray report
    assert c.stay(frame(PYRO)) == []
    assert c.stay(frame(CHECKMATE)) == [Place("Checkmate", "Pyro")]


def test_quantum_travel_waits_until_you_arrive():
    c = Clock()
    c.stay(frame(PYRO))
    assert c.stay(frame(HURSTON, traveling=True)) == []
    assert c.stay(frame(HURSTON)) == [Place("Hurston", "Stanton")]


def test_an_arrival_waits_until_the_player_can_see_it():
    c = Clock()
    assert c.stay(frame(CHECKMATE), 60, ready=False) == []
    assert c.stay(frame(CHECKMATE)) == [Place("Checkmate", "Pyro")]


def test_a_dropped_connection_or_a_nameless_place_says_nothing():
    c = Clock()
    c.stay(frame(CHECKMATE))
    c.stay(None)
    assert c.stay(frame(CHECKMATE)) == []
    c.stay(frame(PYRO))
    assert c.stay(frame([*PYRO, ("RR_P9", "")])) == []
    assert c.stay(frame([*PYRO, ("RR_P9", "@loc_missing")])) == []


def test_stardate_is_the_games_year_with_this_pcs_time():
    assert stardate(datetime(2026, 12, 28, 17, 30)) == "Stardate 2956.12.28 · 17:30"
    assert stardate(datetime(2028, 2, 29, 0, 5)) == "Stardate 2958.02.29 · 00:05"


def _title(service):  # noqa: F811
    from dudecmd.ui.overlays.location import LocationTitle

    service.config["access"]["reduce_motion"] = "on"
    return LocationTitle(service, title_font="Saira SemiCondensed")


def test_title_shows_three_lines_and_the_stardate_can_go(service, qapp):  # noqa: F811
    box = _title(service)
    when = datetime(2026, 12, 28, 17, 30)
    box.show_place(Place("Everus Harbor", "Hurston"), when)
    assert box.isVisible() and box.linger.isActive()
    assert [t for t, _f in box._lines()] == [
        "Everus Harbor",
        "Hurston",
        "Stardate 2956.12.28 · 17:30",
    ]
    box._fade_out()  # Reduce motion: straight off
    assert not box.isVisible()
    service.config["location_overlay"]["stardate"] = False
    box.show_place(Place("Everus Harbor", "Hurston"), when)
    assert [t for t, _f in box._lines()] == ["Everus Harbor", "Hurston"]
    service.config["location_overlay"]["enabled"] = False
    box.settings_changed()
    assert not box.isVisible()
    box.show_place(Place("Lorville", "Hurston"), when)
    assert not box.isVisible()


def test_title_fades_in_and_out(service, qapp):  # noqa: F811
    box = _title(service)
    service.config["access"]["reduce_motion"] = "off"
    box.show_place(Place("Lorville", "Hurston"))
    assert box.fade.startValue() < 0.01 and box.fade.endValue() == 1.0
    box.fade.setCurrentTime(box.fade.duration())
    assert box.isVisible()
    box._fade_out()
    assert box.fade.endValue() == 0.0
    box.fade.setCurrentTime(box.fade.duration())
    assert not box.isVisible()


def test_title_has_no_background_and_sits_bottom_left(service, qapp):  # noqa: F811
    box = _title(service)
    screen = qapp.primaryScreen().geometry()
    assert box.x() < screen.width() / 4 and box.geometry().center().y() > screen.height() / 2
    assert screen.contains(box.geometry())
    box.show_place(Place("Lorville", "Hurston"))
    img = box.grab().toImage()
    assert img.pixelColor(img.width() - 3, 3).alpha() == 0
    assert any(
        img.pixelColor(x, y).alpha() > 200
        for x in range(0, img.width() // 2, 2)
        for y in range(0, img.height(), 2)
    )


def test_long_names_and_big_text_fit(service, qapp):  # noqa: F811
    box = _title(service)
    _head, body = box._fonts()
    small = box._fitted("ARC-L4 Faint Glen Station " * 2, _head, 500)[1]
    assert small.pixelSize() < _head.pixelSize()
    bottom = box.geometry().bottom()
    box.set_style(head_size=48, body_size=40)
    assert box.height() >= box._need() and box.geometry().bottom() == bottom


def test_same_distance_from_the_corner_on_every_screen(service, qapp, monkeypatch):  # noqa: F811
    from PySide6.QtCore import QRect

    from dudecmd.ui.overlays import location

    box = _title(service)
    size = {"now": QRect(0, 0, 1920, 1080)}
    monkeypatch.setattr(location, "_area", lambda _screen: size["now"])
    sizes = [(1280, 720), (1920, 1080), (2560, 1440), (3440, 1440), (3840, 2160), (5120, 1440)]

    def places():
        for w, h in sizes:
            size["now"] = QRect(0, 0, w, h)
            g = box.saved_geometry()
            assert size["now"].contains(g), (w, h)
            assert location._side(g) == "left", (w, h)
            yield g.left(), h - 1 - g.bottom()

    assert set(places()) == {(location.MARGIN, location.MARGIN)}
    # Moved by hand: that distance is kept too.
    size["now"] = QRect(0, 0, 1920, 1080)
    box.arrange(bar=False)
    box.setGeometry(QRect(100, 1080 - 30 - 150, 500, 150))
    box.end_arrange(quiet=True)
    assert set(places()) == {(100, 30)}
    # Put at the right of a big screen, it still fits on a small one.
    size["now"] = QRect(0, 0, 3840, 2160)
    box.arrange(bar=False)
    box.setGeometry(QRect(3000, 100, 700, 150))
    box.end_arrange(quiet=True)
    size["now"] = QRect(0, 0, 1280, 720)
    assert size["now"].contains(box.saved_geometry())
    # A saved layout's own place wins.
    service.config["location_overlay"]["geometry"] = [10, 20, 400, 150]
    assert box.saved_geometry().topLeft().toTuple() == (10, 20)


def test_hide_all_and_arrange(service, qapp):  # noqa: F811
    from dudecmd.ui.overlays.manager import OverlayManager

    box = _title(service)
    m = OverlayManager(service)
    m.register(box, "Location")
    m.set_hidden(True)
    box.show_place(Place("Lorville", "Hurston"))
    assert not box.isVisible()
    m.set_hidden(False)
    m.arrange_all([box])
    assert box.isVisible() and box.arranging
    m.end_arrange_all()
    assert not box.isVisible() and service.config["location_overlay"]["geometry"]


def test_settings_switches_save(service, qapp):  # noqa: F811
    from dudecmd.ui.settings import SettingsDialog

    d = SettingsDialog(service, None, "Location")
    assert d.stack.currentWidget() is d.subs["Location"]
    d.ensure_all()
    assert d.location_on.isChecked() and d.location_date.isChecked()
    d.location_date.setChecked(False)
    d.location_on.setChecked(False)
    saved = d.result_config()["location_overlay"]
    assert saved["enabled"] is False and saved["stardate"] is False


def test_the_main_window_shows_it_from_what_the_game_says(service, qapp, monkeypatch):  # noqa: F811
    from dudecmd.ui import main_window
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.theme import load_theme

    w = main_window.MainWindow(service, Bridge(service), load_theme("nova"))
    w.place_timer.stop()
    clock = {"t": 0.0}
    monkeypatch.setattr(main_window.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(service, "game_frame", lambda: frame(CHECKMATE))

    def look(times=8):
        for _ in range(times):
            clock["t"] += 0.25
            w._check_place()

    w.overlays.away = True  # another window is in front
    look()
    assert not w.location_title.isVisible()
    w.overlays.away = False
    look()
    assert w.location_title.isVisible() and w.location_title.place.name == "Checkmate"
    w.overlays.away = True  # alt-tabbed while it's up
    look(1)
    assert not w.location_title.isVisible()
    w.tray.hide()
