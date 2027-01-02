"""Settings dialog. Each change is saved through the service as it's made; Close closes.

Eight pages (General, Voice, Sound, Commands, Overlay, Optical Character Recognition, Macro Pad,
Accessibility), each a few quiet groups of rows: a setting's name, an optional one-line
hint, and its control on the right. A row with › opens a smaller page of its own (Game
Folders, Default Timings, Risky Commands). The search box above the pages finds any setting.
"""

from __future__ import annotations

import copy
import os
import random
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QStyle,
    QStyleOptionComboBox,
    QStylePainter,
    QVBoxLayout,
    QWidget,
)

from dudecmd import system
from dudecmd.service import VoiceService
from dudecmd.store.config import clean_wake_phrases, talk_mode
from dudecmd.store.files import data_root, user_files_root
from dudecmd.triggers.joystick import trigger_label
from dudecmd.ui.sets import sets_dir
from dudecmd.ui.widgets.common import (
    FitScroll,
    LevelMeter,
    QtCall,
    label,
    run_in_thread,
)
from dudecmd.ui.widgets.confirm import confirm
from dudecmd.ui.widgets.phrase_chips import ChipField
from dudecmd.ui.widgets.rows import icon_size, set_icon, theme_icon
from dudecmd.ui.widgets.settings_nav import SettingsNav
from dudecmd.ui.widgets.settings_rows import (
    LinkButton,
    Segments,
    SettingRow,
    SettingsGroup,
    Switch,
    back_link,
)
from dudecmd.ui.widgets.triggers import (
    SIDE_BUTTON_WIDTH,
    TriggerDialog,
    TriggerList,
)

__all__ = ["DEFAULT", "TIER_TEXT", "SettingsDialog", "TriggerDialog"]

DEFAULT = "System default"

PTT, OPEN, VOICE = "ptt", "open", "voice"
PTT_TEXT = "Press a key to issue commands."
OPEN_TEXT = (
    "NOVA listens all the time and runs any command it's sure about, so you never touch a key."
)
VOICE_TEXT = (
    "Say a wake phrase like “NOVA” before each command, and NOVA ignores "
    "everything else. Optionally supports push-to-talk for commands on demand."
)
TIER_TEXT = {
    "light": "Light – fastest, recommended",
    "standard": "Standard – a little more accurate, a little slower",
    "accurate": "Accurate – slowest, best on a strong CPU",
}
SAMPLE_CLIPS = (
    ("confirmed", "Confirmed"),
    ("repeat", "Say Again"),
    ("unavailable", "No Keybind"),
    ("aborted", "Aborted"),
)
SENS_TEXT = {
    "strict": "Strict – fewer wrong commands, more “say again”",
    "normal": "Normal",
    "loose": "Loose – recommended, accepts relaxed speech",
}

# The pages, in the order they're listed, with their icons.
PAGES = (
    ("General", "settings"),
    ("Hotkeys", "hotkey"),
    ("Voice", "mic"),
    ("Sound", "volume"),
    ("Commands", "keyboard"),
    ("Overlays", "overlay"),
    ("Macro Pad", "macro-pad"),
    ("Head Tracking", "head-tracking"),
    ("Accessibility", "accessibility"),
)
# Older page names (the tour, Quick Search, other windows) open the page that has them now.
OLD_NAMES = {
    "Stream Deck": "Macro Pad",
    "Dictation": "Voice",
    "Audio": "Sound",
    "Vocal Feedback": "Sound",
    "Keybinds": "General",
    "Game": "General",
    "Preferences": "Commands",
    "Screen Reading": "Overlays",
    "Optical Character Recognition": "Overlays",
}
# Pages inside a page, and the page that holds them (so Settings can open on one).
SUB_PAGES = {
    "Game Folders": "General",
    "Keybind Backups": "General",
    "Default Timings": "Commands",
    "Risky Commands": "Commands",
    "Command Overlay": "Overlays",
    "Location": "Overlays",
    "Contract Board": "Overlays",
    "UEX Lookup": "Overlays",
    "Notes": "Overlays",
}
# What Reset This Page puts back, per page (section, key) in the config.
RESET = {
    "General": [
        ("ui", "minimize_to_tray"),
        ("ui", "start_with_windows"),
        ("ui", "whats_new"),
        ("updates", "check_on_start"),
        ("starstrings", "enabled"),
        ("game_link", "actions"),
        ("flight_log", "enabled"),
    ],
    "Hotkeys": [
        ("behavior", k)
        for k in (
            "abort_hotkeys",
            "mute_hotkeys",
            "hide_overlay_hotkeys",
            "overlay_focus_hotkeys",
            "contract_board_hotkeys",
            "price_check_hotkeys",
        )
    ],
    "Voice": [
        ("push_to_talk", "triggers"),
        ("push_to_talk", "open_mic"),
        ("push_to_talk", "open_mic_ptt"),
        ("push_to_talk", "open_mic_triggers"),
        ("push_to_talk", "open_mic_history"),
        ("push_to_talk", "open_mic_history_keep"),
        ("push_to_talk", "wake_enabled"),
        ("push_to_talk", "wake_phrases"),
        ("push_to_talk", "wake_grace_s"),
        ("access", "talk_mode"),
        ("access", "auto_stop_s"),
        ("recognition", "tier"),
        ("recognition", "sensitivity"),
        ("recognition", "fillers"),
        ("behavior", "voice_abort"),
        ("behavior", "abort_phrases"),
    ],
    "Sound": [
        ("audio", "input_device"),
        ("audio", "output_device"),
        ("feedback", "pack"),
        ("feedback", "volume"),
        ("feedback", "repeat_volume"),
        ("feedback", "confirmed_on"),
        ("feedback", "aborted_on"),
        ("feedback", "repeat_on"),
        ("feedback", "unavailable_on"),
        ("feedback", "callouts"),
        ("feedback", "callout_notices"),
        ("feedback", "callout_times"),
    ],
    "Commands": [
        ("behavior", "only_when_game_focused"),
        ("behavior", "tap_ms"),
        ("behavior", "concurrent"),
        ("behavior", "combine"),
        ("behavior", "combine_word"),
        ("preferences", "hold_ms"),
        ("preferences", "wait_ms"),
        ("preferences", "after_press_ms"),
        ("preferences", "after_hold_ms"),
        ("access", "confirm_risky"),
        ("access", "confirm_actions"),
        ("access", "confirm_phrase"),
    ],
    "Overlays": [
        ("overlay", "enabled"),
        ("screen", "scan"),
        ("prices", "enabled"),
        ("contracts", "enabled"),
        ("location_overlay", "enabled"),
    ],
    "Location": [("location_overlay", "stardate")],
    "Command Overlay": [
        *(
            ("overlay", k)
            for k in (
                "show_listening",
                "live_words",
                "show",
                "font_size",
                "body_size",
                "color",
                "opacity",
                "linger_s",
            )
        ),
    ],
    "Contract Board": [("contracts", "pinned"), ("contracts", "read_screen")],
    "UEX Lookup": [("prices", "phrases"), ("prices", "card")],
    "Notes": [
        ("notes", k) for k in ("show_phrases", "hide_phrases", "edit_phrases", "dictate_phrases")
    ],
    "Macro Pad": [("streamdeck", "enabled"), ("streamdeck", "on_overlay")],
    "Head Tracking": [
        ("head_tracking", "boost"),
        ("head_tracking", "far_turns"),
        ("head_tracking", "keep_settings"),
        ("head_tracking", "overlay_notes"),
        ("head_tracking", "profile"),
    ],
    "Accessibility": [
        ("access", k)
        for k in (
            "patient",
            "stutter",
            "voice_control",
            "scale",
            "text_size",
            "high_contrast",
            "big_targets",
            "focus_outline",
            "status_symbols",
            "color_vision",
            "reduce_motion",
            "visual_only",
            "captions",
            "simple_mode",
            "tooltip_delay",
            "tooltips_stay",
        )
    ],
}

KEY_LIST_HEIGHT = 70
# The overlays whose place and look are set in their own Arrange bar.
OWN_LOOK = ("overlay", "message_overlay", "scan_overlay", "location_overlay")
HOTKEY_LIST_HEIGHT = 50  # most hotkeys have one key or two
FIELD_W = 200  # text boxes and drop-downs on the right of a row
NUMBER_W = 130  # number boxes
CHIPS_W = 320  # chip lists (wake phrases, filler words), wide enough for a few per line
SLIDER_W = 180


def page(title: str, subtitle: str = "", back: tuple[str, object] | None = None):
    """A settings page: (back link), title, a line under it, then its groups."""
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(22, 14, 22, 16)
    lay.setSpacing(14)
    head = QVBoxLayout()
    head.setSpacing(2)
    if back is not None:
        link = back_link(*back)
        head.addWidget(link, 0, Qt.AlignmentFlag.AlignLeft)
    head.addWidget(label(title, "title"))
    if subtitle:
        head.addWidget(label(subtitle, "subtitle", wrap=True))
    lay.addLayout(head)
    return w, lay


def scrolled(w: QWidget) -> QScrollArea:
    """A settings page that scrolls instead of squeezing when the dialog is small."""
    area = FitScroll()
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.viewport().setObjectName("settingsViewport")
    w.setObjectName("settingsPage")
    area.setStyleSheet("QScrollArea, #settingsViewport, #settingsPage { background: transparent; }")
    area.setWidget(w)
    return area


class DeviceBox(QComboBox):
    """A drop-down that ends a name too long for it with "…" instead of cutting it off."""

    def paintEvent(self, _e) -> None:  # noqa: N802 - Qt override
        p = QStylePainter(self)
        o = QStyleOptionComboBox()
        self.initStyleOption(o)
        p.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, o)
        room = self.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox, o, QStyle.SubControl.SC_ComboBoxEditField, self
        )
        o.currentText = o.fontMetrics.elidedText(
            o.currentText, Qt.TextElideMode.ElideRight, room.width() - 4
        )
        p.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, o)


def fit_devices(box: QComboBox) -> None:
    """A device list sized for a normal name, not the longest one, so a long device name
    can't make Settings wider. It grows with the text size, and the open list is still wide
    enough to read every name."""
    box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(22)
    box.view().setMinimumWidth(box.view().sizeHintForColumn(0) + 24)
    box.setToolTip(box.currentText())
    box.currentTextChanged.connect(box.setToolTip)


class Form(QFormLayout):
    """Label on the left, control on the right (still used by a few dialogs)."""

    def __init__(self) -> None:
        super().__init__()
        self.setHorizontalSpacing(16)
        self.setVerticalSpacing(8)
        self.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)


def form_layout() -> Form:
    return Form()


def side_buttons(main: QWidget, *buttons: QPushButton) -> QHBoxLayout:
    """A list with its buttons stacked on the right, all the same width."""
    h = QHBoxLayout()
    h.setSpacing(10)
    h.addWidget(main, 1)
    v = QVBoxLayout()
    v.setSpacing(6)
    for b in buttons:
        b.setFixedWidth(SIDE_BUTTON_WIDTH)
        v.addWidget(b)
    v.addStretch(1)
    h.addLayout(v)
    return h


def _no_arrow() -> QWidget:
    """Room where a row's › would be, so its switch lines up with the rows that have one.
    A › button with a blank icon, so it sizes the same, text size included; it can't be
    seen or clicked."""
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QIcon, QPixmap

    from dudecmd.ui.widgets.rows import size_icon

    blank = QPixmap(16, 16)
    blank.fill(Qt.GlobalColor.transparent)
    w = QPushButton("")
    w.setObjectName("rowChevron")
    w.setIcon(QIcon(blank))
    size_icon(w, QSize(16, 16))
    w.setFixedSize(28, 28)
    w.setEnabled(False)
    w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    w.setAccessibleName("")
    return w


def _width(w: QWidget, px: int) -> QWidget:
    w.setFixedWidth(px)
    return w


class VoicePicker(QComboBox):
    """The reply voice, as a drop-down. Each voice's description is its tooltip."""

    changed = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.currentIndexChanged.connect(lambda _i: self.changed.emit(self.current() or ""))

    def set_voices(self, packs: list, is_custom) -> None:
        keep = self.current()
        self.blockSignals(True)
        self.clear()
        mine = sorted((p for p in packs if is_custom(p)), key=lambda p: p.name.casefold())
        rest = sorted((p for p in packs if not is_custom(p)), key=lambda p: p.name.casefold())
        for pk in rest + mine:
            if pk is (mine[0] if mine else None) and rest:
                self.insertSeparator(self.count())
            self.addItem(pk.name, pk.name)
            if pk.description:
                self.setItemData(self.count() - 1, pk.description, Qt.ItemDataRole.ToolTipRole)
        self.blockSignals(False)
        if keep:
            self.set_current(keep, quiet=True)

    def current(self) -> str | None:
        return self.currentData()

    def set_current(self, name: str | None, quiet: bool = False) -> None:
        i = self.findData(name) if name else -1
        if i < 0:
            i = 0 if self.count() else -1
        self.blockSignals(quiet)
        self.setCurrentIndex(i)
        self.blockSignals(False)


def _apply_changes(old: dict, new: dict, into: dict) -> None:
    """Put each setting that differs between `old` and `new` into `into`, leaving the
    rest of `into` alone. Lists count as one setting."""
    for k, v in new.items():
        if isinstance(v, dict) and isinstance(old.get(k), dict):
            if not isinstance(into.get(k), dict):
                into[k] = {}
            _apply_changes(old[k], v, into[k])
        elif k not in old or old[k] != v:
            into[k] = copy.deepcopy(v)
    for k in old:
        if k not in new:
            into.pop(k, None)


