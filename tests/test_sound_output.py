"""Sounds play on their own thread: a device that hangs never holds up the caller."""

import sys
import threading
import time
import types

import numpy as np
import pytest

from dudecmd.feedback import output, player
from dudecmd.feedback.packs import Clip

CLIP = Clip(np.zeros(100, np.float32), 1000)


@pytest.fixture
def device(monkeypatch):
    """A sound device that hangs until `free` is set."""
    d = types.SimpleNamespace(played=[], started=threading.Event(), free=threading.Event())

    def play(samples, rate, device=None):
        d.played.append(len(samples))
        d.started.set()
        d.free.wait(5)

    monkeypatch.setitem(sys.modules, "sounddevice", types.SimpleNamespace(play=play))
    d.out = output.Output()
    monkeypatch.setattr(player, "OUTPUT", d.out)
    yield d
    d.free.set()
    assert d.out.wait()


def test_a_hung_device_doesnt_freeze_the_caller(device):
    p = player.FeedbackPlayer(player.FeedbackSettings(None))
    p._play_clip(CLIP, "repeat")
    assert device.started.wait(5)  # the device is hung now
    t = time.monotonic()
    p._play_clip(CLIP, "arrived")
    assert time.monotonic() - t < 1.0


def test_only_the_newest_waiting_sound_plays(device):
    device.out.play(np.zeros(1), 1000, "first")
    assert device.started.wait(5)
    device.out.play(np.zeros(2), 1000, "second")
    device.out.play(np.zeros(3), 1000, "third")
    device.free.set()
    assert device.out.wait()
    assert device.played == [1, 3]


def test_a_sound_that_waited_too_long_is_left_out(device, monkeypatch):
    monkeypatch.setattr(output, "LATE_S", 0.05)
    device.out.play(np.zeros(1), 1000, "first")
    assert device.started.wait(5)
    device.out.play(np.zeros(2), 1000, "old news")
    time.sleep(0.2)
    device.free.set()
    assert device.out.wait()
    device.out.play(np.zeros(3), 1000, "new")
    assert device.out.wait()
    assert device.played == [1, 3]


def test_a_device_that_fails_doesnt_stop_later_sounds(monkeypatch):
    played = []

    def play(samples, rate, device=None):
        played.append(len(samples))
        if len(played) == 1:
            raise RuntimeError("Unanticipated host error")

    monkeypatch.setitem(sys.modules, "sounddevice", types.SimpleNamespace(play=play))
    out = output.Output()
    for n in (1, 2):
        out.play(np.zeros(n), 1000, "x")
        assert out.wait()
    assert played == [1, 2]
