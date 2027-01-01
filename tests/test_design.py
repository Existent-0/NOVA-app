"""The measurable rules in docs/DESIGN.md, in the normal theme and in High Contrast."""

from __future__ import annotations

import re

import pytest
from test_ui import index, qapp, service  # noqa: F401

from dudecmd.ui.access import HIGH_CONTRAST
from dudecmd.ui.theme import contrast_ratio, derived_colors, load_theme


def palettes():
    base = load_theme("nova").palette
    for name, p in (("normal", base), ("high contrast", {**base, **HIGH_CONTRAST})):
        yield pytest.param({**p, **derived_colors(p)}, id=name)


@pytest.mark.parametrize("p", list(palettes()))
def test_text_is_readable_everywhere(p):
    for fg, bg in (
        ("text", "background"),
        ("text", "surface"),
        ("text", "raised"),
        ("muted", "background"),
        ("muted", "surface"),
        ("muted", "raised"),  # placeholders and disabled text
        ("text", "accent"),  # primary buttons
        ("accent_light", "surface"),  # section headings
        ("warning", "surface"),
        ("success", "surface"),
        ("error", "surface"),
    ):
        assert contrast_ratio(p[fg], p[bg]) >= 4.5, (fg, bg)
    assert contrast_ratio("#FFFFFF", p["accent_deep"]) >= 7  # selected text


@pytest.mark.parametrize("p", list(palettes()))
def test_text_box_edges_stand_out(p):
    assert contrast_ratio(p["field_border"], p["background"]) >= 3
    assert contrast_ratio(p["field_border"], p["surface"]) >= 2.5


def test_delete_buttons_are_readable():
    p = load_theme("nova").palette
    d = derived_colors(p)
    assert contrast_ratio(d["danger_text"], "#2A1820") >= 4.5


def test_stylesheet_follows_the_state_rules():
    qss = load_theme("nova").qss
    # Disabled primary buttons turn flat.
    assert re.search(r"QPushButton#primary:disabled\s*\{[^}]*background:\s*\{raised\}", qss)
    # Text boxes use the visible edge, never the hairline.
    inputs = re.search(
        r"QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox \{(.*?)^\}", qss, re.S | re.M
    )
    assert inputs and "{field_border}" in inputs.group(1) and "hairline" not in inputs.group(1)
    assert "selection-background-color: {accent_deep}" in inputs.group(1)
    # Delete buttons use the lighter red.
    assert re.search(r"QPushButton#danger \{[^}]*color: \{danger_text\}", qss)


def test_dialogs_never_get_panel_boxes_behind_their_labels():
    # A rule that reaches through a panel ("X > QWidget > QWidget") also hits any dialog
    # opened from that panel, giving every label a square box.
    qss = load_theme("nova").qss
    assert not re.search(r">\s*QWidget\s*>\s*QWidget\s*\{", qss)


LOOKS = {
    "normal": {},
    "high contrast": {"access": {"high_contrast": "on", "text_size": "larger"}},
}


def _cut_off(slider) -> str:
    """Draws a slider with its circle at the low end. What's wrong with the circle, or ""."""
    from dudecmd.ui.widgets.common import PALETTE

    slider.blockSignals(True)
    slider.setValue(slider.minimum())
    image = slider.grab().toImage()
    name = f"{slider.accessibleName() or slider.objectName()} ({slider.height()} px high)"
    seen = [
        (x, y)
        for y in range(image.height())
        for x in range(min(40, image.width()))
        if image.pixelColor(x, y).name() == PALETTE["accent_light"].lower()
    ]
    if not seen:
        return f"{name}: no circle found"
    xs, ys = {x for x, _y in seen}, {y for _x, y in seen}
    if min(ys) < 1 or max(ys) > image.height() - 2:
        return f"{name}: the circle touches the edge"
    wide, tall = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
    return f"{name}: the circle is {wide} by {tall}" if abs(wide - tall) > 1 else ""


@pytest.mark.parametrize("look", list(LOOKS))
def test_slider_circles_are_never_cut_off(look, service, qapp, tmp_path):  # noqa: F811
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QSlider, QVBoxLayout, QWidget

    from dudecmd.store.notes import Note
    from dudecmd.ui.access import apply_appearance
    from dudecmd.ui.headtrack_page import _slider
    from dudecmd.ui.overlays.note import NoteOverlay
    from dudecmd.ui.settings import SettingsDialog
    from dudecmd.ui.widgets.common import MOTION

    before, font, shown = qapp.styleSheet(), qapp.font(), []
    try:
        apply_appearance(qapp, load_theme("nova"), LOOKS[look])
        box = QWidget()
        lay = QVBoxLayout(box)
        for s in (QSlider(Qt.Orientation.Horizontal), _slider(0.0, 1.0, 0.5)):
            lay.addWidget(s)
        small = QSlider(Qt.Orientation.Horizontal)  # as in the overlays' title bars
        small.setFixedSize(140, 26)
        lay.addWidget(small)
        note = NoteOverlay(service, Note(name="Test"), tmp_path)
        settings = SettingsDialog(service)
        shown = [box, note, settings]
        for w in shown:
            w.show()
        settings.ensure_all()
        wrong, seen = [], set()
        for page in range(settings.stack.count()):
            settings.stack.setCurrentIndex(page)
            qapp.processEvents()
            for s in settings.findChildren(QSlider):
                if s.isVisible() and s not in seen:
                    seen.add(s)
                    wrong.append(_cut_off(s))
        every = settings.findChildren(QSlider)
        assert len(every) >= 11 and len(seen) >= len(every) - 1, "sliders were left unchecked"
        for w in (box, note):
            wrong += [_cut_off(s) for s in w.findChildren(QSlider)]
        assert [w for w in wrong if w] == []
    finally:
        for w in shown:
            w.close()
            w.deleteLater()
        apply_appearance(qapp, load_theme("nova"), {})
        MOTION["reduced"] = False  # apply_appearance takes it from the PC: later tests animate
        qapp.setStyleSheet(before)
        qapp.setFont(font)
