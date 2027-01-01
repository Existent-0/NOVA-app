"""Accessibility: how the app looks and behaves for people who need it to be easier to see,
hear, reach or read. Settings › Accessibility; everything here reads config["access"].

Interface scale needs a restart (Qt reads it before the first window). Everything else
applies straight away.
"""

from __future__ import annotations

import dataclasses
import logging
import os
import re

log = logging.getLogger(__name__)

SCALES = (100, 125, 150, 175, 200)
TEXT_SIZES = {"normal": 1.0, "large": 1.15, "larger": 1.3}
TOOLTIP_DELAYS = {"quick": 300, "normal": 750, "slow": 1600}
TOOLTIP_STAY_MS = 60_000
ROUNDED_POPUPS = ("QTipLabel", "QMenu", "QComboBoxPrivateContainer")  # rounded, on a clear window
TOOLTIP_WIDTH = 340  # px: a long tooltip wraps here instead of running on in one line

# Plain black, white and bright colors with strong contrast against each other.
HIGH_CONTRAST = {
    "background": "#000000",
    "surface": "#0A0A0A",
    "raised": "#161616",
    "border": "#CFCFCF",
    "accent": "#7E4AEE",  # white on it reads at 5:1 (primary buttons)
    "accent_deep": "#5B2DB8",
    "accent_light": "#E0D0FF",
    "text": "#FFFFFF",
    "muted": "#E6E6E6",
    "success": "#4CF0A8",
    "warning": "#FFD050",
    "error": "#FF7080",
    "info": "#8CC8FF",
}

SYMBOLS = {"ok": "✓", "miss": "⚠", "fail": "✕"}


def access(config: dict) -> dict:
    return config.get("access") or {}


# -- what the system says (Windows settings, or the Linux desktop's) --------------------------


def system_high_contrast() -> bool:
    from dudecmd import system

    return system.high_contrast_on()


def system_animations_on() -> bool:
    from dudecmd import system

    return system.animations_on()


def _auto(value, windows) -> bool:
    if value == "auto" or value is None:
        return windows()
    return value in (True, "on")


def high_contrast(config: dict) -> bool:
    return _auto(access(config).get("high_contrast", "auto"), system_high_contrast)


def reduce_motion(config: dict) -> bool:
    return _auto(access(config).get("reduce_motion", "auto"), lambda: not system_animations_on())


def captions_on(config: dict) -> bool:
    a = access(config)
    return bool(a.get("captions") or a.get("visual_only"))


def symbols_on(config: dict) -> bool:
    return bool(access(config).get("status_symbols"))


def simple_mode(config: dict) -> bool:
    return bool(access(config).get("simple_mode"))


def with_symbol(status: str, text: str, config: dict) -> str:
    """ "Ran" becomes "✓ Ran" when status symbols are on, so color isn't the only clue."""
    sym = SYMBOLS.get(status)
    return f"{sym} {text}" if sym and symbols_on(config) else text


# -- interface scale (before the QApplication exists) --------------------------------------------


# Qt settings other programs, or advice for fixing them, leave on a PC for every program.
# They switch off Qt's own scaling or round it, and then text follows the monitor's
# scaling but boxes don't: moved to a monitor at 125%, Settings cuts its words off.
OUTSIDE_SCALING = (
    "QT_ENABLE_HIGHDPI_SCALING",
    "QT_AUTO_SCREEN_SCALE_FACTOR",
    "QT_SCREEN_SCALE_FACTORS",
    "QT_SCALE_FACTOR_ROUNDING_POLICY",
    "QT_USE_PHYSICAL_DPI",
    "QT_FONT_DPI",
)
_scale_set = {"by_nova": False}


def ignore_outside_scaling() -> list[str]:
    """Drop those settings for NOVA only. Returns the names of the ones that were set."""
    found = [name for name in OUTSIDE_SCALING if name in os.environ]
    for name in found:
        del os.environ[name]
    return found


