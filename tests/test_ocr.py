"""The OCR pieces that don't need the models, and one read with them when they're there
(python tools/fetch_models.py ocr)."""

from __future__ import annotations

import os

import numpy as np
import pytest

from dudecmd.ocr import engine
from dudecmd.ocr.engine import Line, best_match, boxes_from_map, components, ctc_decode


@pytest.fixture
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_the_character_list_reads_quoted_yaml(tmp_path):
    yml = tmp_path / "inference.yml"
    yml.write_text(
        "PostProcess:\n  name: CTCLabelDecode\n  character_dict:\n"
        "  - '0'\n  - A\n  - ''''\n  - \\\n  - '#'\n  - \"\\u00e9\"\n  - ©\n"
        "Other: 1\n",
        encoding="utf-8",
    )
    # A blank first and a space last, as PaddleOCR's decoder adds them.
    assert engine.read_charset(yml) == ["", "0", "A", "'", "\\", "#", "é", "©", " "]


def test_decoding_merges_repeats_and_drops_blanks():
    charset = ["", "A", "B", "1", " "]
    steps = [1, 1, 0, 1, 2, 2, 0, 4, 3]  # A A _ A B B _ space 1
    probs = np.full((len(steps), len(charset)), 0.01, np.float32)
    for t, i in enumerate(steps):
        probs[t, i] = 0.9
    text, score = ctc_decode(probs, charset)
    assert text == "AAB 1" and score == pytest.approx(0.9)
    # Only digits allowed: the letters' steps fall to the next likeliest, here blank.
    keep = np.array([True, False, False, True, False])
    assert ctc_decode(probs, charset, keep)[0] == "1"


def test_patches_join_when_they_touch_even_corner_on():
    mask = np.zeros((10, 12), bool)
    mask[1:3, 1:5] = True  # one patch
    mask[3, 5] = True  # touches it corner-on: same patch
    mask[6:9, 7:11] = True  # another
    mask[0, 11] = True  # a lone pixel
    got = sorted(components(mask))
    assert got == [(0, 11, 1, 12), (1, 1, 4, 6), (6, 7, 9, 11)]


def test_a_u_shaped_patch_is_one_patch():
    mask = np.zeros((6, 7), bool)
    mask[0:5, 1] = mask[0:5, 5] = True
    mask[4, 1:6] = True
    assert components(mask) == [(0, 1, 5, 6)]


def test_boxes_grow_from_the_middle_of_the_line_and_scale_back():
    prob = np.zeros((64, 128), np.float32)  # the finder's map, at half size
    prob[20:28, 30:90] = 0.95  # the middle of a line of text
    prob[50:52, 5:7] = 0.95  # a speck too small to be text
    prob[40:46, 100:120] = 0.4  # sure enough to be a patch, not enough to keep
    boxes = boxes_from_map(prob, 256, 128)
    assert len(boxes) == 1
    x, y, w, h = boxes[0]
    assert x < 60 and y < 40 and x + w > 180 and y + h > 56  # covers the line, grown
    assert 0 <= x and 0 <= y and x + w <= 256 and y + h <= 128


def test_resize_keeps_flat_colors_and_sizes():
    img = np.full((40, 100, 3), (10, 120, 250), np.uint8)
    for w, h in ((50, 20), (300, 48), (7, 3)):
        out = engine.resize(img, w, h)
        assert out.shape == (h, w, 3)
        assert (out == img[0, 0]).all()


def test_matching_ignores_case_and_spacing_and_takes_part_of_a_line():
    lines = [
        Line("ACCEPT CONTRACT", 0.9, (10, 10, 100, 20)),
        Line("Request  Landing", 0.9, (10, 50, 120, 20)),
        Line("4,370", 0.99, (10, 90, 40, 20)),
    ]
    assert best_match(lines, "request landing").box[1] == 50
    assert best_match(lines, "accept").text == "ACCEPT CONTRACT"
    assert best_match(lines, "quantum travel") is None
    assert lines[1].center == (70, 60)


def test_pictures_go_through_qt_and_back(qapp, tmp_path):
    from dudecmd.ocr import capture

    img = np.zeros((5, 7, 3), np.uint8)
    img[1, 2] = (255, 10, 20)
    capture.save(img, tmp_path / "a.png")
    back = capture.load(tmp_path / "a.png")
    assert back.shape == (5, 7, 3) and (back == img).all()


