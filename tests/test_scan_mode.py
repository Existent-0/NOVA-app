"""A scan counts only while the HUD is in scanning mode: SCN under SCM or NAV, left of
the crosshair. The models read a drawn label when they're there."""

from __future__ import annotations

import os

import numpy as np
import pytest

from dudecmd.ocr import engine, mode, reader
from dudecmd.ocr.engine import Line


class LabelEngine:
    """Finds `words` [(box, text)] and reads each as its text; a box read as digits only
    (the scan value's read) gives `value`."""

    def __init__(self, words, value=("6,340", 0.95)):
        self.words, self.value = words, value
        self.finds = 0

    def find(self, image, max_side=1920):
        self.finds += 1
        return [box for box, _text in self.words]

    def read_lines(self, crops, allowed=None):
        if allowed == mode.LETTERS:
            return [Line(text, 0.99) for _box, text in self.words][: len(crops)]
        if allowed is None:  # the scan value read again, letters allowed
            return [Line(self.value[0], self.value[1]) for _ in crops]
        return [Line(*self.value) for _ in crops]


SCM = ((100, 100, 36, 14), "SCM")
SCN = ((100, 112, 36, 14), "SCN")
GUN = ((100, 112, 36, 14), "GUN")


def test_the_label_is_the_word_under_scm_or_nav():
    picture = np.zeros((300, 400, 3), np.uint8)
    assert mode.find_label(LabelEngine([SCM, SCN]), picture).mode == "SCN"
    assert mode.find_label(LabelEngine([SCM, GUN]), picture).mode == "GUN"
    nav = ((100, 100, 36, 14), "NAV")
    assert mode.find_label(LabelEngine([nav, SCN]), picture).mode == "SCN"
    # SCN alone, or beside SCM, or far under it, isn't the label.
    assert mode.find_label(LabelEngine([SCN]), picture) is None
    beside = ((200, 100, 36, 14), "SCN")
    assert mode.find_label(LabelEngine([SCM, beside]), picture) is None
    far = ((100, 200, 36, 14), "SCN")
    assert mode.find_label(LabelEngine([SCM, far]), picture) is None
    # SCM on top never counts as scanning: only the word under it does.
    under_scn = ((100, 112, 36, 14), "SCM")
    assert mode.find_label(LabelEngine([((100, 100, 36, 14), "SCN"), under_scn]), picture) is None


def _reader(monkeypatch, words, clock):
    picture = np.full((300, 400, 3), (240, 200, 40), np.uint8)
    areas = []

    def grab(hide=(), area=None):
        areas.append(area)
        return picture, (0, 0), (3440, 1440)

    from dudecmd import system

    monkeypatch.setattr(system, "grab_game_window", grab)
    monkeypatch.setattr(reader.time, "monotonic", lambda: clock[0])
    got, gone = [], []
    fake = LabelEngine(words)
    r = reader.ScreenReader(got.append, engine=fake, on_gone=lambda: gone.append(1))
    return r, fake, areas, got, gone


def test_scans_count_only_in_scanning_mode(monkeypatch):
    clock = [100.0]
    words = [SCM, GUN, ((300, 40, 60, 20), "6340")]
    r, fake, areas, got, gone = _reader(monkeypatch, words, clock)
    for _ in range(3):  # in gun mode: the scan value is never even looked for
        r.read_once()
        clock[0] += 1.0
    assert got == [] and reader.SEARCH_AREA not in areas
    fake.words[1] = SCN  # scanning
    for _ in range(2):
        r.read_once()
        clock[0] += 1.0
    assert [s.value for s in got] == [6340]
    fake.words[1] = GUN  # out of scanning mode: no more scans, and the one up fades
    r.read_once()
    assert len(got) == 1
    clock[0] += reader.GONE_AFTER_S
    r.read_once()
    assert gone == [1]


def test_a_missed_label_read_doesnt_end_scanning_mode(monkeypatch):
    """The HUD flickers, or you glance away: scanning mode holds for a few seconds."""
    clock = [100.0]
    r, fake, areas, got, gone = _reader(monkeypatch, [SCM, SCN], clock)
    assert r.scanning_mode(clock[0]) is True
    fake.words = []  # the label isn't found
    clock[0] += reader.MODE_EVERY_S
    assert r.scanning_mode(clock[0]) is True
    clock[0] += reader.MODE_HOLD_S
    assert r.scanning_mode(clock[0]) is False