def apply_scale_env(config: dict) -> None:
    scale = int(access(config).get("scale", 100) or 100)
    if scale != 100 and "QT_SCALE_FACTOR" not in os.environ:
        os.environ["QT_SCALE_FACTOR"] = f"{scale / 100:g}"
        _scale_set["by_nova"] = True


def restart_env() -> dict[str, str]:
    """The environment for a fresh copy: without the scale this one set, or the new copy
    would keep it instead of reading the one just picked."""
    env = dict(os.environ)
    if _scale_set["by_nova"]:
        env.pop("QT_SCALE_FACTOR", None)
    return env


# -- the stylesheet --------------------------------------------------------------------------------

_PT = re.compile(r"(font-size:\s*)(\d+(?:\.\d+)?)(pt|px)")

EXTRA_BIG_TARGETS = """
QPushButton, QToolButton { min-height: 34px; padding: 8px 16px; }
QCheckBox::indicator, QRadioButton::indicator, QListWidget::indicator,
QTreeWidget::indicator { width: 22px; height: 22px; }
QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox { min-height: 32px; }
QTreeWidget::item, QListWidget::item { padding: 7px 4px; }
QScrollBar:vertical { width: 16px; }
QScrollBar:horizontal { height: 16px; }
QSlider:horizontal { min-height: 28px; }
QSlider::handle:horizontal { width: 22px; margin: -9px 0; border-radius: 11px; }
"""

EXTRA_FOCUS = """
*:focus { outline: none; }
QCheckBox, QRadioButton { border: 2px solid transparent; padding-right: 6px; }
QPushButton:focus, QToolButton:focus, QCheckBox:focus, QRadioButton:focus,
QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QSlider:focus,
QListWidget:focus, QTreeWidget:focus, QTableWidget:focus, QTextBrowser:focus {
    border: 2px solid {focus}; }
"""

EXTRA_HIGH_CONTRAST = """
QPushButton, QToolButton, QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox,
QListWidget, QTreeWidget, QTextBrowser, QFrame#card { border-width: 2px; }
QLabel#muted, QLabel#subtitle, QLabel#statCaption { color: {text}; }
"""


# Color vision: other colors for ran, missed, and couldn't run, picked to stay apart for
# each kind of color blindness (checked with the Machado 2009 simulation) and from the
# purple of Listening.
COLOR_VISION = {
    "standard": "Standard",
    "red_green": "Red–green (protanopia, deuteranopia)",
    "blue_yellow": "Blue–yellow (tritanopia)",
}
VISION_COLORS = {
    "red_green": {"success": "#648FFF", "warning": "#FFB000", "error": "#DC267F"},
    "blue_yellow": {"success": "#36C5A0", "warning": "#FF7FC8", "error": "#E53935"},
}


def theme_for(theme, config: dict):
    """The theme with the high contrast and color vision colors swapped in, if they're on."""
    if theme is None:
        return theme
    palette = dict(theme.palette)
    if high_contrast(config):
        palette.update(HIGH_CONTRAST)
    palette.update(VISION_COLORS.get(access(config).get("color_vision", "standard"), {}))
    if palette == theme.palette:
        return theme
    return dataclasses.replace(theme, palette=palette)


def stylesheet(theme, config: dict) -> str:
    """The theme's stylesheet with text size, high contrast, big targets and focus outlines."""
    t = theme_for(theme, config)
    qss = t.stylesheet()
    a = access(config)
    factor = TEXT_SIZES.get(a.get("text_size", "normal"), 1.0)
    if factor != 1.0:
        qss = _PT.sub(lambda m: f"{m.group(1)}{float(m.group(2)) * factor:g}{m.group(3)}", qss)
    extra = ""
    if high_contrast(config):
        extra += EXTRA_HIGH_CONTRAST
    if a.get("big_targets"):
        extra += EXTRA_BIG_TARGETS
    if a.get("focus_outline") or high_contrast(config):
        extra += EXTRA_FOCUS
    if extra:
        from dudecmd.ui.theme import derived_colors

        values = {
            **t.palette,
            **derived_colors(t.palette),
            "focus": t.palette.get("warning", "#FFD050"),
        }
        qss += re.sub(r"\{(\w+)\}", lambda m: values.get(m.group(1), m.group(0)), extra)
    return qss