def _render(text: str, px: int = 16):
    from pathlib import Path

    from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QImage, QPainter

    from dudecmd.ocr.capture import from_qimage

    # The app's own font: the offscreen tests have no system fonts.
    fonts = Path(__file__).resolve().parents[1] / "themes" / "nova" / "fonts"
    family = QFontDatabase.applicationFontFamilies(
        QFontDatabase.addApplicationFont(str(fonts / "Lato-Regular.ttf"))
    )[0]
    f = QFont(family)
    f.setPixelSize(px)
    m = QFontMetrics(f)
    img = QImage(m.horizontalAdvance(text) + 16, m.height() + 12, QImage.Format.Format_RGB888)
    img.fill(QColor("#101826"))
    p = QPainter(img)
    p.setFont(f)
    p.setPen(QColor("#E6F7FF"))
    p.drawText(8, 6 + m.ascent(), text)
    p.end()
    return from_qimage(img)


@pytest.mark.skipif(not engine.installed(), reason="OCR models not downloaded")
def test_the_models_read_and_find_text(qapp):
    ocr = engine.Ocr()
    assert ocr.read_line(_render("Request Landing")).text == "Request Landing"
    assert ocr.read_line(_render("4,370"), engine.NUMBERS).text == "4,370"
    # On a bigger picture the finder says where the line is.
    screen = np.full((240, 640, 3), 16, np.uint8)
    label = _render("QUANTUM TRAVEL", 20)
    h, w = label.shape[:2]
    screen[150 : 150 + h, 300 : 300 + w] = label
    hit = best_match(ocr.read(screen), "quantum travel")
    assert hit is not None
    cx, cy = hit.center
    assert 300 <= cx <= 300 + w and 150 <= cy <= 150 + h


# -- mining scan signatures ----------------------------------------------------------------


def test_a_scan_value_names_the_ore_and_how_many_rocks():
    from dudecmd.ocr.signatures import identify

    assert [m.text for m in identify(6340)] == ["Quantainium × 2"]
    assert [m.text for m in identify(4300)] == ["Ice × 1"]
    # Quantainium is Legendary: never more than 2 rocks, so 3 of them isn't a scan.
    assert identify(3170 * 3) == []
    assert identify(3171) == []  # a misread digit lands nowhere


def test_round_values_are_debris_up_to_20000_and_everything_past_it():
    from dudecmd.ocr.signatures import identify

    assert [m.text for m in identify(12000)] == ["Debris × 6"]
    assert [m.text for m in identify(20000)] == ["Debris × 10"]
    assert [m.text for m in identify(9000)] == ["FPS Mineable × 3"]  # not Debris: as is
    assert [m.text for m in identify(24000)] == [
        "Debris × 12",
        "ROC Mineable × 6",
        "FPS Mineable × 8",
    ]


def test_ship_ores_never_share_a_value():
    from dudecmd.ocr.signatures import ORES, TABLE

    ship = {name for name, _v, _r in ORES}
    for value, matches in TABLE.items():
        ours = [m for m in matches if m.name in ship]
        assert len(ours) <= 1, (value, ours)


def test_numbers_come_out_of_a_line_however_they_are_written():
    from dudecmd.ocr.signatures import numbers_in

    assert numbers_in("RS 6,340") == [6340]
    assert numbers_in("6340  6 340") == [6340, 6340]
    assert numbers_in("12.35%") == [] and numbers_in("145.21") == []
    assert numbers_in("1,245,300") == []  # part of a bigger number isn't a scan


# -- the screen reader ---------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _scanning_mode(monkeypatch):
    """These tests are about the scan value: the HUD is in scanning mode throughout.
    test_scan_mode.py tests the mode label."""
    from dudecmd.ocr import reader

    monkeypatch.setattr(reader.ScreenReader, "scanning_mode", lambda self, now: True)


class FakeEngine:
    """Finds `boxes` and reads `texts` (digits allowed only). Read again with letters
    allowed, a line reads as `words` (the same as `texts` when not given)."""

    def __init__(self, boxes, texts, words=None):
        self.boxes, self.texts, self.words = boxes, texts, words
        self.finds = 0
        self._crops = []

    def find(self, image, max_side=1920):
        self.finds += 1
        return self.boxes

    def read_lines(self, crops, allowed=None):
        if allowed is not None:  # the digits-only read of every line
            self.allowed = allowed
            self._crops = list(crops)
            return [Line(t, s) for t, s in self.texts[: len(crops)]]
        words = self.words or self.texts
        out = []
        for crop in crops:  # letters allowed: only the lines left over
            i = next(i for i, c in enumerate(self._crops) if c is crop)
            out.append(Line(*words[i]))
        return out


def _hud(h: int, w: int):
    """A picture of the game where every line of text is the scan's yellow (RGB)."""
    return np.full((h, w, 3), (240, 200, 40), np.uint8)


def test_the_reader_reads_nothing_unless_the_game_is_in_front(monkeypatch):
    from dudecmd import system
    from dudecmd.ocr.reader import ScreenReader

    got, hidden = [], []
    fake = FakeEngine([(10, 10, 60, 20)], [("6,340", 0.95)])
    r = ScreenReader(got.append, hide=lambda: (7, 8), engine=fake)

    def grab(hide=(), area=None):
        hidden.append(hide)
        return None  # the game isn't the active window

    monkeypatch.setattr(system, "grab_game_window", grab)
    assert r.read_once() is False and fake.finds == 0 and not got
    assert hidden == [(7, 8)]  # the overlays are always painted over


