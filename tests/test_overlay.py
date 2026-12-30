"""On-screen overlay: what it shows, click-through, arranging and resizing."""

from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from test_ui import qapp, service  # noqa: F401
from test_voice import index  # noqa: F401

from dudecmd.pipeline import LogEntry
from dudecmd.ui.overlay import FAIL, MIN_H, MIN_W, MISS, OK, Overlay, describe, resize_rect


def _e(heard, *, ok=False, accepted=False, kind="execute", outcome="", dry=False):
    return LogEntry(
        "12:00:00",
        heard,
        "Landing Gear",
        95.0,
        "-",
        300.0,
        outcome,
        kind=kind,
        ok=ok,
        accepted=accepted,
        dry=dry,
    )


def test_results_are_described():
    assert describe(_e("landing gear", ok=True, accepted=True)) == (OK, "Ran")
    assert describe(_e("landing gear", ok=True, accepted=True, dry=True))[0] == OK
    assert describe(_e("mumble", kind="reject")) == (MISS, "Didn't catch that")
    assert describe(_e("", kind="reject")) == (MISS, "No words heard")
    assert describe(_e("lights", accepted=True, kind="unavailable"))[0] == FAIL
    # Open Mic noise never pops the overlay up.
    assert describe(_e("chatter", kind="reject", outcome="Open Mic: reject")) is None


def test_resizing_from_every_side_keeps_a_minimum():
    g = QRect(100, 100, 400, 100)
    assert resize_rect(g, "", 10, 20) == QRect(110, 120, 400, 100)
    assert resize_rect(g, "r", 50, 0).width() == 450
    assert resize_rect(g, "l", 50, 0).left() == 150
    assert resize_rect(g, "b", 0, 30).height() == 130
    tl = resize_rect(g, "tl", -20, -10)
    assert (tl.left(), tl.top(), tl.right(), tl.bottom()) == (80, 90, g.right(), g.bottom())
    tiny = resize_rect(g, "br", -1000, -1000)
    assert tiny.width() == MIN_W and tiny.height() == MIN_H


def test_overlay_shows_listening_then_result_and_stays_click_through(service, qapp):  # noqa: F811
    service.config["overlay"]["enabled"] = True
    o = Overlay(service)
    assert o.windowFlags() & Qt.WindowType.WindowTransparentForInput
    assert o.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    o.set_state("Listening")
    assert o.isVisible() and o.status == "listening"
    o.show_entry(_e("landing gear", ok=True, accepted=True))
    assert o.status == OK and o.heard == "landing gear" and o.linger.isActive()
    o.grab()  # paints without errors
    o._hide_now()
    assert not o.isVisible()
    # Off: nothing shows.
    service.config["overlay"]["enabled"] = False
    o.set_state("Listening")
    assert not o.isVisible()
    o.close()


def test_the_assistant_has_a_name_on_its_replies(service, qapp):  # noqa: F811
    from dudecmd.ui.overlay import NAME_MAX

    cfg = service.config["overlay"]
    cfg["enabled"] = True
    o = Overlay(service)
    assert o.speaker == "NOVA"
    named = o._card_height(1)
    cfg["name"] = "  C-H4L  "
    assert o.speaker == "C-H4L" and o._card_height(1) == named
    o.show_entry(_e("landing gear", ok=True, accepted=True))
    o.grab()
    cfg["name"] = "x" * 80
    assert len(o.speaker) == NAME_MAX
    cfg["name"] = ""  # no name: no empty line in its place
    assert o.speaker == "" and o._card_height(1) < named
    o.grab()
    o.close()


def test_arranging_takes_the_mouse_and_saves_the_box(service, qapp):  # noqa: F811
    service.config["overlay"]["enabled"] = True
    saved = []
    o = Overlay(service, save=lambda: saved.append(True))
    o.arrange()
    assert o.arranging and not (o.windowFlags() & Qt.WindowType.WindowTransparentForInput)
    assert o.bar is not None and o.bar.isVisible()
    o.bar.size.setValue(22)
    assert service.config["overlay"]["font_size"] == 22
    o.setGeometry(QRect(200, 150, 500, 140))
    o.grab()
    o.end_arrange()
    assert service.config["overlay"]["geometry"] == [200, 150, 500, 140]
    assert saved and not o.arranging and not o.isVisible()
    assert o.windowFlags() & Qt.WindowType.WindowTransparentForInput
    o.bar.close()
    o.close()