def test_the_label_is_looked_at_about_once_a_second_and_locked_on(monkeypatch):
    clock = [100.0]
    r, fake, areas, got, gone = _reader(monkeypatch, [SCM, SCN], clock)
    r.scanning_mode(clock[0])
    assert areas[0] == mode.AREA and r.mode_lock is not None
    first = len(areas)  # and a look for the scan angle near the label
    clock[0] += 0.3
    r.scanning_mode(clock[0])
    assert len(areas) == first  # too soon: the last answer stands
    held = r.mode_lock
    clock[0] += reader.MODE_EVERY_S
    r.scanning_mode(clock[0])
    assert areas[first] == held and mode.AREA not in areas[first:]  # just the label's box
    left, top, w, h = held
    assert w < 0.1 and h < 0.15


def test_nothing_is_read_while_the_game_isnt_in_front(monkeypatch):
    from dudecmd import system

    monkeypatch.setattr(system, "grab_game_window", lambda hide=(), area=None: None)
    fake = LabelEngine([SCM, SCN])
    r = reader.ScreenReader(lambda s: None, engine=fake)
    assert r.read_once() is False and fake.finds == 0


def _label_picture():
    """SCM over SCN in the HUD's cyan, drawn on a dark sky, as the game shows it."""
    from pathlib import Path

    from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter

    # The app's own font: the offscreen tests have no system fonts.
    fonts = Path(__file__).resolve().parents[1] / "themes" / "nova" / "fonts"
    family = QFontDatabase.applicationFontFamilies(
        QFontDatabase.addApplicationFont(str(fonts / "Lato-Regular.ttf"))
    )[0]
    img = QImage(640, 360, QImage.Format.Format_RGB888)
    img.fill(QColor("#14232b"))
    p = QPainter(img)
    f = QFont(family)
    f.setPixelSize(15)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("#7ff0ff"))
    p.drawText(220, 150, "SCM")
    p.drawText(220, 168, "SCN")
    p.drawText(400, 220, "R-ALT 726m")
    p.end()
    from dudecmd.ocr.capture import from_qimage

    return from_qimage(img)


@pytest.mark.skipif(not engine.installed(), reason="OCR models not downloaded")
def test_the_models_read_the_mode_label():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    label = mode.find_label(engine.Ocr(), _label_picture())
    assert label is not None and label.mode == "SCN"


def test_the_angle_reads_with_or_without_its_degree_sign():
    for text in ("90", "90°", "90%", "900", "909", "45º", "2", "22o"):
        assert mode.angle_of(text), text
    for text in ("-5", "-5L", "120", "50.", "9", "4,000", "SCN"):
        assert mode.angle_of(text) is None, text
    # Noting where it is takes its degree sign, which the game's "º" mostly reads as 9.
    for text in ("909", "229", "59", "90%", "45º"):
        assert mode.angle_of(text, signed=True), text
    for text in ("90", "22", "2"):
        assert mode.angle_of(text, signed=True) is None, text


class _Reads:
    """An engine that finds these (box, text, score) lines."""

    def __init__(self, lines):
        self.lines = lines

    def find(self, image, max_side=1920):
        return [box for box, _t, _s in self.lines]

    def read_lines(self, crops, allowed=None):
        assert allowed is None  # every character, so "-5" reads as "-5"
        by_size = {(b[2], b[3]): (t, s) for b, t, s in self.lines}
        return [Line(*by_size[c.shape[1], c.shape[0]]) for c in crops]


def test_the_angle_is_noted_by_its_degree_sign_never_the_ladder_or_a_screen():
    picture = np.zeros((200, 300, 3), np.uint8)
    lines = [
        ((10, 10, 20, 12), "-5L", 0.99),  # the pitch ladder
        ((100, 50, 9, 8), "5", 1.0),  # the ladder's "-5" with its minus cut off
        ((200, 150, 20, 14), "22", 1.0),  # a cockpit screen's 0022
        ((60, 60, 30, 14), "909", 0.8),  # the angle: 90º
    ]
    assert mode.find_angle(_Reads(lines), picture) == (60, 60, 30, 14)
    assert mode.find_angle(_Reads(lines[:3]), picture) is None