def test_the_reader_finds_scan_values_and_skips_sentences(monkeypatch):
    from dudecmd import system
    from dudecmd.ocr import reader
    from dudecmd.ocr.engine import NUMBERS

    picture = _hud(100, 400)
    monkeypatch.setattr(
        system, "grab_game_window", lambda hide=(), area=None: (picture, (0, 0), (400, 200))
    )
    got, gone = [], []
    boxes = [(10, 10, 60, 20), (10, 40, 380, 20)]  # a value, and a long line of text
    fake = FakeEngine(boxes, [("6,340", 0.95), ("4,300", 0.95)])
    r = reader.ScreenReader(got.append, engine=fake, on_gone=lambda: gone.append(1))
    assert r.read_once() is True
    assert fake.allowed == NUMBERS
    assert got == []  # read once: not shown until it's read again
    r.read_once()
    assert [s.value for s in got] == [6340]  # the sentence is skipped
    r.read_once()  # still there: sent again, which keeps Mining Signatures up
    assert len(got) == 2 and not gone
    fake.texts = [("6,340", 0.3)]  # unsure reads don't count
    r.read_once()
    assert len(got) == 2 and not gone  # one miss: the HUD flickers, it's still there
    r._seen -= reader.GONE_AFTER_S  # but nothing for a while
    r.read_once()
    assert gone == [1]  # gone: said once, so the box can fade
    r.read_once()
    assert gone == [1]


def test_one_misread_doesnt_swap_the_value(monkeypatch):
    """A different value takes over only once it's read twice in a row."""
    from dudecmd import system
    from dudecmd.ocr import reader

    picture = _hud(100, 400)
    monkeypatch.setattr(
        system, "grab_game_window", lambda hide=(), area=None: (picture, (0, 0), (400, 200))
    )
    got = []
    fake = FakeEngine([(10, 10, 60, 20)], [("6,340", 0.95)])
    r = reader.ScreenReader(got.append, engine=fake)
    r.read_once()
    r.read_once()  # read twice: shown
    fake.texts = [("7,080", 0.95)]  # misread once (or the start of a new scan)
    r.read_once()
    fake.texts = [("6,340", 0.95)]
    r.read_once()
    assert [s.value for s in got] == [6340, 6340, 6340]
    fake.texts = [("7,080", 0.95)]
    r.read_once()
    r.read_once()  # twice in a row: it's real
    assert [s.value for s in got[-2:]] == [6340, 7080]


def test_the_reader_passes_one_scan_the_biggest_number_on_screen(monkeypatch):
    from dudecmd import system
    from dudecmd.ocr import reader

    picture = _hud(400, 400)
    monkeypatch.setattr(
        system, "grab_game_window", lambda hide=(), area=None: (picture, (0, 0), (400, 400))
    )
    got = []
    boxes = [(10, 10, 60, 14), (10, 150, 90, 32), (10, 300, 60, 14)]  # the middle one is big
    texts = [("4,300", 0.99), ("12,000", 0.9), ("123", 0.99)]
    r = reader.ScreenReader(got.append, engine=FakeEngine(boxes, texts))
    r.read_once()
    r.read_once()
    assert [s.value for s in got] == [12000]
    assert [m.text for m in got[0].matches][0] == "Debris × 6"


def test_yellow_text_wins_but_any_color_can_be_a_scan(monkeypatch):
    """The readout's color depends on the ship: yellow wins a tie, but a white value
    alone still counts."""
    from dudecmd import system
    from dudecmd.ocr import reader

    picture = np.zeros((300, 400, 3), np.uint8)
    picture[10:24, 10:70] = (240, 200, 40)  # yellow letters (RGB)
    picture[200:232, 10:100] = (235, 235, 235)  # bigger, but white
    monkeypatch.setattr(
        system, "grab_game_window", lambda hide=(), area=None: (picture, (0, 0), (400, 300))
    )
    got = []
    boxes = [(10, 10, 60, 14), (10, 200, 90, 32)]
    fake = FakeEngine(boxes, [("6,340", 0.9), ("4,300", 0.99)])
    r = reader.ScreenReader(got.append, engine=fake)
    r.read_once()
    r.read_once()
    assert [s.value for s in got] == [6340]
    fake.boxes, fake.texts = [(10, 200, 90, 32)], [("4,300", 0.99)]  # only the white one
    got.clear()
    r2 = reader.ScreenReader(got.append, engine=fake)
    for _ in range(2):
        r2.read_once()
    assert [x.value for x in got] == [4300]  # white, alone: still a scan