def test_each_overlay_has_a_header_and_a_body_size(service, qapp):  # noqa: F811
    """The Arrange bar sets both text sizes of whichever box it's arranging. Custom
    Messages and Mining Signatures start from their one old size until changed."""
    service.config["overlay"]["enabled"] = True
    o = Overlay(service, save=lambda: None)
    o.arrange()
    o.bar.size.setValue(20)
    o.bar.body_size.setValue(15)
    assert (service.config["overlay"]["font_size"], service.config["overlay"]["body_size"]) == (
        20,
        15,
    )
    assert o.text_sizes() == (20, 15)
    o.end_arrange()
    o.bar.close()
    o.close()
    for key, old in (("message_overlay", (14, 22)), ("scan_overlay", (14, 8))):
        box = Overlay(service, save=lambda: None, key=key)
        assert box.text_sizes() == old  # from font_size, as before
        box.arrange()
        assert (box.bar.size.value(), box.bar.body_size.value()) == old
        box.bar.size.setValue(30)
        box.bar.body_size.setValue(11)
        assert service.config[key]["head_size"] == 30 and service.config[key]["body_size"] == 11
        assert box.text_sizes() == (30, 11)
        box.grab()  # draws with them
        box.end_arrange()
        box.bar.close()
        box.close()


def _up(service):  # noqa: F811
    service.config["overlay"]["enabled"] = True
    o = Overlay(service)
    o.set_state("Listening")
    assert o.isVisible()
    return o


def _leaving(o) -> bool:
    return not o.isVisible() or o.linger.isActive()


def test_muting_while_talking_takes_the_overlay_down(service, qapp):  # noqa: F811
    """Mute while the key is down: the recording is dropped, so no result ever comes."""
    from types import SimpleNamespace

    from dudecmd.speech.capture import ClipBuffer

    buf = ClipBuffer()
    service.mic = SimpleNamespace(buffer=buf, opened_name="")
    o = _up(service)
    service.pipeline.on_state = o.set_state
    buf.start()
    service.set_muted(True)
    assert not buf.recording and _leaving(o)
    service.set_muted(False)
    service.mic = None
    o.close()


def test_a_tap_that_doesnt_wake_it_takes_the_overlay_down(service, qapp, monkeypatch):  # noqa: F811
    """Voice Activated: a tap skips the wake phrase, but not while another app is in front."""
    import time
    from types import SimpleNamespace

    from dudecmd.speech.capture import ClipBuffer

    buf = ClipBuffer()
    service.mic = SimpleNamespace(buffer=buf, opened_name="")
    service._detector = object()
    service.pipeline.wake_phrases = ["nova"]
    monkeypatch.setattr(service, "_open_mic_may_listen", lambda: False)
    o = _up(service)
    service.pipeline.on_state = o.set_state
    buf.start()
    service._ptt_down_at = time.perf_counter()
    assert service._wake_tap() and _leaving(o)
    service.mic = service._detector = None
    o.close()


def test_a_command_that_fails_with_an_error_still_ends(service, qapp, monkeypatch):  # noqa: F811
    from dudecmd.matching.matcher import MatchResult
    from dudecmd.pipeline import EXECUTE, Decision, Job

    p = service.pipeline
    states = []
    monkeypatch.setattr(p, "on_state", states.append)
    monkeypatch.setattr(p, "_run_decision", lambda *a: 1 / 0)
    d = Decision(EXECUTE, MatchResult("gear", "x", True, "x", None, 100.0))
    p.run_job(Job(d, 0.0))
    assert states == ["Idle"] and not p._running
    assert not p.activity.entries[-1].ok


def test_a_missed_signal_never_leaves_the_overlay_up(service, qapp, monkeypatch):  # noqa: F811
    from dudecmd.ui import overlay

    clock = [100.0]
    monkeypatch.setattr(overlay.time, "monotonic", lambda: clock[0])
    o = _up(service)
    assert o.leaving.isActive()
    monkeypatch.setattr(type(service), "listening", True)
    clock[0] += 5
    o._check_leaving()
    assert not o.linger.isActive()  # still talking: it stays
    monkeypatch.setattr(type(service), "listening", False)
    o._check_leaving()
    assert o.linger.isActive()
    o.set_state("Listening")
    o.set_state("Processing")
    o._check_leaving()
    assert not o.linger.isActive()  # working on it
    clock[0] += overlay.WORKING_MAX_S
    o._check_leaving()
    assert o.linger.isActive()
    o.show_entry(_e("landing gear", ok=True, accepted=True))
    o.linger.stop()  # a result whose timer was lost
    o._check_leaving()
    assert o.linger.isActive()
    o._hide_now()
    assert not o.leaving.isActive()
    o.close()


def test_a_full_clip_isnt_listening(service):  # noqa: F811
    """Push-to-talk's release was never seen: after a full clip, nothing more is heard."""
    import time
    from types import SimpleNamespace

    from dudecmd.speech.capture import MAX_CLIP_S, ClipBuffer

    buf = ClipBuffer()
    service.mic = SimpleNamespace(buffer=buf, opened_name="")
    assert not service.listening
    buf.start()
    service._ptt_down_at = time.perf_counter()
    assert service.listening
    service._ptt_down_at -= MAX_CLIP_S
    assert not service.listening
    service.mic = None