def test_once_its_spot_is_known_the_angle_is_the_one_there_whichever_it_is():
    picture = np.zeros((200, 300, 3), np.uint8)
    lines = [((60, 60, 16, 14), "5", 0.8), ((150, 60, 30, 14), "45", 1.0)]
    # Changed from 90° to 5°: narrower, about the same center, and the sign needn't read.
    assert mode.find_angle(_Reads(lines), picture, 14, near=(75, 67)) == (60, 60, 16, 14)
    # Nothing near the spot: not there, even with another angle-like number elsewhere.
    assert mode.find_angle(_Reads(lines[1:]), picture, 14, near=(75, 67)) is None
    # The ladder's smaller "5" close by isn't it either.
    ladder = [((70, 52, 9, 8), "5", 1.0)]
    assert mode.find_angle(_Reads(ladder), picture, 14, near=(75, 67)) is None


def _scripted(monkeypatch, clock):
    """A reader whose label and angle are what `hud` says: {"label": "SCN", "GUN" or None,
    "angle": True or False}."""
    from dudecmd import system

    hud = {"label": "SCN", "angle": True}
    picture = np.zeros((100, 100, 3), np.uint8)
    monkeypatch.setattr(
        system, "grab_game_window", lambda hide=(), area=None: (picture, (0, 0), (3440, 1440))
    )
    monkeypatch.setattr(reader.time, "monotonic", lambda: clock[0])

    def label(engine, image, side=1920):
        return mode.Label((20, 20, 40, 40), hud["label"], 20) if hud["label"] else None

    def angle(engine, image, height=None, near=None, side=1920):
        hud["looks"] = hud.get("looks", 0) + 1
        if near is None:
            hud["everywhere"] = hud.get("everywhere", 0) + 1
        return (30, 30, 30, 14) if hud["angle"] else None

    monkeypatch.setattr(mode, "find_label", label)
    monkeypatch.setattr(mode, "find_angle", angle)
    return reader.ScreenReader(lambda s: None, engine=object()), hud


def test_the_angle_keeps_scanning_mode_on_while_the_label_cant_be_read(monkeypatch):
    clock = [100.0]
    r, hud = _scripted(monkeypatch, clock)
    assert r.scanning_mode(clock[0]) and r.angle_lock is not None  # noted with the label
    hud["label"] = None  # a bright sky behind the label
    for _ in range(4):  # for as long as the angle still shows
        clock[0] += reader.MODE_HOLD_S
        assert r.scanning_mode(clock[0])
    hud["angle"] = False  # now neither: scanning mode ends after the hold
    clock[0] += reader.MODE_EVERY_S
    assert r.scanning_mode(clock[0])
    clock[0] += reader.MODE_HOLD_S
    assert r.scanning_mode(clock[0]) is False and r.angle_lock is None
    hud["angle"] = True  # an angle alone never starts it again
    clock[0] += reader.MODE_EVERY_S
    assert r.scanning_mode(clock[0]) is False


def test_another_mode_drops_the_angle_at_once(monkeypatch):
    clock = [100.0]
    r, hud = _scripted(monkeypatch, clock)
    r.scanning_mode(clock[0])
    hud["label"] = "GUN"
    clock[0] += reader.MODE_EVERY_S
    assert r.scanning_mode(clock[0]) is False and r.angle_lock is None
    hud["label"] = None  # the angle in the same spot doesn't bring it back
    clock[0] += reader.MODE_EVERY_S
    assert r.scanning_mode(clock[0]) is False


def test_the_angle_is_followed_while_the_label_reads(monkeypatch):
    clock = [100.0]
    r, hud = _scripted(monkeypatch, clock)
    r.scanning_mode(clock[0])
    for _ in range(3):  # each label read checks the angle too, so its spot stays current
        looks = hud["looks"]
        clock[0] += reader.MODE_EVERY_S
        assert r.scanning_mode(clock[0])
        assert hud["looks"] == looks + 1
    hud["angle"] = False  # lost from its spot: looked for everywhere again, now and then
    before = hud["everywhere"]
    for _ in range(int(reader.ANGLE_EVERY_S)):
        clock[0] += reader.MODE_EVERY_S
        assert r.scanning_mode(clock[0])
    assert hud["everywhere"] == before + 1


def test_the_angle_is_looked_for_everywhere_only_now_and_then(monkeypatch):
    clock = [100.0]
    r, hud = _scripted(monkeypatch, clock)
    hud["angle"] = False  # a HUD without it: the label alone decides
    r.scanning_mode(clock[0])
    assert hud["looks"] == 1
    for _ in range(int(reader.ANGLE_EVERY_S) - 1):
        clock[0] += reader.MODE_EVERY_S
        assert r.scanning_mode(clock[0])
    assert hud["looks"] == 1
    clock[0] += reader.MODE_EVERY_S
    r.scanning_mode(clock[0])
    assert hud["looks"] == 2