def test_the_reader_searches_the_top_middle_then_locks_on(monkeypatch):
    from dudecmd import system
    from dudecmd.ocr import reader

    areas = []
    picture = _hud(400, 700)

    def grab(hide=(), area=None):
        areas.append(area)
        return picture, (0, 0), (3440, 1440)

    monkeypatch.setattr(system, "grab_game_window", grab)
    # The fake finds the value at the same spot in every picture, the lock's included.
    monkeypatch.setattr(reader, "CONFIRM_PX", 10**6)
    fake = FakeEngine([(500, 300, 80, 24)], [("6,340", 0.95)])
    r = reader.ScreenReader(lambda s: None, engine=fake)
    r.read_once()
    assert areas[0] == reader.SEARCH_AREA  # the middle of the top half first
    left, top, w, h = r.lock
    # A small box around the value, which sat 500 px in from where the search area starts.
    assert left < (0.30 * 3440 + 500) / 3440 < left + w and w < 0.2 and h < 0.15
    first = r.lock
    r.read_once()
    assert areas[1] == first
    held = r.lock
    fake.texts = [("", 0.0)]  # not in the box: the same pass searches the whole area
    r.read_once()
    assert areas[2:4] == [held, reader.SEARCH_AREA]
    r.read_once()
    assert areas[4] == r.lock
    r._seen = 0.0  # nothing for a long while: let go
    r.read_once()
    assert r.lock is None
    r.read_once()
    assert areas[-1] == reader.SEARCH_AREA


def test_the_reader_says_so_when_its_models_are_missing(monkeypatch):
    from dudecmd.ocr import engine, reader

    monkeypatch.setattr(engine, "installed", lambda root=None: False)
    problems = []
    r = reader.ScreenReader(lambda s: None, on_problem=problems.append)
    assert r.start() is False and not r.running
    assert problems == [reader.MISSING]


def test_ocr_is_always_on_and_the_scan_reader_follows_its_switch(tmp_path, monkeypatch):
    from dudecmd import system
    from dudecmd.ocr import reader
    from dudecmd.store.config import DEFAULTS

    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    assert DEFAULTS["screen"] == {"enabled": True, "scan": True}
    started = []
    monkeypatch.setattr(reader.ScreenReader, "start", lambda self: started.append(self) or True)
    monkeypatch.setattr(reader.ScreenReader, "stop", lambda self: started.remove(self))
    monkeypatch.setattr(system, "screen_capture_available", lambda: True)
    from dudecmd.service import VoiceService
    from dudecmd.store.config import load_config

    config = load_config()
    assert config["screen"]["enabled"]  # always on, whatever was saved
    s = VoiceService(config)
    s.config["screen"] = {"enabled": True, "scan": False}  # nothing uses it yet
    s.apply_screen()
    assert s.screen is None
    s.config["screen"] = {"enabled": False, "scan": True}  # the main switch rules
    s.apply_screen()
    assert s.screen is None
    s.config["screen"] = {"enabled": True, "scan": True}
    s.apply_screen()
    assert s.screen is not None and started == [s.screen]
    s.config["screen"]["enabled"] = False  # turned off: it stops
    s.apply_screen()
    assert s.screen is None and not started


# -- Scan Results and Settings › Screen Reading --------------------------------------------


def test_mining_signatures_is_one_strip_with_the_value_underneath(qapp):
    from dudecmd.ocr.signatures import Scan, identify
    from dudecmd.ui.overlay import PALETTE, _Strip

    def strip(value, width=2000):
        return _Strip(Scan(value, tuple(identify(value))), "Segoe UI", 14, 8, width)

    one = strip(6340)
    assert [[m.text for m, _w in line] for line in one.lines] == [["Quantainium × 2"]]
    assert one.value == "6,340"
    assert one.edge.name().upper() == PALETTE["warning"].upper()  # Legendary's color
    # A value that could be several things puts them on one line, gray at the edge.
    many = strip(24000)
    assert [[m.name for m, _w in line] for line in many.lines] == [
        ["Debris", "ROC Mineable", "FPS Mineable"]
    ]
    assert many.edge.name().upper() == PALETTE["muted"].upper()
    assert many.height == one.height  # still one line tall
    # Too narrow for them all: they wrap whole, and it grows a line.
    narrow = strip(24000, many.width - 10)
    assert len(narrow.lines) == 2 and narrow.height > many.height