class SettingsDialog(QDialog):
    """Every change is saved as it's made (after a short pause, so typing isn't saved a
    letter at a time). Close, Esc or the window's X keep what's there."""

    ARRANGE = 2  # exec() result: closed for a moment to arrange an overlay
    saved = Signal()  # a change was saved: the main window brings the rest up to date
    SAVE_AFTER_MS = 400

    def __init__(
        self,
        service: VoiceService,
        parent=None,
        start_page: str | None = None,
        draft: dict | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        # draft: unsaved changes from before an Arrange button closed it for a moment.
        self.cfg = copy.deepcopy(draft if draft is not None else service.config)
        self._last = copy.deepcopy(self.cfg)  # as of the last save: what changed since
        self.arrange_target = ""  # "overlay", "message_overlay", or "scan_overlay" when ARRANGE
        self.draft: dict | None = None
        self._rng = random.SystemRandom()  # sample buttons: OS randomness
        self._player = None
        self.setWindowTitle("Settings")
        from dudecmd.ui.access import TEXT_SIZES, access

        factor = TEXT_SIZES.get(access(self.cfg).get("text_size", "normal"), 1.0)
        width = round(880 + (factor - 1.0) * 400)
        screen = (parent.screen() if parent is not None else None) or self.screen()
        if screen is not None:
            width = min(width, screen.availableGeometry().width() - 40)
        self.resize(width, 680)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        body = QHBoxLayout()
        body.setSpacing(0)
        side = QWidget()
        side.setObjectName("settingsSide")
        sl = QVBoxLayout(side)
        sl.setContentsMargins(10, 12, 6, 10)
        sl.setSpacing(8)
        self.search = QLineEdit()
        self.search.setObjectName("settingsSearch")
        self.search.setPlaceholderText("Search settings")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(theme_icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.textChanged.connect(self._search)
        sl.addWidget(self.search)
        self.nav = SettingsNav()
        self.nav.setIconSize(icon_size(QSize(17, 17)))  # beside the page names, at text size
        sl.addWidget(self.nav, 1)
        self.stack = QStackedWidget()
        body.addWidget(side)
        body.addWidget(self.stack, 1)
        outer.addLayout(body, 1)

        foot = QHBoxLayout()
        foot.setContentsMargins(22, 10, 22, 14)
        foot.setSpacing(8)
        self.reset_btn = LinkButton(
            "Reset This Page",
            "Puts this page back the way NOVA starts out.",
        )
        self.reset_btn.clicked.connect(self.reset_page)
        foot.addWidget(self.reset_btn)
        foot.addStretch(1)
        self.saved_note = label("", "warnText")  # only when Close is held up
        self.saved_note.setVisible(False)
        foot.addWidget(self.saved_note)
        self.close_btn = QPushButton("Close")
        self.close_btn.setAutoDefault(False)  # Enter in a field never closes Settings
        self.close_btn.clicked.connect(self.accept)
        foot.addWidget(self.close_btn)
        self._autosave = QTimer(self)
        self._autosave.setSingleShot(True)
        self._autosave.setInterval(self.SAVE_AFTER_MS)
        self._autosave.timeout.connect(self.save_now)
        self._close_tried = False
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setObjectName("footLine")
        outer.addWidget(line)
        outer.addLayout(foot)

        from dudecmd.ui.access_page import AccessPage
        from dudecmd.ui.headtrack_page import HeadTrackPage

        self.access_page = AccessPage(self)
        self.headtrack_page = HeadTrackPage(self)
        builders = {
            "General": self._general,
            "Hotkeys": self._hotkeys,
            "Voice": self._voice,
            "Sound": self._sound,
            "Commands": self._commands,
            "Overlays": self._overlay,
            "Macro Pad": self._streamdeck,
            "Head Tracking": self.headtrack_page.build,
            "Accessibility": self.access_page.build,
        }
        # Only the page you open is built straight away; the rest follow one at a time
        # once the window is up, or the moment you click one.
        self._builders = [(name, builders[name]) for name, _icon in PAGES]
        self.pages: dict[str, int] = {}
        self.subs: dict[str, QWidget] = {}  # sub-page name -> its scroll area
        self._sub_parent: dict[str, str] = {}
        self._rows: dict[str, list[tuple[SettingRow, str]]] = {}  # page -> (row, where)
        self._built: set[int] = set()
        for i, (name, icon) in enumerate(PAGES):
            self.pages[name] = i
            self.stack.addWidget(QWidget())  # a stand-in until the page is built
            self.nav.addItem(name).setIcon(0, theme_icon(icon))
        for old, new in OLD_NAMES.items():
            self.pages[old] = self.pages[new]
        self.results = QListWidget()
        self.results.setObjectName("searchResults")
        self.results.itemActivated.connect(self._go_to_result)
        self.results.itemClicked.connect(self._go_to_result)
        res_page, rl = page("Results")
        self.results_count = label("", "subtitle")
        rl.addWidget(self.results_count)
        rl.addWidget(self.results, 1)
        self.results_page = res_page
        self.stack.addWidget(res_page)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.setIndentation(0)
        fm = self.nav.fontMetrics()
        side.setFixedWidth(max(210, max(fm.horizontalAdvance(n) for n, _ in PAGES) + 120))
        from dudecmd.ui.access import reduce_motion

        if reduce_motion(self.cfg):
            self.nav.slide_ms = 0
        start = self.pages.get(SUB_PAGES.get(start_page or "", start_page or ""), 0)
        self.build_page(start)
        self.nav.prepare = self.build_page
        self.nav.currentRowChanged.connect(self._open_page)
        self.nav.setCurrentRow(start)
        if start_page in SUB_PAGES:  # a page inside a page, like "Notes": built by now
            self.open_sub(start_page)
        self._fill = QTimer(self)  # started once the window is on screen
        self._fill.setInterval(10)
        self._fill.timeout.connect(self._build_next)
        # Windows shows a new window as a blank white box until its first frame is drawn,
        # so the window stays see-through until that frame is ready, then fades in.
        self._shown = False
        self._fade = None
        self.setWindowOpacity(0.0)
        self._ready = True

    def showEvent(self, e) -> None:  # noqa: N802 - Qt override
        super().showEvent(e)
        if not self._shown:
            self._shown = True
            QTimer.singleShot(0, self._reveal)
        else:
            self._fill_rest()
        if timer := self.__dict__.get("_sd_timer"):  # hasattr would build every page
            timer.start()

    def hideEvent(self, e) -> None:  # noqa: N802 - Qt override
        # A closed window builds nothing more and stops checking on the macro pads.
        super().hideEvent(e)
        self._fill.stop()
        if timer := self.__dict__.get("_sd_timer"):
            timer.stop()

    def _reveal(self) -> None:
        from PySide6.QtCore import QEasingCurve, QPropertyAnimation

        self.nav.setFocus()  # not the search box: typing there hides the page

        from dudecmd.ui.access import reduce_motion

        self.repaint()  # the first frame, drawn now while nobody can see it
        if reduce_motion(self.cfg):
            self.setWindowOpacity(1.0)
        else:
            self._fade = QPropertyAnimation(self, b"windowOpacity", self)
            self._fade.setDuration(120)
            self._fade.setStartValue(0.0)
            self._fade.setEndValue(1.0)
            self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._fade.finished.connect(self._fill_rest)
            self._fade.start()
            QTimer.singleShot(400, self, self._opaque)  # never left invisible
            return
        self._fill_rest()

    def _opaque(self) -> None:
        self.setWindowOpacity(1.0)
        self._fill_rest()

    def _fill_rest(self) -> None:
        """Build the pages not built yet, one at a time, while the window is open."""
        if (
            self.isVisible()
            and not self._fill.isActive()
            and len(self._built) < len(self._builders)
        ):
            self._fill.start()

    # -- pages, built as they're needed --
    def build_page(self, row: int) -> None:
        if row in self._built or not 0 <= row < len(self._builders):
            return
        self._built.add(row)
        name, build = self._builders[row]
        self._building = name
        area = scrolled(build())
        old = self.stack.widget(row)
        self.stack.insertWidget(row, area)
        self.stack.removeWidget(old)
        old.deleteLater()
        self._collect_rows(name, area.widget(), name)
        self._watch(area.widget())
        # Its group headings, listed under the page's name behind a small arrow.
        self.nav.add_page_sections(self.stack, row)
        if name == "Voice":
            self._show_mode()

    def _collect_rows(self, page_name: str, w: QWidget, where: str) -> None:
        rows = self._rows.setdefault(page_name, [])
        for r in w.findChildren(SettingRow):
            if r.name:
                rows.append((r, where))

    def _sub(self, name: str, widget: QWidget) -> None:
        """A page of its own, opened from a row with › on page `self._building`."""
        parent = self._building
        area = scrolled(widget)
        old = self.subs.get(name)
        if old is not None:
            i = self.stack.indexOf(old)
            self.stack.insertWidget(i, area)
            self.stack.removeWidget(old)
            old.deleteLater()
        else:
            self.stack.addWidget(area)
        self.subs[name] = area
        self._sub_parent[name] = parent
        self._collect_rows(parent, widget, f"{parent} › {name}")
        self._watch(widget)

    def _watch(self, root: QWidget) -> None:
        """Save soon after anything on a page changes. Connected once the page is
        built, so filling it in doesn't count; saving the same settings again is
        skipped."""
        from PySide6.QtWidgets import QAbstractButton, QAbstractSpinBox

        soon = self._autosave.start
        for w in root.findChildren(QWidget):
            if isinstance(w, QAbstractButton):
                if w.isCheckable():
                    w.toggled.connect(lambda *_a: soon())
            elif isinstance(w, QComboBox):
                w.currentIndexChanged.connect(lambda *_a: soon())
            elif isinstance(w, QAbstractSpinBox):
                if hasattr(w, "valueChanged"):
                    w.valueChanged.connect(lambda *_a: soon())
            elif isinstance(w, QSlider):
                w.valueChanged.connect(lambda *_a: soon())
            elif isinstance(w, QLineEdit):
                if not isinstance(w.parent(), (QAbstractSpinBox, QComboBox)):
                    w.textChanged.connect(lambda *_a: soon())
            elif isinstance(w, QListWidget):
                m = w.model()
                for sig in (m.rowsInserted, m.rowsRemoved, m.rowsMoved, m.dataChanged):
                    sig.connect(lambda *_a: soon())
            for name in ("changed", "picked"):  # the app's own widgets
                sig = getattr(type(w), name, None)
                if isinstance(sig, Signal):
                    getattr(w, name).connect(lambda *_a: soon())

    def open_sub(self, name: str) -> None:
        parent = OLD_NAMES.get(name, name)
        self.build_page(self.pages.get(self._sub_parent.get(name, parent), 0))
        area = self.subs.get(name)
        if area is None:
            return
        if self.nav.currentRow() != self.pages[self._sub_parent[name]]:
            self.nav.setCurrentRow(self.pages[self._sub_parent[name]])
        self.stack.setCurrentWidget(area)
        area.verticalScrollBar().setValue(0)

    def ensure_all(self) -> None:
        """Build every page (before reading the settings back, for example)."""
        for r in range(len(self._builders)):
            self.build_page(r)
        if hasattr(self, "_fill"):
            self._fill.stop()

    def _build_next(self) -> None:
        left = [r for r in range(len(self._builders)) if r not in self._built]
        if not left:
            self._fill.stop()
            return
        self.build_page(left[0])

    def _open_page(self, row: int) -> None:
        self.build_page(row)
        if self.search.text():
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
        self.stack.setCurrentIndex(row)
        self.reset_btn.setVisible(True)

    def current_page(self) -> str:
        return self._builders[max(0, self.nav.currentRow())][0]

    def __getattr__(self, name: str):
        # A setting on a page that isn't built yet: build the rest, then look again.
        d = self.__dict__
        if name.startswith("__") or not d.get("_ready") or len(d["_built"]) == len(d["_builders"]):
            raise AttributeError(name)
        self.ensure_all()
        return getattr(self, name)

    def _group(self, lay: QVBoxLayout, title: str) -> SettingsGroup:
        g = SettingsGroup(title, lay.parentWidget())
        lay.addWidget(g)
        return g

    # -- search --
    def _search(self, text: str) -> None:
        words = text.lower().split()
        if not words:
            self.stack.setCurrentIndex(max(0, self.nav.currentRow()))
            self.reset_btn.setVisible(True)
            return
        self.ensure_all()
        self.results.clear()
        hits = []
        for page_name, _icon in PAGES:
            for r, where in self._rows.get(page_name, []):
                group = getattr(r, "group", None)
                gt = group.title if group is not None else ""
                hay = " ".join((r.name, r.hint(), r.keywords, gt, where)).lower()
                if not all(w in hay for w in words):
                    continue
                # Best first: the words in the setting's name, then in what it's about,
                # then only in the page or group it sits in.
                name = r.name.lower()
                about = f"{name} {r.hint()} {r.keywords}".lower()
                rank = (
                    0
                    if all(w in name for w in words)
                    else 1
                    if all(w in about for w in words)
                    else 2
                )
                hits.append((rank, len(hits), r, where, gt))
        for _rank, _i, r, where, gt in sorted(hits, key=lambda h: h[:2]):
            place = f"{where} › {gt}" if gt else where
            it = QListWidgetItem(f"{r.name}\n{place}")
            it.setData(Qt.ItemDataRole.UserRole, r)
            self.results.addItem(it)
        n = self.results.count()
        self.results_count.setText(
            f"{n} setting{'' if n == 1 else 's'} for “{text.strip()}”"
            if n
            else "Nothing matches. Try another word."
        )
        self.stack.setCurrentWidget(self.results_page)
        self.reset_btn.setVisible(False)

    def _go_to_result(self, item: QListWidgetItem) -> None:
        r: SettingRow = item.data(Qt.ItemDataRole.UserRole)
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.reset_btn.setVisible(True)
        self.show_row(r)

    def show_row(self, r: SettingRow) -> None:
        """Open the page a row is on, scroll to it and light it up for a moment."""
        for sub, area in self.subs.items():
            if area.widget().isAncestorOf(r):
                self.open_sub(sub)
                break
        else:
            for i in range(len(PAGES)):
                area = self.stack.widget(i)
                if isinstance(area, QScrollArea) and area.widget().isAncestorOf(r):
                    if self.nav.currentRow() != i:
                        self.nav.setCurrentRow(i)
                    self.stack.setCurrentIndex(i)
                    break
        group = getattr(r, "group", None)
        if group is not None and not group.is_open():
            group.open_up()
            QApplication.processEvents()  # laid out first, so it scrolls to the right place
        area = self.stack.currentWidget()
        if isinstance(area, QScrollArea):
            area.ensureWidgetVisible(r, 0, 60)

        def light(on: bool) -> None:
            r.setProperty("found", on)
            r.style().unpolish(r)
            r.style().polish(r)

        light(True)
        QTimer.singleShot(1600, r, lambda: light(False))

    # -- Reset This Page --
    def reset_page(self) -> None:
        """Put the page on show back to how NOVA starts out, and save it."""
        from dudecmd.store.config import DEFAULTS

        shown = self.stack.currentWidget()
        kind = shown.widget().property("callout") if isinstance(shown, QScrollArea) else None
        if kind:
            self._reset_callout(kind)
            return
        name = self.current_page()
        c = self.result_config()
        for section, key in RESET.get(name, []):
            if key in DEFAULTS.get(section, {}):
                c.setdefault(section, {})[key] = copy.deepcopy(DEFAULTS[section][key])
        self.cfg = c
        row = self.pages[name]
        for sub, parent in list(self._sub_parent.items()):
            if parent == name:
                self._sub_parent.pop(sub)
        self._rows.pop(name, None)
        self._built.discard(row)
        self.build_page(row)
        self.stack.setCurrentIndex(row)
        self._autosave.start()

    # -- General --
    def _hotkeys(self) -> QWidget:
        """Every hotkey in one place: keys that work anywhere, even in the game."""
        w, lay = page("Hotkeys", "Keys that work anywhere, even while you play.")
        b = self.cfg["behavior"]

        g = self._group(lay, "Voice")
        g.row(
            "Push-to-talk keys",
            "Set on the Voice page, with how you talk to NOVA.",
            opens=lambda: self.nav_to("Voice"),
            keywords="push to talk ptt key hotkey",
        )

        g = self._group(lay, "Commands")
        self.abort_keys = TriggerList(
            self.service, b.get("abort_hotkeys") or [], HOTKEY_LIST_HEIGHT, compact=True
        )
        self.abort_row = g.row(
            "Abort hotkey", "", below=self.abort_keys, keywords="abort sequence stop key"
        )
        self.abort_warn = g.note(label("", "warnText", wrap=True))
        self.abort_warn.setVisible(False)
        self.abort_keys.changed.connect(self._abort_overlaps)
        self.mute_keys = TriggerList(
            self.service, b.get("mute_hotkeys") or [], HOTKEY_LIST_HEIGHT, compact=True
        )
        g.row(
            "Mute keys",
            "Switches voice commands off and on.",
            below=self.mute_keys,
            keywords="mute pause off",
        )
        g = self._group(lay, "Overlays")
        self.hide_keys = TriggerList(
            self.service, b.get("hide_overlay_hotkeys") or [], HOTKEY_LIST_HEIGHT, compact=True
        )
        g.row(
            "Hide overlays keys",
            "Hides every overlay, and brings them back.",
            below=self.hide_keys,
            keywords="hide all overlays screenshot stream",
        )

        self.focus_keys = TriggerList(
            self.service, b.get("overlay_focus_hotkeys") or [], HOTKEY_LIST_HEIGHT, compact=True
        )
        g.row(
            "Overlay Focus keys",
            "Lets you click and type in your notes, and again to go back to the game.",
            below=self.focus_keys,
            keywords="overlay focus notes edit click interactive",
        )
        self.board_keys = TriggerList(
            self.service, b.get("contract_board_hotkeys") or [], HOTKEY_LIST_HEIGHT, compact=True
        )
        g.row(
            "Contract Board keys",
            "Opens the Contract Board over the game, and closes it again.",
            below=self.board_keys,
            keywords="contract board hauling cargo hotkey",
        )
        self.price_keys = TriggerList(
            self.service, b.get("price_check_hotkeys") or [], HOTKEY_LIST_HEIGHT, compact=True
        )
        g.row(
            "UEX Lookup keys",
            "Opens UEX Lookup over the game, and closes it again.",
            below=self.price_keys,
            keywords="price check uex prices trade hotkey",
        )
        self.hotkey_warn = g.note(label("", "errorText", wrap=True))
        self.hotkey_warn.setVisible(False)
        self.mute_keys.changed.connect(self._abort_overlaps)
        self._abort_overlaps()
        lay.addStretch(1)
        return w

    def _general(self) -> QWidget:
        w, lay = page("General", "How NOVA starts, updates, and finds your game.")
        ui = self.cfg["ui"]

        g = self._group(lay, "Application")
        tray = "Keep running in system tray when closed"
        self.tray = Switch(tray, ui.get("minimize_to_tray", True))
        g.row(tray, "", self.tray, keywords="tray minimise minimize")
        self.startup = Switch(system.START_AT_LOGIN_LABEL, ui.get("start_with_windows", False))
        g.row(system.START_AT_LOGIN_LABEL, "", self.startup, keywords="startup log in")

        self._updates_group(lay)

        g = self._group(lay, "Star Citizen")
        self.channels = QListWidget()
        self.channels.setObjectName("keyList")
        self.channels.setMinimumHeight(110)
        for ch in self.cfg["channels"]:
            self.channels.addItem(ch)
        self.active = QComboBox()
        self.active.setMinimumWidth(FIELD_W)
        self.active_row = g.row("Active install", "", self.active, keywords="live ptu channel")
        self.active.currentIndexChanged.connect(lambda _i: self._active_changed())
        self.game_link_on = Switch(
            "Use Telemetry", bool((self.cfg.get("game_link") or {}).get("enabled", True))
        )
        g.row(
            "Use Telemetry",
            "Improves NOVA performance.",
            self.game_link_on,
            keywords="game link telemetry location scanning mode",
        )
        self.game_actions_on = Switch(
            "Use game actions", bool((self.cfg.get("game_link") or {}).get("actions", True))
        )
        g.row(
            "Use game actions",
            "Asks the game instead of pressing a key, where it can. Needs Game Telemetry "
            "Actions on in the game.",
            self.game_actions_on,
            keywords="game link telemetry actions trigger keybind press",
        )
        self.flight_log_on = Switch(
            "Flight Log", bool((self.cfg.get("flight_log") or {}).get("enabled", True))
        )
        g.row(
            "Flight Log",
            "Keeps your ships, places, landings, and earnings on this PC. Needs Use Telemetry.",
            self.flight_log_on,
            keywords="history sessions journal money earned auec",
        )
        self._starstrings_row(g)
        self.folders_row = g.row(
            "Game folders",
            "",
            opens=lambda: self.open_sub("Game Folders"),
            keywords="live ptu add folder data.p4k",
        )
        idx = self.service.index
        info = (
            f"{len(idx.actions)} actions loaded from {idx.channel}."
            if idx.actions
            else "Your keybinds haven't been loaded yet."
        )
        if self.service.index_error:
            info = f"Couldn't read your keybinds: {self.service.index_error}"
        for wmsg in idx.warnings:
            info += f"\n⚠ {wmsg}"
        reload = QPushButton("Refresh Binds")
        reload.clicked.connect(self._reload)
        row = g.row("Keybinds", info, reload, keywords="refresh reload binds")
        self.game_info = row.hint_label
        self.reuse_keys = Switch(
            "Reuse keys from other situations",
            (self.cfg.get("binds") or {}).get("reuse_across_situations", True),
        )
        g.row(
            "Reuse keys from other situations",
            "Suggested keybinds can share a key between flying, driving, and on foot, since "
            "you're never doing two at once.",
            self.reuse_keys,
            keywords="suggest keybind share situation context",
        )
        g.row(
            "Keybind backups",
            "Your keybinds from before NOVA last changed them, and the original.",
            opens=lambda: self.open_sub("Keybind Backups"),
            keywords="backup restore undo keybinds actionmaps",
        )
        self._fill_active()

        g = self._group(lay, "Your Files")
        links = []
        for text, path, tip in (
            ("Command Sets", sets_dir, str(user_files_root())),
            ("Settings", data_root, str(data_root())),
            ("Logs", lambda: data_root() / "logs", str(data_root() / "logs")),
        ):
            b_ = LinkButton(text, tip)
            b_.clicked.connect(lambda _=False, p=path: os.startfile(str(p())))  # noqa: S606
            links.append(b_)
        g.row("Open folder", f"Command sets are saved in {user_files_root()}.", *links)
        lay.addStretch(1)

        # Game Folders, a page of its own.
        sw, sl = page(
            "Game Folders",
            "Add your Star Citizen LIVE folder (the one with Data.p4k), and PTU too if you "
            "play it. Keybinds refresh on their own when you change them in the game.",
            back=("General", lambda: self.nav_to("General")),
        )
        add = QPushButton("Add Folder")
        add.clicked.connect(self._add_channel)
        rm = QPushButton("Remove")
        rm.clicked.connect(self._remove_channel)
        holder = QWidget()
        holder.setLayout(side_buttons(self.channels, add, rm))
        sl.addWidget(holder)
        self.folder_info = label("", "warnText", wrap=True)
        self.folder_info.setVisible(False)
        sl.addWidget(self.folder_info)
        sl.addStretch(1)
        self._sub("Game Folders", sw)

        # Keybind Backups, a page of its own.
        bw, bl = page(
            "Keybind Backups",
            "NOVA backs up your keybinds before it changes them. It keeps your "
            "original keybinds and the ones from before the latest change.",
            back=("General", lambda: self.nav_to("General")),
        )
        self.backup_list = QListWidget()
        self.backup_list.setObjectName("keyList")
        self.backup_list.setMinimumHeight(110)
        self.restore_btn = QPushButton("Restore")
        self.restore_btn.clicked.connect(self._restore_backup)
        self.backup_holder = QWidget()
        self.backup_holder.setLayout(side_buttons(self.backup_list, self.restore_btn))
        bl.addWidget(self.backup_holder)
        self.backup_info = label("", "muted", wrap=True)
        bl.addWidget(self.backup_info)
        bl.addStretch(1)
        self._sub("Keybind Backups", bw)
        self._fill_backups()
        return w

    def _backups(self):
        from dudecmd.binds.backups import Backups

        channel = self.cfg.get("active_channel")
        if not channel:
            return None
        return Backups(data_root() / "bind-backups" / Path(channel).name)

    def _fill_backups(self) -> None:
        from datetime import datetime

        self.backup_list.clear()
        b = self._backups()
        items = b.list() if b else []
        for it in items:
            when = datetime.fromisoformat(it.time).astimezone().strftime("%d %b %Y, %H:%M")
            text = f"{when}  ·  {'Original' if it.original else it.summary}"
            row = QListWidgetItem(text)
            row.setData(Qt.ItemDataRole.UserRole, it.file)
            self.backup_list.addItem(row)
        if items:
            self.backup_list.setCurrentRow(0)
        self.backup_info.setText(
            "" if items else "No backups yet. One is made the first time a keybind is added."
        )
        self.backup_info.setVisible(not items)
        self.backup_holder.setVisible(bool(items))  # no empty box with nothing to restore

    def _restore_backup(self) -> None:
        from dudecmd.binds.writer import WriteError, restore
        from dudecmd.importer.channel import ACTIONMAPS_REL

        item = self.backup_list.currentItem()
        b = self._backups()
        if item is None or b is None:
            return
        if system.game_running():
            self.backup_info.setText("Close Star Citizen first, so it doesn't write over them.")
            self.backup_info.setVisible(True)
            return
        if not confirm(
            self,
            "Restore Keybinds",
            "Your keybinds go back to this backup. Your current ones are backed up first, so "
            "you can change your mind.",
            "Restore",
        ):
            return
        target = Path(self.cfg["active_channel"]) / ACTIONMAPS_REL
        try:
            restore(target, b.folder / item.data(Qt.ItemDataRole.UserRole), b)
        except (WriteError, OSError) as exc:
            self.backup_info.setText(f"Couldn't restore them. {exc}")
        else:
            self.backup_info.setText("Restored. Your keybinds refresh in a moment.")
            self._fill_backups()
        self.backup_info.setVisible(True)

    def nav_to(self, name: str) -> None:
        if name == "Hotkeys" and "abort_warn" in self.__dict__:
            self._abort_overlaps()  # push-to-talk keys may have changed on Voice
        row = self.pages[name]
        if self.nav.currentRow() == row:
            self.stack.setCurrentIndex(row)
        else:
            self.nav.setCurrentRow(row)

    def _fill_active(self) -> None:
        want = self.active.currentData() or self.cfg.get("active_channel")
        self.active.blockSignals(True)
        self.active.clear()
        for i in range(self.channels.count()):
            path = self.channels.item(i).text()
            self.active.addItem(Path(path).name or path, path)
        i = self.active.findData(want) if want else -1
        if i < 0 and want:
            i = next(
                (j for j in range(self.active.count()) if str(want) in self.active.itemData(j)),
                -1,
            )
        if i >= 0:
            self.active.setCurrentIndex(i)
        self.active.blockSignals(False)
        self._active_changed()
        names = [self.active.itemText(j) for j in range(self.active.count())]
        self.folders_row.set_hint(", ".join(names) or "None yet. Add your LIVE folder.")

    def _active_changed(self) -> None:
        self.active_row.set_hint(self.active.currentData() or "")

    def _add_channel(self) -> None:
        from dudecmd.importer.channel import LIVE_HINT, resolve_channel, validate_channel

        folder = QFileDialog.getExistingDirectory(
            self, "Pick the LIVE folder (…\\StarCitizen\\LIVE)"
        )
        if not folder:
            return
        folder = resolve_channel(Path(folder))
        v = validate_channel(folder)
        if not v.ok:
            self.folder_info.setText("⚠ " + v.errors[0] + " " + LIVE_HINT)
            self.folder_info.setVisible(True)
            return
        self.folder_info.setVisible(False)
        folder = str(Path(folder))
        if not self.channels.findItems(folder, Qt.MatchFlag.MatchExactly):
            self.channels.addItem(folder)
        self._fill_active()
        self.active.setCurrentIndex(self.active.findData(folder))

    def _remove_channel(self) -> None:
        for it in self.channels.selectedItems():
            self.channels.takeItem(self.channels.row(it))
        self._fill_active()

    def _reload(self) -> None:
        self.game_info.setText("Refreshing your keybinds…")
        ch = self.active.currentData() or None

        def done(index, err):
            if err:
                self.game_info.setText(f"Couldn't read your keybinds: {err}")
            else:
                self.game_info.setText(f"{len(index.actions)} actions loaded from {index.channel}.")

        run_in_thread(lambda: self.service.import_index(ch), done)

    def _starstrings_row(self, g) -> None:
        """MrKraken's StarStrings, kept up to date in the LIVE folder. Off to start with."""
        from pathlib import Path

        from dudecmd import starstrings

        label = "Keep StarStrings up to date"
        self.starstrings_on = Switch(
            label, bool((self.cfg.get("starstrings") or {}).get("enabled", False))
        )
        self.starstrings_on.setToolTip(
            "MrKraken's clearer names for items, missions, and places. Installs the newest "
            "one after each patch, while Star Citizen is closed"
        )
        ch = self.cfg.get("active_channel")
        row = g.row(
            label,
            starstrings.status_text(Path(ch) if ch else None),
            self.starstrings_on,
            keywords="starstrings mrkraken global.ini strings names localization",
        )
        self.starstrings_info = row.hint_label
        watch = getattr(self.parent(), "starstrings", None)
        if watch is not None:

            def refresh() -> None:
                ch = self.service.config.get("active_channel")
                self.starstrings_info.setText(starstrings.status_text(Path(ch) if ch else None))

            def drop() -> None:
                try:
                    watch.changed.disconnect(refresh)
                except (RuntimeError, TypeError):
                    pass

            watch.changed.connect(refresh)
            self.destroyed.connect(drop)

    def _updates_group(self, lay: QVBoxLayout) -> None:
        from dudecmd import __version__
        from dudecmd.update import client

        g = self._group(lay, "Updates")
        self.check_updates = Switch(
            "Automatic updates", self.cfg.get("updates", {}).get("check_on_start", True)
        )
        self.check_updates.setToolTip(
            "Checks GitHub when NOVA starts. Nothing downloads until you click Update, "
            "and your commands and settings are kept."
        )
        self.update_button = QPushButton("Check Now")
        self.update_button.clicked.connect(self._update_step)
        buttons = [self.update_button]
        back = client.rollback_version() if client.install_root() else None
        if back:
            undo = QPushButton(f"Roll Back to {back}")
            undo.clicked.connect(self._roll_back)
            buttons.append(undo)
        row = g.row(
            "Automatic updates",
            f"You have version {__version__}.",
            *buttons,
            self.check_updates,
            keywords="check for updates version github roll back",
        )
        self.update_info = row.hint_label
        banner = getattr(self.parent(), "update_banner", None)
        if banner is not None:

            def drop() -> None:
                try:
                    banner.changed.disconnect(self._show_update)
                except (RuntimeError, TypeError):
                    pass

            banner.changed.connect(self._show_update)
            self.destroyed.connect(drop)
            self._show_update()
        self.show_whats_new = Switch(
            "Show what's new after each update", self.cfg.get("ui", {}).get("whats_new", True)
        )
        g.row("Show what's new after each update", "", self.show_whats_new)

    def _show_update(self) -> None:
        """Check Now turns into the next step of an update that was found: Update, Cancel,
        then Restart Now. The same steps as on the banner in the main window."""
        banner = self.parent().update_banner
        key, text = banner.step()
        self.update_button.setText(text or "Check Now")
        primary = "primary" if key in ("update", "restart") else ""
        if self.update_button.objectName() != primary:
            self.update_button.setObjectName(primary)
            self.update_button.style().unpolish(self.update_button)
            self.update_button.style().polish(self.update_button)
        if key:
            said = banner.text.text()
            if key == "cancel":
                said += f" {banner.bar.value() // 10}%"
            self.update_info.setText(said)

    def _update_step(self) -> None:
        banner = getattr(self.parent(), "update_banner", None)
        key = banner.step()[0] if banner is not None else ""
        if not key:
            self._check_now()
            return
        if key == "restart":
            self.reject()  # saves; stays open if something needs fixing first
            if self.isVisible():
                return
        banner.buttons[key].click()

    def _check_now(self) -> None:
        from dudecmd.update import client

        banner = getattr(self.parent(), "update_banner", None)
        if client.install_root() is None or banner is None:
            self.update_info.setText("Updates only work in the installed app.")
            return
        self.update_info.setText("Checking for updates…")
        banner.check(silent=False, report=self.update_info.setText)

    def _roll_back(self) -> None:
        from dudecmd.update import client

        back = client.rollback_version()
        root = client.install_root()
        if not back or root is None:
            return
        if not confirm(
            self,
            "Roll Back",
            f"Go back to version {back}? NOVA will restart, and your commands "
            "and settings stay as they are.",
            "Roll Back",
        ):
            return
        try:
            client.launch_updater(client.prepare_rollback(root), root)
        except Exception as exc:
            self.update_info.setText(f"Couldn't roll back: {exc}")
            return
        self.reject()
        win = self.parent()
        if win is not None and hasattr(win, "quit_app"):
            win.quit_app()

    @staticmethod
    def _select(combo: QComboBox, value) -> None:
        if value is None:
            combo.setCurrentIndex(0)
            return
        i = combo.findData(value)
        if i < 0:
            for j in range(combo.count()):
                if combo.itemData(j) and value.lower() in str(combo.itemData(j)).lower():
                    i = j
                    break
        if i < 0:
            combo.addItem(f"{value} (not connected)", value)
            i = combo.count() - 1
        combo.setCurrentIndex(i)

    # -- Voice --
    def _talk_keys(self) -> list[str]:
        return [trigger_label(t) for t in self.triggers.texts()]

    def _voice(self) -> QWidget:
        from dudecmd.speech.engine import available_tiers
        from dudecmd.ui.widgets.discord_tip import DiscordTip, Keycap

        w, lay = page("Voice", "How you give commands and how closely NOVA listens.")
        p = self.cfg["push_to_talk"]

        g = self._group(lay, "How You Talk")
        self.mode_seg = Segments(
            [(PTT, "Push-to-Talk"), (OPEN, "Open Mic"), (VOICE, "Voice Activated")]
        )
        self.mode_cards = self.mode_seg.buttons
        holder = QWidget()
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(8)
        hl.addWidget(self.mode_seg)
        self.mode_hint = label("", "rowHint", wrap=True)
        hl.addWidget(self.mode_hint)
        g.add(SettingRow("", below=holder))
        self.mode_seg.picked.connect(lambda _k: self._show_mode())

        # Push-to-Talk: used with Push-to-Talk, and with Voice Activated to skip the wake
        # phrase.
        self.ptt_group = g = self._group(lay, "Push-to-Talk")
        self.triggers = TriggerList(self.service, p["triggers"], KEY_LIST_HEIGHT)
        g.row(
            "Push-to-talk keys",
            "Keys, mouse buttons, or joystick buttons.",
            below=self.triggers,
            keywords="caps lock hotkey trigger",
        )
        for r in self.access_page.talk_rows():
            g.add(r)
        self.discord_tip = DiscordTip(self._talk_keys())
        self.triggers.changed.connect(lambda: self.discord_tip.set_keys(self._talk_keys()))
        g.add(SettingRow("", below=self.discord_tip))

        # Open Mic: also Voice Activated, which adds the wake phrase.
        self.open_group = g = self._group(lay, "Open Mic")
        self.wake = _width(
            ChipField(
                list(p.get("wake_phrases") or []),
                "Add a wake phrase",
                "Type a wake phrase, like “NOVA”, and press Enter",
            ),
            CHIPS_W,
        )
        self.wake_row = g.row(
            "Wake phrases",
            "Say one first: “NOVA, landing gear”.",
            self.wake,
            keywords="hotword voice activated",
        )
        self.wake_grace = QSpinBox()
        self.wake_grace.setRange(2, 30)
        self.wake_grace.setSuffix(" s")
        self.wake_grace.setValue(round(float(p.get("wake_grace_s") or 6.0)))
        self.wake_grace.setToolTip(
            "After the wake phrase, or a command it didn't catch, you have this long to say "
            "the command without the wake phrase."
        )
        self.grace_row = g.row("Listen after wake phrase", "", _width(self.wake_grace, NUMBER_W))
        self.om_ptt = Switch("Push-to-talk skips wake phrase", bool(p.get("open_mic_ptt", True)))
        self.om_ptt.setToolTip(
            "Hold your push-to-talk key to give a command without the wake phrase, or tap it "
            "once and say the command after the tone."
        )
        self.om_ptt_row = g.row("Push-to-talk skips wake phrase", "", self.om_ptt)
        own = p.get("open_mic_triggers")
        self._om_keys: list[str] | None = list(own) if own else None
        self.om_key = Keycap()
        self.om_change = LinkButton("Change")
        self.om_change.clicked.connect(self._om_pick)
        self.om_same = LinkButton(
            "Use Push-to-Talk Key", "Go back to using your push-to-talk key here."
        )
        self.om_same.clicked.connect(self._om_use_main)
        self.override_row = g.row(
            "Skip key", "", self.om_key, self.om_change, self.om_same, keywords="override"
        )
        self.om_note = self.override_row.hint_label
        self.om_row = self.override_row
        self.open_mic_history = Switch(
            "Record open mic inputs in Diagnostics", bool(p.get("open_mic_history"))
        )
        g.row(
            "Record open mic inputs in Diagnostics",
            "Everything it hears, not only the commands it runs.",
            self.open_mic_history,
            keywords="log history heard",
        )
        self.history_keep = Segments([("session", "This Session Only"), ("always", "Always")])
        keep = "always" if p.get("open_mic_history_keep") == "always" else "session"
        self.history_keep.buttons[keep].setChecked(True)
        self.history_keep_row = g.row(
            "Keep recording",
            "This Session Only turns it off the next time NOVA starts.",
            self.history_keep,
            keywords="log history",
        )
        self.history_keep.setEnabled(self.open_mic_history.isChecked())
        self.open_mic_history.toggled.connect(self.history_keep.setEnabled)
        self.wake_warn = g.note(label("", "warnText", wrap=True))
        self.wake_warn.setVisible(False)
        self.wake.changed.connect(self._check_wake)
        self._check_wake()
        self.om_ptt.toggled.connect(lambda _on: self._om_refresh())
        self.triggers.changed.connect(self._om_refresh)
        self.triggers.changed.connect(self._abort_overlaps)
        self._om_refresh()

        g = self._group(lay, "Recognition")
        self.tier = QComboBox()
        for t in available_tiers() or ["standard"]:
            self.tier.addItem(TIER_TEXT.get(t, t).split(" – ")[0], t)
            self.tier.setItemData(
                self.tier.count() - 1, TIER_TEXT.get(t, t), Qt.ItemDataRole.ToolTipRole
            )
        self._select(self.tier, self.cfg["recognition"]["tier"])
        self.tier.setToolTip(
            "Light is quickest and handles short phrases well. Standard and Accurate catch a "
            "little more but take longer."
        )
        bench = LinkButton("Speed Test", "See how quickly your PC turns speech into text")
        bench.clicked.connect(self._bench)
        row = g.row(
            "Speech model",
            "Light is fastest and suits most people.",
            bench,
            _width(self.tier, 140),
            keywords="light standard accurate tier",
        )
        self.bench_result = row.hint_label
        self.sens = QComboBox()
        for k, v in SENS_TEXT.items():
            self.sens.addItem(v.split(" – ")[0], k)
            self.sens.setItemData(self.sens.count() - 1, v, Qt.ItemDataRole.ToolTipRole)
        self._select(self.sens, self.cfg["recognition"]["sensitivity"])
        self.sens.setToolTip(
            "How close your words must be to one of your commands. Loose forgives small "
            "slips, and Strict asks you to repeat yourself more often."
        )
        g.row("Match strictness", "", _width(self.sens, 140), keywords="sensitivity loose strict")
        self.fillers = _width(
            ChipField(
                self.cfg["recognition"]["fillers"],
                "Add a word",
                "Type a word to skip, like “uh”, and press Enter",
                lower=True,
            ),
            CHIPS_W,
        )
        g.row(
            "Filler words",
            "Skipped, so “uh, landing gear please” still works.",
            self.fillers,
            keywords="ignore words",
        )

        g = self._group(lay, "Abort")
        go = LinkButton("Settings › Hotkeys", "Set your Abort Hotkey")
        go.clicked.connect(lambda: self.show_row(self.abort_row))
        g.row("Abort hotkey", "Set on the Hotkeys page, with the other hotkeys.", go)
        self.voice_abort = Switch(
            "Voice abort", bool(self.cfg["behavior"].get("voice_abort", True))
        )
        g.row("Voice abort", "Say a phrase to stop a running sequence.", self.voice_abort)
        self.abort_phrases = _width(
            ChipField(
                list(self.cfg["behavior"].get("abort_phrases") or []),
                "Add a phrase",
                "Type a phrase, like “cancel”, and press Enter",
            ),
            CHIPS_W,
        )
        g.row("Abort phrases", "", self.abort_phrases)
        self.voice_abort.toggled.connect(self.abort_phrases.setEnabled)
        self.abort_phrases.setEnabled(self.voice_abort.isChecked())
        lay.addStretch(1)

        # The settings behind the mode buttons: Open Mic, and a wake phrase on top of it.
        self.open_mic = QCheckBox()
        self.open_mic.setVisible(False)
        self.open_mic.setChecked(bool(p.get("open_mic")))
        self.wake_on = QCheckBox()
        self.wake_on.setVisible(False)
        self.wake_on.setChecked(talk_mode(self.cfg) == VOICE)
        self.open_mic.toggled.connect(lambda _on: self._sync_mode())
        self.wake_on.toggled.connect(lambda _on: self._sync_mode())
        self._sync_mode()
        return w

    def mode(self) -> str:
        if not self.open_mic.isChecked():
            return PTT
        return VOICE if self.wake_on.isChecked() else OPEN

    def set_mode(self, mode: str) -> None:
        self.mode_cards[mode].setChecked(True)

    def _picked(self) -> str:
        return next((k for k, m in self.mode_cards.items() if m.isChecked()), PTT)

    def _sync_mode(self) -> None:
        """Pick the button that matches the settings, then show that mode's groups."""
        self.mode_cards[self.mode()].setChecked(True)
        self._show_mode()

    def _show_mode(self) -> None:
        picked = self._picked()
        if picked != self.mode():
            self.open_mic.blockSignals(True)
            self.wake_on.blockSignals(True)
            self.open_mic.setChecked(picked != PTT)
            self.wake_on.setChecked(picked == VOICE)
            self.open_mic.blockSignals(False)
            self.wake_on.blockSignals(False)
        self.mode_hint.setText({PTT: PTT_TEXT, OPEN: OPEN_TEXT, VOICE: VOICE_TEXT}[picked])
        # Push-to-talk keys work in Push-to-Talk and Voice Activated; Open Mic's group in
        # Open Mic and Voice Activated. A group the mode doesn't use is grayed out.
        self.ptt_group.set_dim(picked == OPEN, "Not available with Open Mic mode")
        self.open_group.set_dim(picked == PTT, "Not available with Push-to-Talk mode")
        for r in (self.wake_row, self.grace_row, self.om_ptt_row, self.override_row):
            r.setVisible(picked != OPEN)
            r.setEnabled(picked == VOICE)
        self._om_refresh()

    def _om_refresh(self) -> None:
        """The skip key: the push-to-talk key unless it has one of its own."""
        main = self.triggers.texts()
        keys = self._om_keys or main
        self.om_key.set_text(trigger_label(keys[0]) if keys else "")
        self.om_key.setVisible(bool(keys))
        self.override_row.setEnabled(self.om_ptt.isChecked() and self._picked() == VOICE)
        self.om_same.setVisible(bool(self._om_keys))
        if self._om_keys:
            usual = ", ".join(trigger_label(t) for t in main) or "not set"
            text = f"Only used in Voice Activated. Your push-to-talk key is still {usual}."
        elif main:
            text = "Your push-to-talk key. Change it to use another one here."
        else:
            text = "No key is set yet."
        self.override_row.set_hint(text)

    def _om_use_main(self) -> None:
        self._om_keys = None
        self._om_refresh()

    def _om_pick(self) -> None:
        dlg = TriggerDialog(
            self,
            "Skip Key",
            "Press the key or button you want to hold to skip the wake phrase.",
        )
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_text:
            return
        self.set_open_mic_key(dlg.result_text)

    def set_open_mic_key(self, text: str, choice: str | None = None) -> None:
        """Use text as the skip key. If it isn't the usual push-to-talk key, ask: a
        separate key just for Voice Activated, or the new push-to-talk key everywhere?
        (choice "separate" / "everywhere" skips the question, for tests.)"""
        main = self.triggers.texts()
        if not main or text in main:  # nothing to keep apart: it is the push-to-talk key
            if not main:
                self.triggers.add_text(text)
            self._om_keys = None
            self._om_refresh()
            return
        if choice is None:
            choice = self._ask_separate(text, main)
        if choice == "separate":
            self._om_keys = [text]
        elif choice == "everywhere":
            for _ in range(self.triggers.list.count()):
                self.triggers.list.takeItem(0)
            self.triggers.add_text(text)
            self._om_keys = None
        self._om_refresh()

    def _ask_separate(self, text: str, main: list[str]) -> str:
        new = trigger_label(text)
        usual = ", ".join(trigger_label(t) for t in main)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Use a Separate Key?")
        box.setText(f"Use {new} as a separate skip key?")
        box.setInformativeText(
            f"Your push-to-talk key is {usual}.\n\n"
            f"Separate Key: {new} skips the wake phrase in Voice Activated, and {usual} "
            "stays your push-to-talk key.\n\n"
            f"Use Everywhere: {new} replaces {usual} as your push-to-talk key."
        )
        sep = box.addButton("Separate Key", QMessageBox.ButtonRole.AcceptRole)
        every = box.addButton("Use Everywhere", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(sep)
        box.exec()
        clicked = box.clickedButton()
        return "separate" if clicked is sep else "everywhere" if clicked is every else ""

    def _bench(self) -> None:
        from dudecmd.speech.benchmark import SLOW_MS, load_wav, sample_path

        if self.service.pipeline is None:
            self.bench_result.setText("The speech model is still loading.")
            return
        audio = load_wav(sample_path())
        self.bench_result.setText("Testing. This takes a few seconds…")
        times: list[float] = []
        self._qt = QtCall()

        def got(t, _m):
            times.append(t.decode_ms)
            if len(times) < 3:
                self.service.pipeline.probe(audio, got)
                return
            best = min(times)
            ok = best <= SLOW_MS
            tier = self.service.engine.tier
            msg = f"{tier.title()} takes about {best:.0f} ms per command. " + (
                "That's nice and quick." if ok else "That's slow, so Light may feel better."
            )
            self._qt.call(lambda: self.bench_result.setText(msg))

        self.service.pipeline.probe(audio, got)

    def _check_wake(self, *_args) -> None:
        """Warn when the wake phrase is too short or clashes with a command phrase."""
        from dudecmd.matching.normalize import normalize

        commands = [
            normalize(ph, ())
            for phrases in self.service.commands.phrases().values()
            for ph in phrases
        ]
        text = ""
        for typed in self.wake.values():
            wake = normalize(typed, ())
            clash = next((c for c in commands if c == wake or c.startswith(wake + " ")), None)
            if clash:
                text = (
                    f"⚠ “{clash}” is a command that starts like “{typed}”. Pick a wake "
                    "phrase nothing else starts with."
                )
                break
            if len(wake) < 5:
                text = (
                    f"⚠ Very short wake phrases like “{typed}” get triggered by accident. Two "
                    "words, or one longer word, work best."
                )
        self.wake_warn.setText(text)
        self.wake_warn.setVisible(bool(text))

    # -- Sound --
    def _sound(self) -> QWidget:
        from dudecmd.feedback.custom import is_custom
        from dudecmd.feedback.packs import discover_packs
        from dudecmd.feedback.player import list_output_devices
        from dudecmd.speech.capture import list_input_devices

        w, lay = page("Sound", "Your microphone, your speakers, and what NOVA says back.")
        fb = self.cfg["feedback"]

        g = self._group(lay, "Devices")
        self.mic = DeviceBox()
        self.mic.addItem(DEFAULT, None)
        for d in list_input_devices():
            self.mic.addItem(d.name, d.name)
        self._select(self.mic, self.cfg["audio"]["input_device"])
        fit_devices(self.mic)
        self.meter = LevelMeter(lambda: self.service.mic.buffer.level if self.service.mic else 0)
        self.meter.setMaximumWidth(SLIDER_W)
        g.row("Microphone", self.meter, self.mic, keywords="mic input level headset")
        self.speaker = DeviceBox()
        self.speaker.addItem(DEFAULT, None)
        for _i, n in list_output_devices():
            self.speaker.addItem(n, n)
        self._select(self.speaker, self.cfg["audio"]["output_device"])
        fit_devices(self.speaker)
        g.row("Audio Output", "", self.speaker, keywords="speakers headphones play through")

        g = self._group(lay, "Replies")
        self.pack = VoicePicker()
        self.pack.setMinimumWidth(FIELD_W)
        self._packs = {pk.name: pk for pk in discover_packs()}
        self.pack.set_voices(list(self._packs.values()), is_custom)
        self.pack.set_current(fb["pack"], quiet=True)
        play = LinkButton("Play", "Plays a random line from this voice")
        set_icon(play, "play")
        play.clicked.connect(lambda: self._sample(None))
        self.reply_row = g.row("Reply voice", "", play, self.pack, keywords="voice pack samples")
        self.sample_info = self.pack_info = self.reply_row.hint_label
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(int(fb["volume"] * 100))
        g.row("Volume", "", _width(self.volume, SLIDER_W))
        # "Didn't catch that" at its own volume. Until you move it, it follows Volume.
        self.repeat_volume = QSlider(Qt.Orientation.Horizontal)
        self.repeat_volume.setRange(0, 100)
        rv = fb.get("repeat_volume")
        self.repeat_volume.setValue(int((fb["volume"] if rv is None else rv) * 100))
        self._repeat_linked = rv is None
        self.volume.valueChanged.connect(self._volume_moved)
        self.repeat_volume.sliderMoved.connect(lambda _v: setattr(self, "_repeat_linked", False))
        g.row(
            "Miss volume",
            "Volume for failed commands.",
            _width(self.repeat_volume, SLIDER_W),
            keywords="repeat didn't catch that",
        )
        self.make_voice = QPushButton("Make a Voice")
        set_icon(self.make_voice, "plus")
        self.make_voice.setToolTip("Make a voice from your own recordings or sound clips")
        self.make_voice.clicked.connect(lambda: self._edit_voice(None))
        self.edit_voice = QPushButton("Edit Voice")
        self.edit_voice.clicked.connect(lambda: self._edit_voice(self._own_pick()))
        self.voices_row = g.row(
            "Custom Voices",
            "Provide your own voice lines.",
            self.edit_voice,
            self.make_voice,
            keywords="custom voices make a voice recordings your own lines upload sounds",
        )

        g = self._group(lay, "When to Speak")
        self.confirmed_on = Switch("A command is recognized", fb["confirmed_on"])
        g.row("A command is recognized", "", self.confirmed_on)
        self.aborted_on = Switch("A sequence or hold is aborted", fb["aborted_on"])
        g.row("A sequence or hold is aborted", "", self.aborted_on)
        self.repeat_on = Switch("A command isn't understood", fb["repeat_on"])
        g.row("A command isn't understood", "", self.repeat_on)
        self.unavailable_on = Switch("A command has no keybind", fb["unavailable_on"])
        g.row("A command has no keybind", "", self.unavailable_on)

        from dudecmd.telemetry.callouts import GUIDE_VOICE, KINDS, NOTICES

        g = self.callouts_group = self._group(lay, "Callouts (Experimental)")
        self.guide_play = LinkButton("Play", "Plays a random callout")
        set_icon(self.guide_play, "play")
        self.guide_play.clicked.connect(lambda _c=False: self._sample_callout())
        g.add_action(self.guide_play)
        self.guide_use = QPushButton(f"Use {GUIDE_VOICE}")
        self.guide_use.setToolTip(f"Makes {GUIDE_VOICE} your reply voice and turns callouts on")
        self.guide_use.clicked.connect(self._use_guide)
        g.add_action(self.guide_use)
        g.row(
            "What your voice tells you as you play",
            "Needs Use Telemetry on here, and Game Telemetry set to Yes in the game.",
            keywords="callouts announcements alerts companion C-H4L",
        )
        on = fb.get("callouts") or {}
        self.callout_switches = {}
        # What was changed on the callouts' own pages. Those pages are built when opened.
        self._callout_notices = dict(fb.get("callout_notices") or {})
        self._callout_times = dict(fb.get("callout_times") or {})
        for key, name, hint in KINDS:
            s = self.callout_switches[key] = Switch(name, bool(on.get(key, True)))
            inside = " ".join(n.name for n in NOTICES if n.kind == key)
            g.row(
                name,
                hint,
                s,
                opens=lambda _c=False, k=key: self._open_callout(k),
                keywords=f"callout warning alert voice notification time repeat {inside}",
            )
        lay.addStretch(1)

        self.pack.changed.connect(self._pack_changed)
        self._pack_changed()
        return w

    def _volume_moved(self, v: int) -> None:
        if self._repeat_linked:
            self.repeat_volume.setValue(v)

    def _own_pick(self):
        """The picked reply voice, if it's one you made."""
        from dudecmd.feedback.custom import is_custom

        pk = self._packs.get(self.pack.current() or "")
        return pk if pk is not None and is_custom(pk) else None

    def _reload_packs(self, select: str | None = None) -> None:
        from dudecmd.feedback.custom import is_custom
        from dudecmd.feedback.packs import discover_packs

        keep = select or self.pack.current()
        self._packs = {pk.name: pk for pk in discover_packs()}
        self.pack.set_voices(list(self._packs.values()), is_custom)
        if keep not in self._packs:  # deleted: back to the saved voice, or any
            saved = self.cfg["feedback"].get("pack")
            keep = saved if saved in self._packs else next(iter(self._packs), None)
        self.pack.set_current(keep, quiet=True)
        self._pack_changed()

    def _edit_voice(self, pack) -> None:
        """Make a voice (`pack` None) or edit one of yours. A saved voice becomes the
        reply voice; Save at the bottom keeps it."""
        from dudecmd.ui.voice_editor import VoiceEditor

        dlg = VoiceEditor(self, pack)
        if not dlg.exec():
            return
        if dlg.deleted:
            self._reload_packs()
        elif dlg.saved_name:
            self._reload_packs(dlg.saved_name)

    def _pack_changed(self, *_args) -> None:
        mine = self._own_pick()
        self.edit_voice.setEnabled(mine is not None)
        self.edit_voice.setToolTip(
            "Add, name, or remove lines, or delete it"
            if mine
            else "Pick one of your voices under Reply voice to edit it"
        )
        self._fold_callouts()
        pk = self._packs.get(self.pack.current() or "")
        if pk is None:
            self.reply_row.set_hint("")
            return
        n = sum(len(pk.clips.get(c) or []) for c, _t in SAMPLE_CLIPS)
        what = "lines" if pk.captions else "sounds"
        self.reply_row.set_hint(
            f"Plays one of its {n} {what} at random." if n > 1 else f"Has one {what[:-1]}."
        )

    def _fold_callouts(self) -> None:
        """Callouts come with the character voices. With any other, they're folded and
        grayed out."""
        from dudecmd.telemetry.callouts import GUIDE_VOICE, makes_callouts

        name = self.pack.current()
        speaks = makes_callouts(self._packs.get(name or ""))
        self.guide_use.setVisible(not speaks and GUIDE_VOICE in self._packs)
        self.guide_play.setVisible(speaks or GUIDE_VOICE in self._packs)
        if speaks:
            text = f"{name} watches your ship and speaks up as you play."
        else:
            text = "Choose a character voice to have it watch your ship and speak up as you play."
        self.callouts_group.set_fold(text, dim=not speaks)

    def _open_callout(self, kind: str) -> None:
        """A callout's own page: a switch for each notification in it, and its timing."""
        from dudecmd.telemetry.callouts import KINDS

        name = next(n for k, n, _h in KINDS if k == kind)
        if name not in self._sub_parent:
            self._building = "Sound"
            self._sub(name, self._callout_page(kind))
        page_w = self.subs[name].widget()
        on = self.callout_switches[kind].isChecked()
        for g in page_w.findChildren(SettingsGroup):
            g.set_dim(not on, f"Turn on {name} on the Sound page to use these.")
        self.open_sub(name)

    def _callout_page(self, kind: str) -> QWidget:
        from dudecmd.telemetry.callouts import KINDS, NOTICES, TIMINGS

        _k, name, hint = next(k for k in KINDS if k[0] == kind)
        w, lay = page(name, hint, back=("Sound", lambda: self.nav_to("Sound")))
        w.setProperty("callout", kind)
        notices = [n for n in NOTICES if n.kind == kind]
        if len(notices) > 1:  # with only one, the switch on the Sound page is the same thing
            g = self._group(lay, "Notifications")
            for n in notices:
                s = Switch(n.name, bool(self._callout_notices.get(n.key, n.on)))
                s.toggled.connect(
                    lambda on, n=n: self._keep_change(self._callout_notices, n.key, on, n.on)
                )
                play = LinkButton("Play", "Plays one of its lines")
                play.setAccessibleName(f"Play {n.name}")
                play.clicked.connect(lambda _c=False, n=n: self._sample_callout(n.clips))
                row = g.row(n.name, n.hint, play, s)
                row.name_label.setBuddy(s)
        times = [t for t in TIMINGS if t.kind == kind]
        if times:
            g = self._group(lay, "Timing")
            for t in times:
                unit = 60 if t.minutes else 1
                box = QSpinBox()
                box.setRange(t.least // unit, t.most // unit)
                box.setSuffix(" minutes" if t.minutes else " seconds")
                if not t.least:
                    box.setSpecialValueText("No minimum" if t.key == "trip" else "No wait")
                box.setSingleStep(1 if t.minutes or t.most <= 60 else 5)
                box.setValue(int(self._callout_times.get(t.key, t.default)) // unit)
                box.valueChanged.connect(
                    lambda v, t=t, u=unit: self._keep_change(
                        self._callout_times, t.key, v * u, t.default
                    )
                )
                g.row(t.name, t.hint, _width(box, 150))
        lay.addStretch(1)
        return w

    @staticmethod
    def _keep_change(changes: dict, key: str, value, default) -> None:
        """Only what differs from how NOVA starts out is saved."""
        if value == default:
            changes.pop(key, None)
        else:
            changes[key] = value

    def _reset_callout(self, kind: str) -> None:
        """Reset This Page on a callout's own page: only that callout."""
        from dudecmd.telemetry.callouts import KINDS, NOTICES, TIMINGS

        for changes, known in ((self._callout_notices, NOTICES), (self._callout_times, TIMINGS)):
            for x in known:
                if x.kind == kind:
                    changes.pop(x.key, None)
        name = next(n for k, n, _h in KINDS if k == kind)
        self._sub_parent.pop(name)
        old = self.subs[name].widget()
        self._rows["Sound"] = [x for x in self._rows["Sound"] if not old.isAncestorOf(x[0])]
        self._open_callout(kind)
        self._autosave.start()

    def _use_guide(self) -> None:
        from dudecmd.telemetry.callouts import GUIDE_VOICE

        self.pack.set_current(GUIDE_VOICE)
        self._pack_changed()
        self.callouts_group.open_up()

    def _sample_callout(self, clips=None) -> None:
        """Play one of these moments' lines, or any callout."""
        from dudecmd.telemetry.callouts import GUIDE_VOICE, MOMENTS, makes_callouts

        pk = self._packs.get(self.pack.current() or "")
        if not makes_callouts(pk):
            pk = self._packs.get(GUIDE_VOICE)
        have = [c for c in (clips or MOMENTS) if pk is not None and pk.clips.get(c)]
        if have:
            self._play_sample(pk.pick(self._rng.choice(have), self._rng))

    def _play_sample(self, path) -> None:
        from dudecmd.feedback.player import FeedbackPlayer, FeedbackSettings

        if self._player is None:
            self._player = FeedbackPlayer(FeedbackSettings(None))
        self._player.settings.output_device = self.speaker.currentData()
        self._player.settings.volume = self.volume.value() / 100
        self._player.play_file(path)

    def _sample(self, clip: str | None, voice: str | None = None) -> None:
        """Play a random line from one group (any group when clip is None), of the picked
        voice or `voice`. Uses the OS random source."""
        pk = self._packs.get(voice or self.pack.current() or "")
        if pk is None:
            return
        if clip is None:
            have = [c for c, _t in SAMPLE_CLIPS if pk.clips.get(c)]
            if not have:
                return
            clip = self._rng.choice(have)
        files = pk.clips.get(clip) or []
        if not files:
            self.reply_row.set_hint("This voice doesn't have a line for that moment.")
            return
        path = pk.pick(clip, self._rng)
        self._play_sample(path)
        text = dict(SAMPLE_CLIPS)[clip]
        who = f"{pk.name}: " if voice else ""
        self.reply_row.set_hint(f"{who}{text}, line {files.index(path) + 1} of {len(files)}")

    # -- Commands --
    def _typical_hold(self) -> int:
        """The hold most of your hold actions get by default: the game's usual minimum
        plus the safety margin (350 ms for most players)."""
        from collections import Counter

        from dudecmd.input.activation import HOLD, TimingSettings, build_plan
        from dudecmd.pipeline import choose_bind

        margin = TimingSettings().hold_margin_ms
        seen: Counter = Counter()
        index = getattr(self.service, "index", None)
        for a in getattr(index, "actions", []) or []:
            bind = choose_bind(a, None)
            if bind is None:
                continue
            try:
                plan = build_plan(bind, index.activation_modes)
            except Exception:  # noqa: BLE001 - an odd bind shouldn't stop Settings opening
                continue
            if plan.family == HOLD and plan.game_hold_ms:
                seen[plan.game_hold_ms] += 1
        usual = seen.most_common(1)[0][0] if seen else 250
        return usual + margin

    def _commands(self) -> QWidget:
        from dudecmd.store.config import DEFAULTS

        w, lay = page("Commands", "How keys are pressed when a command or sequence runs.")
        b = self.cfg["behavior"]
        prefs = {**DEFAULTS["preferences"], **self.cfg.get("preferences", {})}

        g = self._group(lay, "Pressing Keys")
        self.focus_only = Switch(
            "Only execute commands while game is in focus", b["only_when_game_focused"]
        )
        self.focus_only.setToolTip(
            "Leave this on so a misheard command never types into another window."
        )
        g.row(
            "Only execute commands while game is in focus",
            "",
            self.focus_only,
            keywords="active window front focus",
        )
        if not system.focus_check_available():
            self.focus_only.setEnabled(False)
            g.note(
                label(
                    "⚠ Your desktop doesn't let apps see which window is in front (Wayland), so "
                    "keys are pressed wherever you are. Mute NOVA when you're not "
                    "playing.",
                    "warnText",
                    wrap=True,
                )
            )
        self.tap = QSpinBox()
        self.tap.setRange(20, 200)
        self.tap.setSuffix(" ms")
        self.tap.setValue(b["tap_ms"])
        g.row("Tap length", "Raise it if the game misses taps.", _width(self.tap, NUMBER_W))

        g = self._group(lay, "Running Commands")
        self.concurrent = Switch("Allow concurrent commands", bool(b.get("concurrent", True)))
        self.concurrent.setToolTip(
            "Up to three at once. Off: each one waits for the last to finish. If two need the "
            "same key at once, NOVA waits up to three seconds for it, then presses it "
            "anyway."
        )
        g.row(
            "Allow concurrent commands",
            "Execute additional commands while a sequence runs.",
            self.concurrent,
            keywords="same time parallel together",
        )
        self.combine = Switch("Chain commands", bool(b.get("combine")))
        self.combine.setToolTip(
            "What you say is split at the joining word and each part runs on its own, so a "
            "misheard word can fire a command you didn't mean. Risky commands never run this "
            "way."
        )
        self.combine_word = _width(QLineEdit(str(b.get("combine_word") or "and")), 90)
        self.combine_word.setPlaceholderText("and")
        self.combine_word.setMaxLength(24)
        self.combine_word.setAccessibleName("Joining word")
        self.combine_word.setToolTip("The joining word")
        self.chain_row = g.row(
            "Chain commands",
            "For example, gear down <b>and</b> lights on.",
            self.combine_word,
            self.combine,
            keywords="joined commands joining word and",
        )
        self.combine_word.setEnabled(self.combine.isChecked())
        self.combine.toggled.connect(self.combine_word.setEnabled)
        self.combine_word.textChanged.connect(self._chain_hint)
        self._chain_hint()
        self.access_page.risky_rows(g)
        g.note(
            label(
                "⚠ Concurrent commands that need the same key at once may not do what you meant.",
                "warnText",
                wrap=True,
            )
        )

        g = self._group(lay, "Timings")
        g.row(
            "Default timings",
            "Holds, waits, and pauses.",
            opens=lambda: self.open_sub("Default Timings"),
            keywords="hold time wait time pause delay",
        )
        lay.addStretch(1)

        # Default Timings, a page of its own.
        sw, sl = page(
            "Default Timings",
            "Used wherever you haven't set a time by hand. Shorter pauses run faster but can "
            "fail when the game is busy.",
            back=("Commands", lambda: self.nav_to("Commands")),
        )

        def spin(value: int, low: int, high: int, step: int) -> QSpinBox:
            sb = QSpinBox()
            sb.setRange(low, high)
            sb.setSingleStep(step)
            sb.setSuffix(" ms")
            sb.setValue(int(value))
            return sb

        g = self._group(sl, "Holding a Key")
        self.pref_hold = spin(prefs["hold_ms"], 0, 30_000, 50)
        self.pref_hold.setSpecialValueText(f"Game time ({self._typical_hold()} ms)")
        self.pref_hold.setToolTip(
            "For hold actions like Engines Set to Max (Hold). A few, like Self Destruct, "
            "always get the longer hold they need."
        )
        g.row("Hold time", "Never shorter than the game needs.", _width(self.pref_hold, 190))
        g = self._group(sl, "New Sequence Steps")
        self.pref_wait = spin(prefs["wait_ms"], 0, 60_000, 100)
        self.pref_after_press = spin(prefs["after_press_ms"], 0, 10_000, 50)
        self.pref_after_hold = spin(prefs["after_hold_ms"], 0, 10_000, 50)
        g.row("Wait step length", "For “+ Add Wait” steps.", _width(self.pref_wait, NUMBER_W))
        g.row("Pause after a tap", "", _width(self.pref_after_press, NUMBER_W))
        g.row("Pause after a hold", "", _width(self.pref_after_hold, NUMBER_W))
        sl.addStretch(1)
        self._sub("Default Timings", sw)

        sw, sl = self.access_page.risky_page()
        self._sub("Risky Commands", sw)
        return w

    def _chain_hint(self, *_args) -> None:
        from html import escape

        word = " ".join(self.combine_word.text().lower().split()) or "and"
        self.chain_row.set_hint(f"For example, gear down <b><u>{escape(word)}</u></b> lights on.")

    # -- Overlay --
    def _overlay(self) -> QWidget:
        from dudecmd.ui.overlay import FONT_RANGE, NAME_MAX, SHOW_CHOICES, ColorButton

        w, lay = page(
            "Overlays",
            "Everything NOVA can show over the game. They all start on: turn off "
            "what you don't use, or open one to change how it works.",
        )
        o = self.cfg["overlay"]
        sc = self.cfg.get("screen", {})
        pr = self.cfg.get("prices") or {}
        k = self.cfg.get("contracts") or {}

        g = self._group(lay, "Your Overlays")
        self.ov_enabled = Switch("Command Overlay", bool(o.get("enabled", True)))
        self.ov_enabled.setToolTip(
            "Green means the command ran, amber means it didn't catch you, and red means it "
            "couldn't run. Clicks pass straight through it."
        )
        g.row(
            "Command Overlay",
            "What you said, and whether it ran.",
            self._arrange_button("Command Overlay", self._arrange_overlay, self.ov_enabled),
            self.ov_enabled,
            opens=lambda: self.open_sub("Command Overlay"),
            keywords="show overlay command result heard",
        )
        self.scr_scan = Switch("Mining Signatures", bool(sc.get("scan", True)))
        self.scr_scan.setToolTip(
            "Reads the signature value a scan shows and tells you which ore, and how many "
            "rocks, it means"
        )
        self._mining_row(g, self.scr_scan)
        loc = self.cfg.get("location_overlay") or {}
        self.location_on = Switch("Location", bool(loc.get("enabled", True)))
        g.row(
            "Location",
            "Where you are, as you get there.",
            self._arrange_button(
                "Location", lambda: self._arrange("location_overlay"), self.location_on
            ),
            self.location_on,
            opens=lambda: self.open_sub("Location"),
            keywords="location place name title stardate date time clock telemetry",
        )
        self.prices_on = Switch("UEX Lookup", bool(pr.get("enabled", True)))
        g.row(
            "UEX Lookup",
            "Prices, and where to buy and sell, from UEX.",
            self._arrange_button(
                "UEX Lookup", lambda: self._arrange("only:UEX Lookup"), self.prices_on
            ),
            self.prices_on,
            opens=lambda: self.open_sub("UEX Lookup"),
            keywords="price check uex prices trade commodity item market card",
        )
        self.contracts_on = Switch("Contract Board", bool(k.get("enabled", True)))
        g.row(
            "Contract Board",
            "Your contracts by stop, contract or cargo.",
            self._arrange_button(
                "Contract Board", lambda: self._arrange("only:Contract Board"), self.contracts_on
            ),
            self.contracts_on,
            opens=lambda: self.open_sub("Contract Board"),
            keywords="contract board pin hauling cargo scu game log",
        )
        self.notes_on = Switch("Notes", bool((self.cfg.get("notes") or {}).get("enabled", True)))
        notes = self._notes()
        self.notes_arrange = self._arrange_button(
            "Notes", lambda: self._arrange("only:Notes"), self.notes_on
        )
        if notes is None or not notes.boxes:
            self.notes_arrange.setEnabled(False)
            self.notes_arrange.setToolTip("You don't have any notes yet.")
        g.row(
            "Notes",
            "Notes and checklists over the game.",
            self.notes_arrange,
            self.notes_on,
            opens=lambda: self.open_sub("Notes"),
            keywords="notes notepad checklist pin new note",
        )
        self.msg_on = Switch(
            "Custom Messages",
            bool((self.cfg.get("message_overlay") or {}).get("enabled", True)),
        )
        g.row(
            "Custom Messages",
            "What your Sequences' message steps show.",
            self._arrange_button("Custom Messages", self._arrange_message_overlay, self.msg_on),
            self.msg_on,
            _no_arrow(),
            keywords="message overlay sequence move resize text size background",
        )
        if not system.screen_capture_available():
            self.scr_scan.setChecked(False)
            self.scr_scan.setEnabled(False)
        arrange_all = QPushButton("Arrange All")
        arrange_all.setAccessibleName("Arrange All overlays")
        arrange_all.setToolTip(
            "Shows every overlay at once so you can lay out the whole screen. Edges snap "
            "to each other. Settings comes back when you're done."
        )
        arrange_all.clicked.connect(lambda: self._arrange("all"))
        g.row(
            "All overlays",
            "Move and size every overlay at once.",
            arrange_all,
            keywords="arrange all move layout snap overlays placement",
        )

        # Named layouts (O5) change where overlays sit, so they act straight away like
        # Arrange does, rather than waiting for Save.
        self.layout_pick = QComboBox()
        self.layout_pick.setMinimumWidth(FIELD_W)
        self.layout_use = QPushButton("Use")
        self.layout_use.clicked.connect(self._use_layout)
        self.layout_save = QPushButton("Save Current")
        self.layout_save.setToolTip("Keep where the overlays sit now, under a name")
        self.layout_save.clicked.connect(self._save_layout)
        self.layout_delete = QPushButton("Delete")
        self.layout_delete.clicked.connect(self._delete_layout)
        controls = QWidget()
        cl = QHBoxLayout(controls)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(6)
        for ctl in (self.layout_pick, self.layout_use, self.layout_save, self.layout_delete):
            cl.addWidget(ctl)
        cl.addStretch(1)
        self.layout_row = g.row(
            "Layouts",
            "Where your overlays sit, saved under a name. With Voice control on, say the "
            "name and “layout” to switch.",
            below=controls,
            keywords="layout hauling mining switch arrangement",
        )
        self._fill_layouts()
        self.overlay_warn = g.note(label("", "errorText", wrap=True))
        self.overlay_warn.setVisible(False)
        lay.addStretch(1)

        # The Command Overlay, a page of its own: when it shows and how it looks.
        ow, ol = page(
            "Command Overlay",
            "Shows what you said and whether it ran. Works with the game in Borderless or "
            "Windowed mode.",
            back=("Overlays", lambda: self.nav_to("Overlays")),
        )
        g = self._group(ol, "When It Shows")
        self.ov_listening = Switch("Show while listening", bool(o.get("show_listening", True)))
        g.row("Show while listening", "", self.ov_listening)
        self.ov_live = Switch("Show words as you talk", bool(o.get("live_words", True)))
        self.ov_live_row = g.row("Show words as you talk", "", self.ov_live)
        self.ov_live_row.setEnabled(self.ov_listening.isChecked())
        self.ov_listening.toggled.connect(self.ov_live_row.setEnabled)
        self.ov_show = QComboBox()
        for key, text in SHOW_CHOICES.items():
            self.ov_show.addItem(text, key)
        self.ov_show.setCurrentIndex(max(0, self.ov_show.findData(o.get("show", "both"))))
        g.row("Results shown", "", self.ov_show)
        self.ov_name = QLineEdit(str(o.get("name", "NOVA")))
        self.ov_name.setMaxLength(NAME_MAX)
        self.ov_name.setPlaceholderText("No name")
        g.row(
            "Assistant name",
            "Shown over its replies. Leave it empty for no name.",
            _width(self.ov_name, FIELD_W),
            keywords="rename call companion c-h4l voice nova",
        )
        g = self._group(ol, "Look")
        arrange = QPushButton("Arrange")
        arrange.setAccessibleName("Arrange Command Overlay")
        arrange.setToolTip(
            "Shows the Command Overlay so you can move and resize it. Settings comes back "
            "when you're done."
        )
        arrange.clicked.connect(self._arrange_overlay)
        g.row("Where it sits", "", arrange, keywords="move resize")
        self.ov_size = QSpinBox()
        self.ov_size.setRange(*FONT_RANGE)
        self.ov_size.setSuffix(" pt")
        self.ov_size.setValue(int(o.get("font_size", 16)))
        g.row("Header size", "What happened", _width(self.ov_size, NUMBER_W), keywords="text font")
        self.ov_body = QSpinBox()
        self.ov_body.setRange(*FONT_RANGE)
        self.ov_body.setSuffix(" pt")
        self.ov_body.setValue(int(o.get("body_size", 12)))
        g.row(
            "Body size",
            "What was heard, and why",
            _width(self.ov_body, NUMBER_W),
            keywords="text font",
        )
        from dudecmd.ui.widgets.common import PALETTE

        self.ov_color = ColorButton(o.get("color", PALETTE["text"]))
        g.row("Text color", "", self.ov_color, keywords="colour")
        self.ov_opacity = QSlider(Qt.Orientation.Horizontal)
        self.ov_opacity.setRange(0, 100)
        self.ov_opacity.setValue(round(float(o.get("opacity", 0.8)) * 100))
        g.row("Background", "", _width(self.ov_opacity, SLIDER_W), keywords="opacity")
        self.ov_linger = QSpinBox()
        self.ov_linger.setRange(1, 30)
        self.ov_linger.setSuffix(" s")
        self.ov_linger.setValue(int(o.get("linger_s", 4)))
        g.row(
            "Display time",
            "How long each result stays on screen.",
            _width(self.ov_linger, NUMBER_W),
        )
        clear = QPushButton("Large and Clear")
        clear.setToolTip("Big text, a solid background, and it stays up longer")
        clear.clicked.connect(self._large_and_clear)
        g.row("Easier to read", "", clear, keywords="large clear")
        ol.addStretch(1)
        self._sub("Command Overlay", ow)
        self._location_page()
        self._contracts_page()
        self._prices_page()
        self._notes_page()
        return w

    def _location_page(self) -> None:
        lw, ll = page(
            "Location",
            "Shows the name of a place when you arrive, load in, or wake up there, then fades "
            "away. Set Game Telemetry to Yes in Star Citizen and leave Use Telemetry on in "
            "Settings › General.",
            back=("Overlays", lambda: self.nav_to("Overlays")),
        )
        lg = self._group(ll, "Location")
        self.location_date = Switch(
            "Stardate and time",
            bool((self.cfg.get("location_overlay") or {}).get("stardate", True)),
        )
        lg.row(
            "Stardate and time",
            "Today in the game's year, with your PC's time.",
            self.location_date,
            keywords="date clock military 24 hour year 2956",
        )
        ll.addStretch(1)
        self._sub("Location", lw)

    def _contracts_page(self) -> None:
        """The Contract Board (spec Epic D). Saved with the rest of Settings."""
        cw, cl = page(
            "Contract Board",
            "NOVA reads the game's log as you play and lists the contracts you "
            "accept, by stop, by contract, or by cargo. Open the board with a Contract "
            "Board key (Settings › Hotkeys) or say “show contracts”. Nothing "
            "leaves your computer.",
            back=("Overlays", lambda: self.nav_to("Overlays")),
        )
        k = self.cfg.get("contracts") or {}
        cg = self._group(cl, "Contract Board")
        self.log_status = cg.note(label("", "muted", wrap=True))
        self._show_log_status()
        self.board_pinned = Switch("Pinned", bool(k.get("pinned", False)))
        cg.row(
            "Pinned",
            "The board stays on screen while you play, with every stop. You can't click "
            "it until you open it. The pin on the board does the same.",
            self.board_pinned,
            keywords="pin keep on screen stay next stop",
        )
        self.board_read = Switch("Read Contract Pages", bool(k.get("read_screen", True)))
        cg.row(
            "Read Contract Pages",
            "Reads the objectives on a contract you have open in mobiGlas, for its exact "
            "cargo and SCU. Only that list is read, and only while the game is in front.",
            self.board_read,
            keywords="ocr screen read mobiglas scu cargo amount objectives",
        )
        open_board = QPushButton("Open the Contract Board")
        open_board.clicked.connect(self._open_board)
        cg.row("Contract Board", "", open_board, keywords="open board")
        cl.addStretch(1)
        self._sub("Contract Board", cw)

    def _prices_page(self) -> None:
        """UEX Lookup (spec Epic F). Saved with the rest of Settings."""
        pw, pl = page(
            "UEX Lookup",
            "Look up what commodities and items sell for, where, and what players are "
            "asking, from UEX. Type a name, or say “price check” and the name. NOVA "
            "asks UEX only while UEX Lookup is open or when you ask for a price, and sends "
            "nothing about you.",
            back=("Overlays", lambda: self.nav_to("Overlays")),
        )
        pr = self.cfg.get("prices") or {}
        pg = self._group(pl, "UEX Lookup")
        self.price_card_on = Switch(
            "Small size first", (self.cfg.get("prices") or {}).get("card", True) is not False
        )
        pg.row(
            "Small size first",
            "“Price check” opens UEX Lookup small, with just the three numbers, for 15 "
            "seconds. Your UEX Lookup key opens it full size. Off: “price check” opens it "
            "full size.",
            self.price_card_on,
            keywords="price check quick card small size voice lookup",
        )
        self.price_phrases = _width(
            ChipField(
                list(pr.get("phrases") or []),
                "Add a phrase",
                "Type a phrase, like “price of”, and press Enter",
            ),
            CHIPS_W,
        )
        pg.row(
            "Lookup phrases",
            "Say one, then the name: “price check quantainium”.",
            self.price_phrases,
            keywords="price phrase voice lookup",
        )
        open_prices = QPushButton("Open UEX Lookup")
        open_prices.clicked.connect(self._open_prices)
        pg.row("UEX Lookup", "", open_prices, keywords="open uex lookup")
        self.uex_calls = pg.note(label("", "muted", wrap=True))
        self._show_uex_calls()
        pl.addStretch(1)
        self._sub("UEX Lookup", pw)

    def _notes_page(self) -> None:
        """Notes, a page of its own. Notes save as you go, so these act straight away."""
        nw, nl = page(
            "Notes",
            "Small boxes over the game for checklists, routes, anything you want in front "
            "of you while you play.",
            back=("Overlays", lambda: self.nav_to("Overlays")),
        )
        hg = self._group(nl, "How Notes Work")
        for name, text in (
            ("1. Make one", "Click New Note below. It opens over the game, ready to type in."),
            (
                "2. Type in it",
                "Later, press your Overlay Focus key (Settings › Hotkeys) or say “edit "
                "notes”, then click in the text. Esc gives the game your keys back.",
            ),
            (
                "3. It stays up",
                "A pinned note stays on screen while you play, and clicks go straight "
                "through it. Unpin it to have it go when you press Esc. ✕ closes it until "
                "you show it again.",
            ),
            (
                "4. Add by voice",
                "Say “note” and the words: “note, pick up medpens” adds a line to the "
                "note you last used.",
            ),
        ):
            hg.row(name, text, keywords="notes how pin edit type voice")
        self.note_list = QListWidget()
        self.note_list.setObjectName("keyList")
        self.note_list.setMinimumHeight(140)
        self.note_new = QPushButton("New Note")
        self.note_new.clicked.connect(self._new_note)
        self.note_edit = QPushButton("Open")
        self.note_edit.setToolTip("Opens the note over the game to type in")
        self.note_edit.clicked.connect(self._edit_note)
        self.note_look = QPushButton("Appearance")
        self.note_look.setToolTip("Text size, colors and background")
        self.note_look.clicked.connect(self._look_note)
        self.note_copy = QPushButton("Copy")
        self.note_copy.setToolTip("Copy the whole note, to paste somewhere else")
        self.note_copy.clicked.connect(self._copy_note)
        self.note_export = QPushButton("Export")
        self.note_export.clicked.connect(self._export_note)
        self.note_import = QPushButton("Import")
        self.note_import.clicked.connect(self._import_note)
        self.note_rename = QPushButton("Rename")
        self.note_rename.clicked.connect(self._rename_note)
        self.note_delete = QPushButton("Delete")
        self.note_delete.clicked.connect(self._delete_note)
        holder = QWidget()
        holder.setLayout(
            side_buttons(
                self.note_list,
                self.note_new,
                self.note_edit,
                self.note_look,
                self.note_rename,
                self.note_copy,
                self.note_export,
                self.note_import,
                self.note_delete,
            )
        )
        lg = self._group(nl, "Your Notes")
        lg.row("", below=holder)
        self.notes_info = lg.note(label("", "muted", wrap=True))
        n = self.cfg.get("notes") or {}
        look = self._group(nl, "Look")
        self.notes_opacity = QSlider(Qt.Orientation.Horizontal)
        self.notes_opacity.setRange(30, 100)
        self.notes_opacity.setAccessibleName("Notes background opacity")
        self.notes_opacity.setValue(round(float(n.get("opacity", 0.85)) * 100))
        self.notes_opacity_text = label(f"{self.notes_opacity.value()}%", "muted")
        self.notes_opacity_text.setMinimumWidth(44)
        self.notes_opacity.valueChanged.connect(self._notes_opacity)
        opacity = QWidget()
        ol = QHBoxLayout(opacity)
        ol.setContentsMargins(0, 0, 0, 0)
        ol.addWidget(_width(self.notes_opacity, SLIDER_W))
        ol.addWidget(self.notes_opacity_text)
        look.row(
            "Background opacity",
            "Every note, and new ones. A note's own Appearance can still change it.",
            opacity,
            keywords="notes notepad opacity transparent see through background",
        )
        ng = self._group(nl, "Note Phrases")
        self.note_phrase_fields = {}
        for key, name, example, about in (
            ("show", "Show notes", "show notes", ""),
            ("hide", "Hide notes", "hide notes", ""),
            ("edit", "Edit notes", "edit notes", ""),
            (
                "dictate",
                "Write in a note",
                "take a note",
                "Then the words: “note, pick up medpens”.",
            ),
        ):
            field = _width(
                ChipField(
                    list(n.get(f"{key}_phrases") or []),
                    "Add a phrase",
                    f"Type a phrase, like “{example}”, and press Enter",
                ),
                CHIPS_W,
            )
            self.note_phrase_fields[key] = field
            ng.row(name, about, field, keywords=f"notes phrase dictate speech {example}")
        nl.addStretch(1)
        self._sub("Notes", nw)
        self._fill_notes()

    def _notes_opacity(self, value: int) -> None:
        """Straight onto every note, so you see it over the game as you slide."""
        self.notes_opacity_text.setText(f"{value}%")
        notes = self._notes()
        for b in notes.boxes if notes is not None else []:
            b.note.look["opacity"] = value / 100
            b.settings_changed()
            b.save_timer.start()

    def _show_log_status(self) -> None:
        from dudecmd.contracts.live import describe

        text, warn = describe(self.cfg, getattr(self.parent(), "log_watch", None))
        self.log_status.setText(text)
        self.log_status.setObjectName("warningText" if warn else "muted")
        self.log_status.style().unpolish(self.log_status)
        self.log_status.style().polish(self.log_status)

    def _show_uex_calls(self) -> None:
        prices = getattr(self.parent(), "prices", None)
        hour = prices.client.calls_since(3600) if prices is not None else 0
        day = prices.client.calls_since(86400) if prices is not None else 0
        self.uex_calls.setText(
            f"Prices from UEX (uexcorp.space), reported by players. Calls to UEX: {hour} "
            f"in the last hour, {day} today."
        )

    def _open_prices(self) -> None:
        if getattr(self.parent(), "prices", None) is not None and self.prices_on.isChecked():
            self._step_aside("open:prices")

    def _open_board(self) -> None:
        if getattr(self.parent(), "board", None) is not None:
            self._step_aside("open:board")

    def _step_aside(self, target: str) -> None:
        """Open an overlay you can click. Settings waits for an answer, and while it's up
        no other window takes clicks, so step aside like Arrange does: keep the changes
        as a draft, and the main window opens Settings again when the overlay closes."""
        self.save_now()
        self.draft = self.result_config()
        self.arrange_target = target
        self.done(self.ARRANGE)

    # -- notes --
    def _notes(self):
        return getattr(self.parent(), "notes", None)

    def _fill_notes(self) -> None:
        notes = self._notes()
        self.note_list.clear()
        boxes = notes.boxes if notes is not None else []
        for b in boxes:
            state = "Showing" if b.note.shown else "Hidden"
            it = QListWidgetItem(f"{b.note.name}  ·  {state}")
            it.setData(Qt.ItemDataRole.UserRole, b.note.id)
            self.note_list.addItem(it)
        if boxes:
            self.note_list.setCurrentRow(0)
        self.notes_info.setText("" if boxes else "No notes yet.")
        self.notes_info.setVisible(not boxes)
        for btn in (
            self.note_edit,
            self.note_look,
            self.note_rename,
            self.note_copy,
            self.note_export,
            self.note_delete,
        ):
            btn.setEnabled(bool(boxes))
        self.note_new.setEnabled(notes is not None)
        self.note_import.setEnabled(notes is not None)

    def _current_note(self):
        notes, it = self._notes(), self.note_list.currentItem()
        if notes is None or it is None:
            return None
        return notes.find(it.data(Qt.ItemDataRole.UserRole))

    def _new_note(self) -> None:
        notes = self._notes()
        if notes is not None:  # made here, then opened to type in once Settings steps aside
            box = notes.new_note(editing=False)
            self._step_aside(f"open:note:{box.note.id}")

    def _edit_note(self) -> None:
        box = self._current_note()
        if box is not None:
            self._step_aside(f"open:note:{box.note.id}")

    def _copy_note(self) -> None:
        box = self._current_note()
        if box is not None:
            box.copy_all()

    def _export_note(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        box, notes = self._current_note(), self._notes()
        if box is None or notes is None:
            return
        md, txt = "Markdown (*.md)", "Plain text (*.txt)"
        path, kind = QFileDialog.getSaveFileName(
            self, "Export Note", f"{box.note.name}.md", f"{md};;{txt}"
        )
        if not path:
            return
        try:
            notes.export(box, path, plain=kind == txt or path.lower().endswith(".txt"))
        except OSError as e:
            self.notes_info.setText(f"Couldn't save {box.note.name}: {e.strerror or e}")
            self.notes_info.setVisible(True)

    def _import_note(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        notes = self._notes()
        if notes is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Note", "", "Markdown or text (*.md *.markdown *.txt)"
        )
        if not path:
            return
        try:
            notes.import_file(path)
        except (OSError, ValueError) as e:
            self.notes_info.setText(f"Couldn't import that file. {e}")
            self.notes_info.setVisible(True)
            return
        self._fill_notes()

    def _look_note(self) -> None:
        box = self._current_note()
        if box is not None:
            box.edit_look(self)

    def _rename_note(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        box = self._current_note()
        if box is None:
            return
        name, ok = QInputDialog.getText(self, "Rename Note", "Name:", text=box.note.name)
        if ok and name.strip():
            box.rename(name)
            if box.manager is not None:
                for e in box.manager.entries:
                    if e.window is box:
                        e.name = box.overlay_name
            self._fill_notes()

    def _delete_note(self) -> None:
        box, notes = self._current_note(), self._notes()
        if box is None or notes is None:
            return
        if confirm(
            self,
            "Delete Note",
            f"Delete {box.note.name}? It can't be brought back.",
            "Delete",
        ):
            notes.delete(box)
            self._fill_notes()

    @staticmethod
    def _ocr_on() -> bool:
        """OCR is always on where the screen can be read (Windows)."""
        return system.screen_capture_available()

    def _mining_row(self, g, switch) -> None:
        """Mining Signatures on the Overlays page: its switch, and its own page."""
        hint = "Reads a mining scan and says which ore, and how many rocks."
        if not self._ocr_on():
            hint = "Reads the screen, which works on Windows only for now."
        g.row(
            "Mining Signatures",
            hint,
            self._arrange_button(
                "Mining Signatures", lambda: self._arrange("scan_overlay"), switch
            ),
            switch,
            _no_arrow(),
            keywords="mining scan signature ore rock rs ocr optical character recognition "
            "text size background",
        )

    def _arrange_button(self, name: str, arrange, switch) -> QPushButton:
        """An overlay's Arrange button, beside its switch on the Overlays page. It shows
        that overlay to move and size, and Settings comes back when you're done. Off while
        the overlay is switched off."""
        b = QPushButton("Arrange")
        b.setAccessibleName(f"Arrange {name}")
        b.setToolTip(f"Shows {name} so you can move and size it. Settings comes back after.")
        b.clicked.connect(arrange)
        b.setEnabled(switch.isChecked() and switch.isEnabled())
        switch.toggled.connect(lambda on: b.setEnabled(on and switch.isEnabled()))
        return b

    # -- Macro Pad --
    def _streamdeck(self) -> QWidget:
        from dudecmd.streamdeck import plugin

        w, lay = page(
            "Macro Pad",
            "Press your keybinds, run your Sequences and control your overlays from macro "
            "pad buttons.",
        )
        lay.addWidget(
            label(
                "NOVA has plug-ins for two macro pads: Elgato Stream Deck and VSD "
                "Stream Dock. Use either one, or both.",
                "rowHint",
                wrap=True,
            )
        )
        sd = self.cfg.get("streamdeck", {})
        g = self._group(lay, "Macro Pad Buttons")
        groups = [g]
        self.sd_enabled = Switch("Allow Macro Pad buttons", bool(sd.get("enabled")))
        g.row(
            "Allow Macro Pad buttons",
            "Lets the plug-ins press your keybinds and run your Sequences, even while "
            "NOVA is closed.",
            self.sd_enabled,
            keywords="elgato stream deck vsd stream dock plugin plug-in streamdeck",
        )
        self.sd_overlay = Switch("Show presses on the Command Overlay", bool(sd.get("on_overlay")))
        g.row(
            "Show presses on the Command Overlay",
            "Off: pressing a button doesn't show anything over the game.",
            self.sd_overlay,
            keywords="overlay notification popup command overlay stream deck button press",
        )
        self.sd_status = label("", "muted")
        self.sd_status_row = g.row("Connection", "", self.sd_status)
        self.sd_note = g.note(label("", "okText", wrap=True))
        self.sd_note.setVisible(False)

        self.sd_installs: dict[str, QPushButton] = {}
        self.sd_rows: dict = {}
        for target, title, app, words in (
            (plugin.ELGATO, "Elgato Stream Deck Plug-in", "Stream Deck", "elgato"),
            (plugin.DOCK, "VSD Stream Dock Plug-in", "VSD Craft", "vsd mirabox stream dock"),
        ):
            g = self._group(lay, title)
            groups.append(g)
            button = QPushButton("Install Plug-in")
            button.setToolTip(f"Hands the plug-in to {app}, which installs it")
            button.clicked.connect(lambda _=False, t=target: self._sd_install(t))
            self.sd_installs[target] = button
            self.sd_rows[target] = g.row("Plug-in", "", button, keywords=f"{words} install")
        self.sd_install = self.sd_installs[plugin.ELGATO]
        self.sd_plugin_row = self.sd_rows[plugin.ELGATO]

        g = self._group(lay, "Install It Yourself")
        groups.append(g)
        steps = label(
            "1. Click Show Plug-in Files.<br>"
            "2. Double-click the one for your macro pad: <b>NOVA for Elgato Stream "
            "Deck</b> or <b>NOVA for VSD Stream Dock</b>. Click Install if asked.<br>"
            "3. In the macro pad's app, find NOVA in the actions list and drag "
            "Keybinds or Sequences onto a key.<br><br>"
            "If it doesn't show up, quit the macro pad's app from the system tray and open "
            "it again.",
            "rowHint",
            wrap=True,
        )
        steps.setTextFormat(Qt.TextFormat.RichText)
        show = QPushButton("Show Plug-in Files")
        show.setToolTip("Opens the folder with both plug-ins in File Explorer")
        show.clicked.connect(self._sd_show_file)
        g.row(
            "Plug-in files",
            "If Install doesn't work, add one by hand.",
            show,
            below=steps,
            keywords="manual elgato vsd folder",
        )
        if not system.IS_WINDOWS:
            for grp in groups:
                grp.set_dim(True)
            lay.addWidget(
                label(
                    "⚠ Macro Pad buttons only work with NOVA on Windows.",
                    "warnText",
                    wrap=True,
                )
            )
        lay.addStretch(1)
        self._sd_shown: tuple = ()
        self._sd_timer = QTimer(self)
        self._sd_timer.setInterval(1000)
        self._sd_timer.timeout.connect(self._sd_refresh)
        if self.isVisible():
            self._sd_timer.start()
        self._sd_refresh()
        return w

    def _sd_refresh(self) -> None:
        """What the plug-in rows and the connection say. Changes the screen only when the
        answer changes."""
        from dudecmd.streamdeck import plugin

        rows = []
        for target in plugin.TARGETS:
            app = "Stream Deck" if target == plugin.ELGATO else "VSD Craft"
            version = plugin.installed_version(target)
            if version is None:
                hint = "Not installed yet."
                if system.IS_WINDOWS and not plugin.app_installed(target):
                    hint = f"{app} isn't installed on this PC."
                button = "Install Plug-in"
            elif plugin.is_older(version):
                hint, button = "Installed. NOVA has a newer version.", "Update Plug-in"
            else:
                hint, button = "Installed.", "Reinstall Plug-in"
            rows.append((target, hint, button))
        link = self.service.streamdeck
        if link is None:
            status, style = "Off", "muted"
        elif link.connected():
            status, style = "Connected", "okText"
        else:
            status, style = "Waiting for a macro pad", "muted"
        shown = (tuple(rows), status, style)
        if shown == self._sd_shown:
            return
        self._sd_shown = shown
        for target, hint, button in rows:
            self.sd_rows[target].set_hint(hint)
            self.sd_installs[target].setText(button)
        self.sd_status.setText(status)
        if self.sd_status.objectName() != style:
            self.sd_status.setObjectName(style)
            self.sd_status.style().unpolish(self.sd_status)
            self.sd_status.style().polish(self.sd_status)

    def _sd_install(self, target: str = "elgato") -> None:
        from dudecmd.streamdeck import plugin

        app = "Stream Deck" if target == plugin.ELGATO else "VSD Craft"
        try:
            plugin.install(target)
        except OSError:
            self._sd_say(
                f"⚠ Windows couldn't open the plug-in with {app}. Install it yourself with "
                "the steps below.",
                "warnText",
            )
            return
        # The plug-in starts looking for NOVA straight away, so the link opens
        # now rather than after the usual short pause.
        self.sd_enabled.setChecked(True)
        self.save_now()
        self.service.set_streamdeck(True)
        self._sd_say(
            f"{app} installs it. Then drag Keybinds or Sequences from NOVA in its "
            "actions list onto a key.",
            "okText",
        )
        self._sd_refresh()

    def _sd_show_file(self) -> None:
        from dudecmd.streamdeck import plugin

        try:
            plugin.show_file()
        except OSError as exc:
            self._sd_say(f"⚠ Couldn't make the plug-in files: {exc}", "warnText")

    def _sd_say(self, text: str, style: str) -> None:
        self.sd_note.setText(text)
        self.sd_note.setObjectName(style)
        self.sd_note.style().unpolish(self.sd_note)
        self.sd_note.style().polish(self.sd_note)
        self.sd_note.setVisible(True)

    def _overlays(self):
        return getattr(self.parent(), "overlays", None)

    def _fill_layouts(self) -> None:
        names = list(self.service.config.get("overlay_layouts") or {})
        current = self.layout_pick.currentText() or self.service.config.get("overlay_layout")
        self.layout_pick.clear()
        self.layout_pick.addItems(names)
        if current in names:
            self.layout_pick.setCurrentText(current)
        has = bool(names) and self._overlays() is not None
        self.layout_pick.setVisible(bool(names))
        self.layout_use.setVisible(bool(names))
        self.layout_delete.setVisible(bool(names))
        self.layout_use.setEnabled(has)
        self.layout_delete.setEnabled(has)
        self.layout_save.setEnabled(self._overlays() is not None)

    def _use_layout(self) -> None:
        ov = self._overlays()
        name = self.layout_pick.currentText()
        if ov is None or not ov.apply_layout(name):
            return
        live = self.service.config.get("overlay") or {}
        self.ov_enabled.setChecked(bool(live.get("enabled")))
        for k in OWN_LOOK:  # where they sit now
            if "geometry" in (self.service.config.get(k) or {}):
                self.cfg.setdefault(k, {})["geometry"] = self.service.config[k]["geometry"]

    def _save_layout(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        ov = self._overlays()
        if ov is None:
            return
        name, ok = QInputDialog.getText(
            self, "Save Overlay Layout", "Name, e.g. Hauling or Mining:"
        )
        if ok and name.strip():
            name = ov.save_layout(name)
            self._fill_layouts()
            self.layout_pick.setCurrentText(name)

    def _delete_layout(self) -> None:
        ov = self._overlays()
        name = self.layout_pick.currentText()
        if ov is None or not name:
            return
        if confirm(self, "Delete Layout", f"Delete the {name} layout?", "Delete"):
            ov.delete_layout(name)
            self._fill_layouts()

    def _arrange_message_overlay(self) -> None:
        self._arrange("message_overlay")

    def _arrange(self, key: str) -> None:
        """Arranging happens over the game, so step aside: keep every change as a draft
        (the main window opens Settings again on this page when you're done), and let the
        overlay show its new look while you move it. Nothing else is saved yet."""
        self.draft = self.result_config()
        for k in OWN_LOOK if key == "all" else (key,):
            live = self.service.config.setdefault(k, {})
            live.update({n: v for n, v in self.draft.get(k, {}).items() if n != "geometry"})
        self.arrange_target = key
        self.done(self.ARRANGE)

    def _large_and_clear(self) -> None:
        from dudecmd.ui.overlay import LARGE_AND_CLEAR as L

        self.ov_size.setValue(L["font_size"])
        self.ov_body.setValue(L["body_size"])
        self.ov_opacity.setValue(round(L["opacity"] * 100))
        self.ov_linger.setValue(L["linger_s"])
        self.ov_show.setCurrentIndex(max(0, self.ov_show.findData(L["show"])))
        self.ov_enabled.setChecked(True)

    def _arrange_overlay(self) -> None:
        self.ov_enabled.setChecked(True)
        self._arrange("overlay")

    # -- checks --
    def _abort_overlaps(self) -> None:
        """Say straight away when an Abort Hotkey is also another key: one of Void
        Command's own, or a Star Citizen keybind (pressing it does both)."""
        if "abort_warn" not in self.__dict__:
            return  # General isn't built yet
        lines = []
        own = {
            "a push-to-talk key": set(
                self.__dict__.get("triggers") and self.triggers.texts() or []
            ),
            "an Open Mic key": set(self._om_keys or []) if "_om_keys" in self.__dict__ else set(),
            "a Mute key": set(self.mute_keys.texts()) if "mute_keys" in self.__dict__ else set(),
            "a Hide overlays key": (
                set(self.hide_keys.texts()) if "hide_keys" in self.__dict__ else set()
            ),
        }
        index = getattr(self.service, "index", None)
        for v in self.abort_keys.texts():
            name = trigger_label(v)
            for what, keys in own.items():
                if v in keys:
                    lines.append(f"{name} is also {what}.")
            if index is not None and not v.startswith("joy:"):
                wanted = v.lower().split("+")
                hits = [
                    a.label
                    for a in index.actions
                    for bd in a.binds
                    if bd.device in ("keyboard", "mouse") and [*bd.modifiers, bd.input] == wanted
                ]
                if hits:
                    more = f" and {len(hits) - 2} more" if len(hits) > 2 else ""
                    lines.append(
                        f"{name} is also bound in Star Citizen to {', '.join(hits[:2])}{more}."
                    )
        self.abort_warn.setText("\n".join(f"⚠ {t}" for t in lines))
        self.abort_warn.setVisible(bool(lines))

    def _hotkey_clash(self) -> tuple[str, str]:
        """A hotkey can't also be push-to-talk or another hotkey. Returns the page to show
        and what's wrong ("" when nothing is)."""
        ptt = set(self.triggers.texts()) | set(self._om_keys or [])
        aborts, mutes = self.abort_keys.texts(), self.mute_keys.texts()
        for v in aborts:
            if v in ptt:
                return "Hotkeys", f"Abort hotkey {trigger_label(v)} is also a push-to-talk key."
            if v in mutes:
                return (
                    "Hotkeys",
                    f"{trigger_label(v)} can't be both an Abort hotkey and a Mute key.",
                )
        for v in mutes:
            if v in ptt:
                return "Hotkeys", f"Mute key {trigger_label(v)} is also a push-to-talk key."
        focus = self.focus_keys.texts()
        for v in self.price_keys.texts():
            if v in ptt:
                return (
                    "Hotkeys",
                    f"UEX Lookup key {trigger_label(v)} is also a push-to-talk key.",
                )
            others = (*aborts, *mutes, *self.hide_keys.texts(), *focus, *self.board_keys.texts())
            if v in others:
                return (
                    "Hotkeys",
                    f"{trigger_label(v)} can't be both a UEX Lookup key and another hotkey.",
                )
        for v in self.board_keys.texts():
            if v in ptt:
                return (
                    "Hotkeys",
                    f"Contract Board key {trigger_label(v)} is also a push-to-talk key.",
                )
            if v in aborts or v in mutes or v in self.hide_keys.texts() or v in focus:
                return (
                    "Hotkeys",
                    f"{trigger_label(v)} can't be both a Contract Board key and another hotkey.",
                )
        for v in focus:
            if v in ptt:
                return (
                    "Hotkeys",
                    f"Overlay Focus key {trigger_label(v)} is also a push-to-talk key.",
                )
            if v in aborts or v in mutes or v in self.hide_keys.texts():
                return (
                    "Hotkeys",
                    f"{trigger_label(v)} can't be both an Overlay Focus key and another hotkey.",
                )
        for v in self.hide_keys.texts():
            if v in ptt:
                return (
                    "Hotkeys",
                    f"Hide overlays key {trigger_label(v)} is also a push-to-talk key.",
                )
            if v in aborts or v in mutes:
                return (
                    "Hotkeys",
                    f"{trigger_label(v)} can't be both a Hide overlays key and another hotkey.",
                )
        return "", ""

    # -- apply --
    def result_config(self) -> dict:
        self.ensure_all()
        c = copy.deepcopy(self.cfg)
        c["channels"] = [self.channels.item(i).text() for i in range(self.channels.count())]
        c["active_channel"] = self.active.currentData() or None
        c.setdefault("game_link", {})["enabled"] = self.game_link_on.isChecked()
        c["game_link"]["actions"] = self.game_actions_on.isChecked()
        c.setdefault("flight_log", {})["enabled"] = self.flight_log_on.isChecked()
        c.setdefault("starstrings", {})["enabled"] = self.starstrings_on.isChecked()
        c.setdefault("binds", {})["reuse_across_situations"] = self.reuse_keys.isChecked()
        c["audio"]["input_device"] = self.mic.currentData()
        c["audio"]["output_device"] = self.speaker.currentData()
        c["push_to_talk"]["triggers"] = self.triggers.texts()
        c["push_to_talk"]["open_mic"] = self.open_mic.isChecked()
        c["push_to_talk"]["open_mic_ptt"] = self.om_ptt.isChecked()
        c["push_to_talk"]["open_mic_triggers"] = list(self._om_keys) if self._om_keys else None
        c["push_to_talk"]["open_mic_history"] = (
            self.open_mic.isChecked() and self.open_mic_history.isChecked()
        )
        c["push_to_talk"]["open_mic_history_keep"] = (
            "always" if self.history_keep.buttons["always"].isChecked() else "session"
        )
        c["push_to_talk"]["wake_enabled"] = self.wake_on.isChecked()
        c["push_to_talk"]["wake_phrases"] = clean_wake_phrases(self.wake.values())
        c["push_to_talk"]["wake_grace_s"] = float(self.wake_grace.value())
        r = c["recognition"]
        r.pop("use_gpu", None)
        r["tier"] = self.tier.currentData()
        r["sensitivity"] = self.sens.currentData()
        r["fillers"] = self.fillers.values()
        f = c["feedback"]
        f["pack"] = self.pack.current() or f["pack"]
        f["volume"] = self.volume.value() / 100
        f["confirmed_on"] = self.confirmed_on.isChecked()
        f["repeat_on"] = self.repeat_on.isChecked()
        f["aborted_on"] = self.aborted_on.isChecked()
        f["unavailable_on"] = self.unavailable_on.isChecked()
        f["callouts"] = {k: s.isChecked() for k, s in self.callout_switches.items()}
        f["callout_notices"] = dict(self._callout_notices)
        f["callout_times"] = dict(self._callout_times)
        f["repeat_volume"] = (
            None
            if self.repeat_volume.value() == self.volume.value()
            else self.repeat_volume.value() / 100
        )
        self.access_page.apply(c)
        self.headtrack_page.apply(c)
        c["behavior"]["only_when_game_focused"] = self.focus_only.isChecked()
        c["behavior"]["tap_ms"] = self.tap.value()
        c["behavior"]["combine"] = self.combine.isChecked()
        c["behavior"]["concurrent"] = self.concurrent.isChecked()
        word = " ".join(self.combine_word.text().lower().split())
        c["behavior"]["combine_word"] = word or "and"
        c["preferences"] = {
            "hold_ms": self.pref_hold.value(),
            "wait_ms": self.pref_wait.value(),
            "after_press_ms": self.pref_after_press.value(),
            "after_hold_ms": self.pref_after_hold.value(),
            "prefer_device": c.get("preferences", {}).get("prefer_device", "keyboard"),
        }
        c["behavior"]["abort_hotkeys"] = self.abort_keys.texts()
        c["behavior"]["voice_abort"] = self.voice_abort.isChecked()
        c["behavior"]["abort_phrases"] = clean_wake_phrases(self.abort_phrases.values())
        c["behavior"].pop("abort_hotkey", None)
        c["behavior"]["mute_hotkeys"] = self.mute_keys.texts()
        c["behavior"]["hide_overlay_hotkeys"] = self.hide_keys.texts()
        c["behavior"]["overlay_focus_hotkeys"] = self.focus_keys.texts()
        c["behavior"]["contract_board_hotkeys"] = self.board_keys.texts()
        k = c.setdefault("contracts", {})
        k["enabled"] = self.contracts_on.isChecked()
        k["pinned"] = self.board_pinned.isChecked()
        k["read_screen"] = self.board_read.isChecked()
        k.pop("strip_on", None)
        k.pop("show_boxes", None)
        k.pop("box_sizes", None)
        c["behavior"]["price_check_hotkeys"] = self.price_keys.texts()
        pr = c.setdefault("prices", {})
        pr["enabled"] = self.prices_on.isChecked()
        pr["phrases"] = clean_wake_phrases(self.price_phrases.values())
        pr["card"] = self.price_card_on.isChecked()
        c.setdefault("notes", {})["enabled"] = self.notes_on.isChecked()
        c.setdefault("message_overlay", {})["enabled"] = self.msg_on.isChecked()
        loc = c.setdefault("location_overlay", {})
        loc["enabled"] = self.location_on.isChecked()
        loc["stardate"] = self.location_date.isChecked()
        for key, field in self.note_phrase_fields.items():
            c["notes"][f"{key}_phrases"] = clean_wake_phrases(field.values())
        if hasattr(self, "notes_opacity"):
            c["notes"]["opacity"] = self.notes_opacity.value() / 100
        c["behavior"].pop("mute_hotkey", None)
        c["behavior"]["overlay_hotkey"] = None  # the Arrange overlay key is gone
        # Layouts act straight away (like Arrange), so the live ones are the ones to keep.
        live = self.service.config
        c["overlay_layouts"] = copy.deepcopy(live.get("overlay_layouts") or {})
        if live.get("overlay_layout"):
            c["overlay_layout"] = live["overlay_layout"]
        else:
            c.pop("overlay_layout", None)
        o = c["overlay"]
        o["enabled"] = self.ov_enabled.isChecked()
        o["show_listening"] = self.ov_listening.isChecked()
        o["live_words"] = self.ov_live.isChecked()
        o["show"] = self.ov_show.currentData()
        o["name"] = " ".join(self.ov_name.text().split())
        o["font_size"] = self.ov_size.value()
        o["body_size"] = self.ov_body.value()
        o["color"] = self.ov_color.color
        o["opacity"] = self.ov_opacity.value() / 100
        o["linger_s"] = self.ov_linger.value()
        # The rest (the keys' text size) is set from the plug-in, maybe while this is open.
        sd = dict(self.service.config.get("streamdeck", {}))
        c["streamdeck"] = {
            **sd,
            "enabled": self.sd_enabled.isChecked(),
            "on_overlay": self.sd_overlay.isChecked(),
        }
        c["screen"] = {"enabled": True, "scan": self.scr_scan.isChecked()}  # OCR: always on
        c.setdefault("updates", {})["check_on_start"] = self.check_updates.isChecked()
        ui = c.setdefault("ui", {})
        ui["whats_new"] = self.show_whats_new.isChecked()
        ui["minimize_to_tray"] = self.tray.isChecked()
        ui["start_with_windows"] = self.startup.isChecked()
        for gone in ("show_toggle_notice", "backdrops", "open_sections"):  # retired settings
            ui.pop(gone, None)
        return c

    WAKE_NEEDED = (
        "⚠ Voice Activated needs a wake phrase. Add one here, or choose another way to talk."
    )

    def save_now(self, show: bool = False) -> bool:
        """Save what's on the pages now. False when something needs fixing first (a
        wake phrase, or a key used twice): it says so, and the last good settings stay.
        `show` opens the page with the problem."""
        self._autosave.stop()
        self.ensure_all()
        if self.mode() == VOICE and not self.wake.values():
            self.wake_warn.setText(self.WAKE_NEEDED)
            self.wake_warn.setVisible(True)
            if show:
                self.nav_to("Voice")
                self.wake.focus_add()
            return False
        if self.wake_warn.text() == self.WAKE_NEEDED:
            self.wake_warn.setVisible(False)
        where, clash = self._hotkey_clash()
        for warn in (self.overlay_warn, self.hotkey_warn):
            warn.setVisible(False)
        if clash:
            warn = self.overlay_warn if where == "Overlays" else self.hotkey_warn
            warn.setText(clash)
            warn.setVisible(True)
            if show:
                self.nav_to(where)
            return False
        mine = self.result_config()
        # Only what changed here since the last save goes onto the live settings, so
        # anything else changed while Settings is open (a tour, an overlay moved) stays.
        c = copy.deepcopy(self.service.config)
        _apply_changes(self._last, mine, c)
        self._last = mine
        if c == self.service.config:
            return True  # nothing new
        before = bool(self.service.config.get("ui", {}).get("start_with_windows"))
        if c["ui"]["start_with_windows"] != before:
            try:
                system.set_start_at_login(c["ui"]["start_with_windows"])
            except OSError:
                c["ui"]["start_with_windows"] = before
        self.service.apply_config(c)
        self.saved.emit()
        return True

    def accept(self) -> None:
        """Close. Something that needs fixing is shown first; Close again leaves it,
        keeping the last good settings."""
        if not self.save_now(show=True) and not self._close_tried:
            self._close_tried = True
            self.saved_note.setText("Fix this, or Close again to leave it as it was.")
            self.saved_note.setVisible(True)
            return
        super().accept()

    def reject(self) -> None:
        """Esc and the window's X close too: there's nothing unsaved to throw away."""
        self.accept()