def apply_appearance(app, theme, config: dict) -> None:
    """Restyle the running app to match Settings › Accessibility."""
    from PySide6.QtGui import QFont

    from dudecmd.ui.widgets.common import FONTS, set_palette

    if theme is None:
        return
    t = theme_for(theme, config)
    install_tooltips(app, config)  # sets the style, which would reset the palette after
    from dudecmd.ui.widgets import wheel

    wheel.install(app)
    set_palette(t.palette)
    FONTS["title"] = t.title_font
    from dudecmd.ui.widgets.common import MOTION

    MOTION["reduced"] = reduce_motion(config)
    app.setPalette(qt_palette(t.palette))
    factor = TEXT_SIZES.get(access(config).get("text_size", "normal"), 1.0)
    f = QFont(app.font())
    f.setPointSizeF(t.font_size * factor)
    app.setFont(f)
    from dudecmd.ui.widgets.rows import rescale_icons

    rescale_icons(app, factor)
    app.setStyleSheet(stylesheet(theme, config))


def qt_palette(colors: dict[str, str]):
    """The theme's colors as Qt's own palette, for everything the stylesheet doesn't
    reach: selected text (also once the box loses focus), disabled controls, and the
    parts Windows draws itself. Without it those fall back to Windows' light colors."""
    from PySide6.QtGui import QColor, QPalette

    R, G = QPalette.ColorRole, QPalette.ColorGroup
    c = {k: QColor(v) for k, v in colors.items()}
    pal = QPalette()
    roles = {
        R.Window: c["background"],
        R.WindowText: c["text"],
        R.Base: c["raised"],
        R.AlternateBase: c["surface"],
        R.Text: c["text"],
        R.Button: c["raised"],
        R.ButtonText: c["text"],
        R.BrightText: c["text"],
        R.ToolTipBase: c["raised"],
        R.ToolTipText: c["text"],
        R.PlaceholderText: c["muted"],
        R.Highlight: c["accent_deep"],  # white on it reads far better than on the accent
        R.HighlightedText: QColor("#FFFFFF"),
        R.Link: c["accent_light"],
        R.LinkVisited: c["accent_light"],
        R.Light: c["border"],
        R.Midlight: c["border"],
        R.Mid: c["border"],
        R.Dark: c["background"],
        R.Shadow: c["background"],
    }
    if hasattr(R, "Accent"):  # Qt 6.6+: the Windows 11 style draws selections with it
        roles[R.Accent] = c["accent"]
    for group in (G.Active, G.Inactive, G.Disabled):
        for role, color in roles.items():
            pal.setColor(group, role, color)
    for role in (R.WindowText, R.Text, R.ButtonText):
        pal.setColor(G.Disabled, role, c["muted"])
    pal.setColor(G.Inactive, R.Highlight, c["accent_deep"])
    if hasattr(R, "Accent"):
        pal.setColor(G.Inactive, R.Accent, c["accent_deep"])
    pal.setColor(G.Disabled, R.Highlight, c["border"])
    pal.setColor(G.Disabled, R.Base, c["surface"])
    return pal


# -- tooltips --------------------------------------------------------------------------------------


