"""The black hole menu logo: its breath, its clock, and that it costs nothing at rest."""

from __future__ import annotations

import os

import pytest

from dudecmd.ui.widgets import logo_menu as lm


def test_breath_curve_key_points():
    c = lm.breath_curve
    assert c(0.0) == 0.0
    assert c(lm.INHALE) == pytest.approx(1.0)
    assert c(lm.INHALE + lm.HOLD / 2) == 1.0
    assert c(lm.INHALE + lm.HOLD) == pytest.approx(1.0)
    assert c(lm.INHALE + lm.HOLD + lm.EXHALE) == pytest.approx(0.0, abs=1e-9)
    assert c(0.97) == 0.0  # resting
    assert c(1.0) == 0.0
    assert c(2.2) == pytest.approx(c(0.2))  # every breath is the same


def test_breath_segments_add_up():
    assert lm.INHALE + lm.HOLD + lm.EXHALE + lm.REST == pytest.approx(1.0)
    assert lm.REST >= 0


def test_breath_curve_is_continuous_and_monotonic_in_each_part():
    n = 4000
    xs = [i / n for i in range(n + 1)]
    ys = [lm.breath_curve(x) for x in xs]
    assert all(abs(b - a) < 0.01 for a, b in zip(ys, ys[1:], strict=False))  # no jumps
    ends = (lm.INHALE, lm.INHALE + lm.HOLD, lm.INHALE + lm.HOLD + lm.EXHALE)
    rise = [y for x, y in zip(xs, ys, strict=True) if x <= ends[0]]
    fall = [y for x, y in zip(xs, ys, strict=True) if ends[1] <= x <= ends[2]]
    assert rise == sorted(rise)
    assert fall == sorted(fall, reverse=True)
    assert all(0.0 <= y <= 1.0 for y in ys)


def test_a_new_breath_picks_up_where_the_last_one_settled_from():
    for amount in (0.05, 0.3, 0.5, 0.9):
        t = lm.inhale_phase(amount)
        assert 0 <= t <= lm.INHALE
        assert lm.breath_curve(t) == pytest.approx(amount, abs=1e-6)


def test_one_breath_takes_13_and_a_half_seconds_and_the_swirls_keep_their_speed():
    assert lm.CYCLE_S == 13.5
    assert lm.INFALL_PACE == pytest.approx(6.0 / 9.0)


def test_frames_follow_the_screen_between_60_and_120():
    assert lm.frame_ms(60) == 17
    assert lm.frame_ms(144) == 8  # capped at 120 a second
    assert lm.frame_ms(30) == 17  # never slower than 60
    assert lm.frame_ms(0) == 17  # unknown screen


@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


class _Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def logo(qapp, monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(lm.time, "monotonic", clock)
    still = {"on": False}
    b = lm.LogoMenuButton(64, lambda: still["on"])
    b.clock, b.still = clock, still
    yield b
    b._timer.stop()
    b.deleteLater()


def _run(b, seconds: float, step: float = 1 / 60) -> None:
    t = 0.0
    while t < seconds and b.is_animating():
        b.clock.t += step
        b._tick()
        t += step


def test_it_plays_once_through_the_nova_then_settles(logo):
    from dudecmd.ui.nova_core import CYCLE_S, NOVA_END
    from dudecmd.ui.widgets.logo_menu import SETTLE_FROM

    logo.show()
    assert logo.is_animating() and logo._calm == 0.0
    _run(logo, CYCLE_S * NOVA_END + 0.2)
    assert logo.is_animating() and logo._calm == 0.0  # through the nova at full speed
    speeds, t0 = [], logo._core.t
    while logo.is_animating():
        _run(logo, 1 / 60)
        speeds.append(logo._core.t - t0)
        t0 = logo._core.t
    assert logo._calm == 1.0  # resting: hole and rings, nothing mid-motion
    # (The last step parks the clock at the next cycle's start, once it is fully at rest.)
    settling = speeds[int((SETTLE_FROM - NOVA_END) * CYCLE_S * 60) + 2 : -1]
    assert all(
        b <= a + 1e-9 for a, b in zip(settling, settling[1:], strict=False)
    )  # only ever slows
    logo.hide()
    logo.show()
    assert not logo.is_animating()  # only once, not every time it's shown


def test_a_pointer_passing_over_does_not_start_the_cycle(logo):
    from dudecmd.ui.nova_core import CYCLE_S

    logo.show()
    _run(logo, CYCLE_S + 3)
    logo.enterEvent(None)
    _run(logo, 0.2)
    assert logo._calm == 1.0  # just brightened a touch
    logo.leaveEvent(None)
    _run(logo, 2.0)
    assert not logo.is_animating() and logo._calm == 1.0


def test_staying_plays_it_and_leaving_melts_back_to_rest(logo):
    from dudecmd.ui.nova_core import CYCLE_S

    logo.show()
    _run(logo, CYCLE_S + 3)
    logo.enterEvent(None)
    _run(logo, 2.0)
    assert logo.is_animating() and logo._calm == 0.0 and logo._lit == 1.0
    logo.leaveEvent(None)
    _run(logo, 0.5)
    assert 0.0 < logo._calm < 1.0  # on its way back, not a jump
    _run(logo, 1.5)
    assert not logo.is_animating() and logo._calm == 1.0
    assert logo._core.t % CYCLE_S in (pytest.approx(0.0, abs=1e-6), pytest.approx(CYCLE_S))


def test_the_menu_being_open_keeps_it_alive(logo):
    from dudecmd.ui.nova_core import CYCLE_S

    logo.show()
    _run(logo, CYCLE_S + 3)
    logo._set_menu_open(True)
    _run(logo, CYCLE_S * 2)
    assert logo.is_animating() and logo._calm == 0.0
    logo._set_menu_open(False)
    _run(logo, 2.0)
    assert not logo.is_animating()


def test_reduce_motion_is_a_still_picture(logo):
    logo.still["on"] = True
    logo.show()
    assert not logo.is_animating()


def test_the_logo_paints_without_errors_at_fractional_scaling(logo, qapp):
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QImage, QPainter

    logo.resize(90, 68)
    logo.show()
    logo._timer.stop()
    for phase in (0.3, 0.66, 0.71, 0.75, 0.9):  # feeding, collapsing, the nova, rebirth
        logo._core.seek(phase)
        for dpr in (1.0, 1.25, 1.5):
            img = QImage(int(90 * dpr), int(68 * dpr), QImage.Format.Format_ARGB32_Premultiplied)
            img.setDevicePixelRatio(dpr)
            p = QPainter(img)
            logo.render(p, QPoint())
            p.end()
            assert not img.isNull()


def test_the_nova_cycle_has_no_jumps():
    from dudecmd.ui import nova_core as nc

    n = 20000
    for f in (nc.hole_scale, nc.feed_amount):
        prev = f(0.0)
        for i in range(1, n + 1):
            v = f(i / n % 1.0)
            assert abs(v - prev) < 0.03, (f.__name__, i / n)
            prev = v
    assert nc.hole_scale(nc.COLLAPSE_END) == pytest.approx(nc.POINT)
    assert max(nc.hole_scale(i / 1000) for i in range(1000)) >= nc.BIG


def test_a_long_stall_never_jumps_the_motion():
    from dudecmd.ui.nova_core import NovaCore

    core = NovaCore(8, 4)
    core.advance(5.0)  # the app was held up for five seconds
    assert core.t == pytest.approx(0.1)
