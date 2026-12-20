"""The measurable rules in docs/DESIGN.md, in the normal theme and in High Contrast."""

from __future__ import annotations

import re

import pytest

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