def tooltip_text(text: str, metrics=None) -> str:
    """A tooltip as shown: a long one wraps at TOOLTIP_WIDTH (Qt only wraps rich text, so
    it becomes a one-cell table that wide); short ones and rich ones stay as they are."""
    import html

    if not text or text.lstrip().startswith("<"):
        return text
    wide = metrics.horizontalAdvance(text) if metrics is not None else len(text) * 7
    if wide <= TOOLTIP_WIDTH:
        return text
    body = html.escape(text).replace("\n", "<br>")
    cell = f'<td width="{TOOLTIP_WIDTH}">{body}</td>'
    return f'<table cellspacing="0" cellpadding="0"><tr>{cell}</tr></table>'


def install_tooltips(app, config: dict) -> None:
    """The app's look on every system (Qt's Fusion style, so Windows 11 doesn't add its
    own spacing to lists), and tooltips: rounded, long ones wrapped, slower if asked, and
    staying until the mouse moves away if asked."""
    from PySide6.QtCore import QEvent, QObject, Qt
    from PySide6.QtGui import QFontMetrics
    from PySide6.QtWidgets import QComboBox, QStyledItemDelegate, QStyleFactory, QToolTip

    a = access(config)
    delay = TOOLTIP_DELAYS.get(a.get("tooltip_delay", "normal"), 750)
    state = getattr(app, "_access_tooltips", None)
    if state is None:
        tooltip, polish = QEvent.Type.ToolTip, QEvent.Type.Polish

        class Filter(QObject):
            stay = False

            def eventFilter(self, obj, event):  # noqa: N802 - Qt override
                kind = event.type()
                if kind == polish and any(map(obj.inherits, ROUNDED_POPUPS)):
                    # Clear behind tooltips and menus, so their rounded corners show the
                    # page, and no square shadow.
                    obj.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
                    obj.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint)
                elif kind == polish and isinstance(obj, QComboBox):
                    # The styled delegate, so the list's items take the rounded highlight.
                    if not isinstance(obj.itemDelegate(), QStyledItemDelegate):
                        obj.setItemDelegate(QStyledItemDelegate(obj))
                elif kind == tooltip:
                    text = obj.toolTip() if hasattr(obj, "toolTip") else ""
                    if not text:
                        return False
                    shown = tooltip_text(text, QFontMetrics(QToolTip.font()))
                    if shown == text and not self.stay:
                        return False  # Qt shows it as it is
                    ms = TOOLTIP_STAY_MS if self.stay else -1
                    QToolTip.showText(event.globalPos(), shown, obj, obj.rect(), ms)
                    return True
                return False

        # Fusion as it is: a Python style subclass would be called for everything drawn.
        style = QStyleFactory.create("Fusion")
        app.setStyle(style)
        filt = Filter(app)
        app.installEventFilter(filt)
        state = app._access_tooltips = [style, filt]
    style, filt = state
    app.styleHints().setToolTipWakeUpDelay(delay)
    filt.stay = bool(a.get("tooltips_stay"))


# -- screen readers --------------------------------------------------------------------------------


def name_controls(root) -> int:
    """Give every control a name a screen reader can say: buttons with only a symbol get
    their tooltip as a name, and tooltips become descriptions. Returns how many it named."""
    from PySide6.QtWidgets import QAbstractButton, QWidget

    named = 0
    for w in root.findChildren(QWidget):
        tip = w.toolTip()
        if isinstance(w, QAbstractButton) and not w.accessibleName():
            text = w.text().replace("&", "").strip()
            if (not text or len(text) <= 2) and tip:
                w.setAccessibleName(_plain(tip))
                named += 1
        if tip and not w.accessibleDescription():
            w.setAccessibleDescription(_plain(tip))
    return named


def _plain(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text).strip()


def announce(widget, text: str) -> None:
    """Have a screen reader say `text` (Narrator, NVDA). Quietly does nothing on Qt versions
    without announcements."""
    try:
        from PySide6.QtGui import QAccessible, QAccessibleAnnouncementEvent

        if widget is None or not QAccessible.isActive():
            return
        QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(widget, text))
    except Exception:
        log.debug("No screen reader announcement", exc_info=True)