def test_a_name_that_fits_is_never_cut(qapp, monkeypatch):
    """On a scaled screen a name's true width is a hair over its rounded one, and Qt cut
    "Ice" to "I…" in exactly its own room. Only a piece too wide for the box is cut."""
    from PySide6.QtGui import QColor, QFontMetricsF, QImage, QPainter

    from dudecmd.ocr.signatures import Scan, identify
    from dudecmd.ui.overlay import _Strip

    cut = []
    real = QFontMetricsF.elidedText

    def elided(fm, text, mode, width, *a):
        cut.append(text)
        return real(fm, text, mode, width, *a)

    monkeypatch.setattr(QFontMetricsF, "elidedText", elided)
    scan = Scan(25800, tuple(identify(25800)))  # Ice × 6

    def draw(width):
        strip = _Strip(scan, "Segoe UI", 18, 8, width)
        img = QImage(600, 100, QImage.Format.Format_ARGB32)
        p = QPainter(img)
        strip.draw(p, 0, 0, QColor("white"))
        p.end()
        return strip

    fits = draw(2000)
    assert not fits.squeezed and cut == []
    tight = draw(fits.width)  # exactly its own width still fits
    assert not tight.squeezed and cut == []
    squeezed = draw(fits.width - 12)
    assert squeezed.squeezed and cut == ["Ice"]


def test_mining_signatures_fits_what_it_shows(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    from dudecmd.ocr.signatures import Scan, identify
    from dudecmd.store.config import load_config
    from dudecmd.ui.overlay import Overlay

    class Svc:
        config = load_config()
        muted = False

    # Wide enough that one short line leaves room, whatever the fonts measure.
    Svc.config["scan_overlay"]["geometry"] = [99, 240, 700, 72]
    box = Overlay(Svc(), key="scan_overlay")
    saved = box.saved_geometry()
    box.show_scan(Scan(6340, tuple(identify(6340))))
    qapp.processEvents()
    short = box.geometry()
    assert short.width() < saved.width() and short.height() < 64  # hugs one short line
    assert abs(short.center().x() - saved.center().x()) <= 1  # mid-screen: stays centred
    box.show_scan(Scan(24000, tuple(identify(24000))))
    qapp.processEvents()
    assert short.width() < box.width() <= saved.width()
    box.resize(300, 200)  # pulled out of shape: it fits itself again
    qapp.processEvents()
    assert box.height() < 200
    # Rescaled narrower on the way to its screen: it widens rather than cut a name to "I…".
    from PySide6.QtCore import QRect

    from dudecmd.ui.overlay import STRIP_PAD

    box.setGeometry(QRect(box.x(), box.y(), 90, box.height()))
    for _ in range(3):
        box.grab()
        qapp.processEvents()
    assert not box._strip(box.width() + 2 - STRIP_PAD).squeezed
    box.close()


def test_the_scan_overlay_shows_results_and_its_own_place(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    from dudecmd.ocr.signatures import Scan, identify
    from dudecmd.store.config import load_config
    from dudecmd.ui.overlay import SCAN, SCAN_H, SCAN_HOLD_S, SCAN_LINGER_S, Overlay

    class Svc:
        config = load_config()
        muted = False

    main = Overlay(Svc())
    box = Overlay(Svc(), key="scan_overlay")
    assert box.saved_geometry().height() == SCAN_H
    # On the right, clear of the middle of the screen where the game shows scans.
    assert box.saved_geometry().left() > main.saved_geometry().left()
    box.show_scan(Scan(24000, tuple(identify(24000))))
    assert box.isVisible() and box.status == SCAN
    box.grab()  # draws without trouble
    box.show_entry(object())  # a voice result never lands here
    assert box.status == SCAN
    # Sent again each second while the scan is on screen: it stays up however long that
    # is (a missed read or a slow pass doesn't take it down), and fades SCAN_LINGER_S
    # after the reader says it's gone.
    box.linger.stop()
    box.show_scan(Scan(24000, tuple(identify(24000))))
    assert box.linger.isActive() and box.linger.interval() == SCAN_HOLD_S * 1000
    box.show_scan(None)
    assert box.linger.isActive() and box.linger.interval() == SCAN_LINGER_S * 1000
    box.show_scan(Scan(24000, tuple(identify(24000))))  # back after a flicker: stays
    assert box.linger.interval() == SCAN_HOLD_S * 1000 and box.isVisible()
    box.clear()
    assert not box.isVisible()
    main.close()
    box.close()


def test_settings_has_no_ocr_switch_and_lists_mining_signatures(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    from dudecmd import system
    from dudecmd.service import VoiceService
    from dudecmd.store.config import load_config
    from dudecmd.ui.settings import SettingsDialog

    monkeypatch.setattr(system, "screen_capture_available", lambda: True)
    s = VoiceService(load_config())
    d = SettingsDialog(s, start_page="Optical Character Recognition")  # an old name
    assert d.nav.currentRow() == d.pages["Overlays"]
    assert "scr_enabled" not in d.__dict__ and d.scr_scan.isChecked()  # on to start with
    d.scr_scan.setChecked(False)
    assert d.result_config()["screen"] == {"enabled": True, "scan": False}
    d.reject()


def test_big_roc_clusters_are_recognised():
    """A ROC gem cluster can be 18 deposits or more: 72,000 is ROC Mineable × 18. Above
    Debris and FPS Mineable's most, ROC is the only thing it can be."""
    from dudecmd.ocr import signatures

    assert [m.text for m in signatures.identify(72_000)] == ["ROC Mineable × 18"]
    assert [m.text for m in signatures.identify(96_000)] == ["ROC Mineable × 24"]
    assert signatures.numbers_in("96,000") == [96_000]
    assert signatures.identify(100_000) == []


def _moving_reader(monkeypatch, at):
    """A reader whose one value sits at at[0] (x, y in the grabbed picture)."""
    from dudecmd import system
    from dudecmd.ocr import reader

    areas = []
    picture = _hud(400, 700)

    def grab(hide=(), area=None):
        areas.append(area)
        return picture, (0, 0), (3440, 1440)

    monkeypatch.setattr(system, "grab_game_window", grab)
    monkeypatch.setattr(reader, "CONFIRM_PX", 10**6)  # the same spot in every picture

    class Moving(FakeEngine):
        def find(self, image, side=1920):
            self.finds += 1
            return [(at[0][0], at[0][1], 80, 24)]

    fake = Moving([], [("6,340", 0.95)])
    got = []
    return reader.ScreenReader(got.append, engine=fake), fake, areas, got


def test_the_lock_leads_a_value_that_moves(monkeypatch):
    """Flying fast, the value slides across the screen: the box moves ahead of it and
    grows with the speed, so the next pass still has it."""
    from dudecmd.ocr import reader

    at = [(500, 300)]
    r, fake, areas, got = _moving_reader(monkeypatch, at)
    clock = [100.0]
    monkeypatch.setattr(reader.time, "monotonic", lambda: clock[0])
    r.read_once()
    still = r.lock
    clock[0] += 0.33
    at[0] = (400, 300)  # in the lock's picture: well right of where it was
    r.read_once()
    moved = r.lock
    assert moved[0] > still[0]  # led to the right
    assert moved[2] > still[2]  # and wider, for the speed
    assert r._velocity[0] > 0


def test_a_less_sure_read_of_the_value_showing_still_counts(monkeypatch):
    """Blurred, the read is less sure. If it's the very number already up, it counts; a
    different number needs a sure read."""
    from dudecmd.ocr import reader

    at = [(500, 300)]
    r, fake, areas, got = _moving_reader(monkeypatch, at)
    r.read_once()
    r.read_once()  # read twice: shown
    fake.texts = [("6,340", reader.SURE_KNOWN + 0.05)]
    r.read_once()
    assert [s.value for s in got] == [6340, 6340]
    fake.texts = [("7,080", reader.SURE_KNOWN + 0.05)]  # unsure, and a new number
    r.read_once()
    assert len(got) == 2


def test_the_reader_reads_faster_while_locked(monkeypatch):
    from dudecmd.ocr import reader

    assert reader.LOCKED_EVERY_S < reader.PASS_EVERY_S / 2


def test_searching_slows_down_when_nothing_has_been_scanned_for_a_while():
    from dudecmd.ocr import reader

    r = reader.ScreenReader(lambda s: None, engine=object())
    r._started = 1000.0
    assert r.search_every(1000.0 + 60) == reader.PASS_EVERY_S
    assert r.search_every(1000.0 + reader.QUIET_AFTER_S + 1) == reader.QUIET_EVERY_S
    r._seen = 1000.0 + 200  # a scan: full speed again
    assert r.search_every(1000.0 + 210) == reader.PASS_EVERY_S


def test_in_an_armistice_zone_the_search_is_seldom_until_a_scan_turns_up():
    from dudecmd.ocr import reader

    calm = [True]
    r = reader.ScreenReader(lambda s: None, engine=object(), calm=lambda: calm[0])
    r._started = 1000.0
    assert r.search_every(1010.0) == reader.CALM_EVERY_S
    r._seen = 1020.0  # a scan anyway (a missed "Leaving" notice): full speed
    assert r.search_every(1025.0) == reader.PASS_EVERY_S
    calm[0] = False
    assert r.search_every(1010.0 + 500) == reader.QUIET_EVERY_S


def test_a_new_value_shows_only_once_read_twice_in_the_same_place(monkeypatch):
    """A HUD number that changes (a distance, a speed) never shows: each pass reads a
    different value. A scan value holds still, so its second read shows it. Percentages
    and signed numbers never count."""
    from dudecmd import system
    from dudecmd.ocr import reader

    picture = _hud(300, 600)
    monkeypatch.setattr(
        system, "grab_game_window", lambda hide=(), area=None: (picture, (0, 0), (600, 300))
    )
    monkeypatch.setattr(reader, "CONFIRM_PX", 10**6)  # the fake reads one spot
    got = []
    fake = FakeEngine([(10, 10, 60, 20)], [("8,000", 0.99)])
    r = reader.ScreenReader(got.append, engine=fake)
    for distance in ("8,000", "6,000", "4,000", "2,000"):  # counting down: never the same
        fake.texts = [(distance, 0.99)]
        r.read_once()
    assert got == []
    for text in ("12%", "+4,000", "-4,000"):
        fake.texts = [(text, 0.99)]
        r.read_once()
        r.read_once()
    assert got == []
    fake.texts = [("6,340", 0.95)]
    r.read_once()
    assert got == []
    r.read_once()
    assert [s.value for s in got] == [6340]


def test_a_second_read_somewhere_else_is_a_different_number(monkeypatch):
    from dudecmd import system
    from dudecmd.ocr import reader

    picture = _hud(300, 600)
    monkeypatch.setattr(
        system, "grab_game_window", lambda hide=(), area=None: (picture, (0, 0), (600, 300))
    )
    got = []
    fake = FakeEngine([(10, 10, 60, 20)], [("6,340", 0.95)])
    r = reader.ScreenReader(got.append, engine=fake)
    r._search_next = True  # read the whole area both times, as a search does
    r.read_once()
    fake.boxes = [(10 + reader.CONFIRM_PX + 200, 200, 60, 20)]  # far away: not the same one
    r._search_next = True
    r.read_once()
    assert got == []


def test_yellow_is_the_letters_not_the_brightest_pixels():
    from dudecmd.ocr.reader import _yellow

    crop = np.full((20, 80, 3), (250, 250, 250), np.uint8)  # a bright sky behind it
    crop[6:14, 10:70:3] = (240, 200, 40)  # thin yellow strokes
    assert _yellow(crop)
    crop[6:14, 10:70:3] = (250, 235, 185)  # a paler yellow, washed out by the sky
    assert _yellow(crop)
    crop[6:14, 10:70:3] = (230, 235, 240)  # the same, in white HUD text
    assert not _yellow(crop)
    crop[6:14, 10:70:3] = (250, 245, 215)  # warm white: still not the scan's yellow
    assert not _yellow(crop)
    crop = np.zeros((20, 80, 3), np.uint8)
    crop[6:14, 10:70:3] = (90, 200, 255)  # blue HUD text
    assert not _yellow(crop)


def test_a_number_inside_a_name_is_not_a_scan(monkeypatch):
    """AX-4000-RT reads as 4000 when only digits are allowed. Read again with letters,
    it's a name: not a scan."""
    from dudecmd import system
    from dudecmd.ocr import reader

    picture = _hud(300, 600)
    monkeypatch.setattr(
        system, "grab_game_window", lambda hide=(), area=None: (picture, (0, 0), (600, 300))
    )
    monkeypatch.setattr(reader, "CONFIRM_PX", 10**6)
    got = []
    fake = FakeEngine([(10, 10, 120, 20)], [("4000", 0.99)], words=[("AX-4000-RT", 0.95)])
    r = reader.ScreenReader(got.append, engine=fake)
    for _ in range(3):
        r.read_once()
    assert got == []
    fake.words = [("4,000", 0.95)]  # the same number on its own
    r.read_once()
    r.read_once()
    assert [s.value for s in got] == [4000]


def test_numbers_grouped_together_are_a_panel_not_a_scan(monkeypatch):
    """Ammo counts sit in a column of numbers. Any one of them can land on a scan value
    as it counts down, but a number with others close around it never counts."""
    from dudecmd import system
    from dudecmd.ocr import reader

    picture = _hud(400, 600)
    monkeypatch.setattr(
        system, "grab_game_window", lambda hide=(), area=None: (picture, (0, 0), (600, 400))
    )
    monkeypatch.setattr(reader, "CONFIRM_PX", 10**6)
    got = []
    column = [(400, 100, 60, 20), (400, 126, 60, 20), (400, 152, 60, 20)]
    fake = FakeEngine(column, [("4,000", 0.99), ("1,200", 0.99), ("900", 0.99)])
    r = reader.ScreenReader(got.append, engine=fake)
    for _ in range(3):
        r.read_once()
    assert got == []
    far = [(10, 10, 60, 20), (400, 300, 60, 20)]  # the same numbers, far apart
    fake.boxes, fake.texts = far, [("4,000", 0.99), ("900", 0.99)]
    r.read_once()
    r.read_once()
    assert [s.value for s in got] == [4000]


def _reads(picture, boxes, texts):
    from dudecmd.ocr import reader

    r = reader.ScreenReader(lambda s: None, engine=FakeEngine(boxes, texts))
    found = r.scan_in(picture)
    return r, found and found[0].value


def test_the_advanced_huds_own_numbers_dont_hide_a_scan():
    """The compass, pitch ladder, and altitude sit in the middle of the screen. A scan
    value beside them still counts, whatever color it is."""
    picture = np.full((600, 800, 3), 230, np.uint8)  # everything the same color
    scan = (506, 523, 71, 32)
    hud = [(432, 460, 35, 22), (520, 480, 42, 21), (582, 530, 38, 18), (440, 545, 43, 22)]
    texts = [("7,650", 1.0), ("80", 1.0), ("100", 1.0), ("-10", 0.9), ("0.72", 1.0)]
    assert _reads(picture, [scan, *hud], texts)[1] == 7650
    # White numbers in line with a yellow value aren't its panel either.
    x, y, w, h = scan
    picture[y : y + h, x : x + w] = (240, 200, 40)
    assert _reads(picture, [scan, (506, 480, 60, 22)], [("7,650", 1.0), ("120", 1.0)])[1] == 7650


def test_a_value_passed_over_as_a_panel_is_noted():
    picture = _hud(400, 600)
    column = [(400, 100, 60, 20), (400, 126, 60, 20)]
    r, value = _reads(picture, column, [("4,000", 0.99), ("900", 0.99)])
    assert value is None and r._passed_over == {4000}


def test_a_narrower_window_is_searched_as_far_to_each_side():
    from dudecmd.ocr import reader

    assert reader.search_area(None) == reader.SEARCH_AREA
    assert reader.search_area((3440, 1440)) == reader.SEARCH_AREA
    left, _top, width, _h = reader.search_area((1920, 1080))
    assert abs(width * 1920 / 1080 - 0.40 * 3440 / 1440) < 0.01
    assert abs(left + width / 2 - 0.5) < 1e-9
    assert reader.search_area((800, 1000))[2] <= 1.0


def test_a_reader_that_cant_run_says_so_once(monkeypatch):
    from dudecmd.ocr import reader

    told = []
    r = reader.ScreenReader(lambda s: None, engine=object(), on_problem=told.append)
    assert r.status().startswith("Ready")
    for _ in range(5):
        r._failed(OSError("no onnxruntime"))
    assert told == [reader.FAILED] and "no onnxruntime" in r.status()


def test_a_black_picture_is_told_apart_from_no_scan(monkeypatch):
    from dudecmd import system
    from dudecmd.ocr import reader

    pic = [np.zeros((100, 200, 3), np.uint8)]
    monkeypatch.setattr(
        system, "grab_game_window", lambda hide=(), area=None: (pic[0], (0, 0), (1920, 1080))
    )
    r = reader.ScreenReader(lambda s: None, engine=FakeEngine([], []))
    r.read_once()
    assert "black" in r.status()
    pic[0] = _hud(100, 200)
    r.read_once()
    assert "No scan value" in r.status()


def _moving(monkeypatch, size, step, pass_s):
    """Two passes over a value that moves `step` px between them, each taking pass_s."""
    from dudecmd import system
    from dudecmd.ocr import reader

    clock = [100.0]
    monkeypatch.setattr(reader.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(reader.time, "perf_counter", lambda: clock[0])
    at = [600]
    w, h = size

    def grab(hide=(), area=None):
        clock[0] += pass_s
        left = round(area[0] * w)
        fake.boxes = [(at[0] + round(0.35 * w) - left, 300, 80, 24)]
        return _hud(400, 700), (0, 0), size

    fake = FakeEngine([], [("6,340", 0.95)])
    monkeypatch.setattr(system, "grab_game_window", grab)
    got = []
    r = reader.ScreenReader(got.append, engine=fake)
    r.read_once()
    at[0] += step
    r._search_next = True  # it left the lock's box: a full search again
    r.read_once()
    return [s.value for s in got]


def test_a_slow_pc_still_gets_its_second_read(monkeypatch):
    assert _moving(monkeypatch, (1920, 1080), 0, 0.5) == [6340]
    assert _moving(monkeypatch, (1920, 1080), 0, 4.0) == [6340]


def test_a_value_may_move_as_far_on_a_4k_screen(monkeypatch):
    assert _moving(monkeypatch, (3840, 2160), 200, 0.5) == [6340]
    assert _moving(monkeypatch, (1920, 1080), 200, 0.5) == []


def test_a_number_that_isnt_a_known_signature_is_told(monkeypatch):
    from dudecmd import system
    from dudecmd.ocr import reader

    pic = _hud(400, 700)
    monkeypatch.setattr(
        system, "grab_game_window", lambda hide=(), area=None: (pic, (0, 0), (1920, 1080))
    )
    fake = FakeEngine([(300, 300, 80, 24)], [("5,123", 0.97)])
    r = reader.ScreenReader(lambda s: None, engine=fake)
    for _ in range(reader.UNKNOWN_READS):
        r.read_once()
    assert "5,123" in r.status()
