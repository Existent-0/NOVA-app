"""Settings › Accessibility: seeing, hearing, speaking, reading. Also the push-to-talk
style rows on the Voice page and Risky Commands on the Commands page (saved with these
settings, where they started).

Built by the Settings dialog (`build`), written back by `apply` into the new config.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QWidget,
)

from dudecmd import system
from dudecmd.ui import access
from dudecmd.ui.widgets.common import label

TALK_MODES = {
    "hold": "Hold the key while you talk",
    "toggle": "Press once to start, press again to stop",
}
AUTO_STOP = {0.0: "Off", 1.0: "After 1 second", 1.5: "After 1.5 seconds", 2.0: "After 2 seconds",
             3.0: "After 3 seconds"}  # fmt: skip
AUTO_MODES = {
    "auto": "Match Windows" if system.IS_WINDOWS else "Match My Desktop",
    "on": "On",
    "off": "Off",
}
TEXT_SIZES = {"normal": "Normal", "large": "Large", "larger": "Larger"}
TOOLTIP_DELAYS = {"quick": "Quick", "normal": "Normal", "slow": "Slow"}
ID_ROLE = 0x0100


def _combo(choices: dict, value) -> QComboBox:
    c = QComboBox()
    for key, text in choices.items():
        c.addItem(text, key)
    i = c.findData(value)
    c.setCurrentIndex(max(0, i))
    return c


def _auto_value(v) -> str:
    if v in (True, "on"):
        return "on"
    if v in (False, "off"):
        return "off"
    return "auto"


class AccessPage:
    """The widgets on the page. `dlg` is the SettingsDialog (for page/card helpers)."""

    def __init__(self, dlg) -> None:
        self.dlg = dlg
        self.restart_now = False

    def build(self) -> QWidget:
        from dudecmd.ui.settings import NUMBER_W, page
        from dudecmd.ui.widgets.settings_rows import LinkButton, Switch

        d = self.dlg
        a = {**_defaults(), **(d.cfg.get("access") or {})}
        if not hasattr(self, "_start"):
            self._start = dict(a)
        w, lay = page("Accessibility", "Make NOVA easier to see, hear, speak to, and use.")

        # -- Seeing --
        g = d._group(lay, "Seeing")
        self.scale = QComboBox()
        for s in access.SCALES:
            self.scale.addItem(f"{s}%", s)
        self.scale.setCurrentIndex(max(0, self.scale.findData(int(a["scale"]))))
        self.restart_btn = LinkButton("Restart Now", "Saves your settings and restarts NOVA")
        self.restart_btn.clicked.connect(self._restart)
        self.scale_row = g.row(
            "Interface scale", "", self.restart_btn, _w(self.scale, NUMBER_W), keywords="zoom"
        )
        self.restart_note = self.scale_row.hint_label
        self.text_size = _combo(TEXT_SIZES, a["text_size"])
        g.row("Text size", "", _w(self.text_size, NUMBER_W), keywords="font bigger")
        self.high_contrast = _combo(AUTO_MODES, _auto_value(a["high_contrast"]))
        self.high_contrast.setToolTip("Black and white with bright, clear colors.")
        g.row("High contrast", "", _w(self.high_contrast, 160))
        self.reduce_motion = _combo(AUTO_MODES, _auto_value(a["reduce_motion"]))
        self.reduce_motion.setToolTip("No spinning splash, no pulsing or fading overlay.")
        g.row("Reduce motion", "", _w(self.reduce_motion, 160), keywords="animation")
        self.big_targets = Switch("Bigger buttons", bool(a["big_targets"]))
        g.row("Bigger buttons", "And bigger tick boxes.", self.big_targets)
        self.focus_outline = Switch("Bold focus outline", bool(a["focus_outline"]))
        g.row("Bold focus outline", "On whatever has keyboard focus.", self.focus_outline)
        self.vision = _combo(access.COLOR_VISION, a.get("color_vision", "standard"))
        self.vision.setAccessibleName("Color vision")
        g.row(
            "Color vision",
            "Colors for ran, missed, and couldn't run.",
            _w(self.vision, 280),
            keywords="color blind colour colorblind deuteranopia protanopia tritanopia",
        )
        self.symbols = Switch("Status symbols", bool(a["status_symbols"]))
        g.row(
            "Status symbols",
            "✓ ⚠ ✕ beside colors, so you don't need to tell green from red.",
            self.symbols,
            keywords="color blind colour",
        )
        if not system.IS_WINDOWS:
            g.note(
                label(
                    "⚠ On Linux, Match My Desktop only reads GNOME's settings. On other "
                    "desktops it may not follow yours; pick On or Off instead.",
                    "warnText",
                    wrap=True,
                )
            )
        self.scale.currentIndexChanged.connect(self._scale_changed)
        self._scale_changed()

        # -- Hearing --
        g = d._group(lay, "Hearing")
        self.visual_only = Switch("Visual only", bool(a["visual_only"]))
        self.visual_only.setToolTip(
            "Mutes the voice and turns the overlay and captions on, so every reply is "
            "something you can see."
        )
        g.row("Visual only", "No sounds. Everything shows on screen.", self.visual_only,
              keywords="deaf")  # fmt: skip
        self.captions = Switch("Captions", bool(a["captions"]))
        g.row("Captions", "Replies written on the overlay.", self.captions, keywords="subtitles")

        # -- Speaking --
        g = d._group(lay, "Speaking")
        self.patient = Switch("Patient listening", bool(a["patient"]))
        self.patient.setToolTip(
            "Waits a little longer for you to finish, keeps listening a moment after you let "
            "go, and accepts a looser match. Wrong commands get a little more likely, so you "
            "may want risky ones to wait for a confirmation phrase."
        )
        g.row("Patient listening", "Waits longer, forgives more.", self.patient)
        self.stutter = Switch("Ignore repeats and false starts", bool(a["stutter"]))
        g.row(
            "Ignore repeats and false starts",
            "“Gear, gear down” still counts.",
            self.stutter,
            keywords="stutter repeated words",
        )
        self.voice_control = Switch("Voice control", bool(a["voice_control"]))
        self.voice_control.setToolTip(
            "“repeat that” or “do that again” · “mute voice commands” · “open commands”, "
            "“open sequences”, “open diagnostics”, “open settings” · “show nova”"
        )
        g.row(
            "Voice control",
            "“Open settings”, “repeat that”, “mute voice commands”.",
            self.voice_control,
            keywords="release let go",
        )

        # -- Reading --
        g = d._group(lay, "Reading")
        self.simple = Switch("Simple mode", bool(a["simple_mode"]))
        self.simple.setToolTip(
            "Hides the mapping picker, key choice, and hold and wait times. Everything keeps "
            "working with your defaults."
        )
        g.row("Simple mode", "Hides timing and advanced options.", self.simple)
        self.tip_delay = _combo(TOOLTIP_DELAYS, a["tooltip_delay"])
        g.row("Tooltips appear", "", _w(self.tip_delay, NUMBER_W))
        self.tips_stay = Switch("Keep tooltips open", bool(a["tooltips_stay"]))
        g.row("Keep tooltips open", "Until the mouse moves away.", self.tips_stay)
        g.row(
            "Keyboard shortcuts",
            "Ctrl+1, 2, and 3 open the pages, Ctrl+4 opens Settings, and Ctrl+K searches "
            "everything.",
            keywords="screen reader narrator nvda keyboard",
        )
        lay.addStretch(1)
        return w

    # -- helpers --
    def talk_rows(self) -> list:
        """Settings › Voice › Push-to-Talk: hold or press once, and stop after silence.
        Saved with the accessibility settings ("access"), where they started."""
        from dudecmd.ui.widgets.settings_rows import SettingRow

        a = {**_defaults(), **(self.dlg.cfg.get("access") or {})}
        self.talk_mode = _combo(TALK_MODES, a["talk_mode"])
        self.talk_mode.setToolTip(
            "Press once to start talking and again when you're done, instead of holding "
            "the key the whole time."
        )
        self.auto_stop = _combo(AUTO_STOP, float(a["auto_stop_s"] or 0.0))
        self.auto_stop.setToolTip(
            "Stops listening on its own once you've gone quiet, so you don't have to let "
            "go or press again."
        )
        return [
            SettingRow("Push-to-talk style", "", self.talk_mode, keywords="toggle press once"),
            SettingRow("Stop on silence", "", _w(self.auto_stop, 160), keywords="auto stop"),
        ]

    def risky_rows(self, g) -> None:
        """Settings › Commands: confirm risky commands, and the phrase that confirms them.
        Saved with the accessibility settings ("access"), because they started out there."""
        from dudecmd.ui.widgets.settings_rows import LinkButton, Switch

        a = {**_defaults(), **(self.dlg.cfg.get("access") or {})}
        self.confirm = Switch("Confirm risky commands", bool(a["confirm_risky"]))
        self.confirm.setToolTip(
            "A misheard command can't set them off: they only run with the confirmation "
            "phrase said right after them."
        )
        edit = self.risky_edit = LinkButton("Edit", "Pick the commands that need confirming")
        edit.clicked.connect(lambda: self.dlg.open_sub("Risky Commands"))
        self.risky_row = g.row(
            "Confirm risky commands",
            'Require a confirmation phrase for certain commands, e.g., "Eject, confirm."',
            edit,
            self.confirm,
            keywords="self destruct eject confirmation",
        )
        self.confirm_phrase = QLineEdit(str(a.get("confirm_phrase") or "confirm"))
        self.confirm_phrase.setPlaceholderText("confirm")
        self.confirm_phrase.setMaxLength(40)
        self.confirm_phrase.setFixedWidth(160)
        self.phrase_row = g.row(
            "Confirmation phrase",
            "",
            self.confirm_phrase,
            keywords="confirm code",
        )
        self.confirm_phrase.textChanged.connect(lambda _t: self._risky_hint())
        self.confirm.toggled.connect(lambda _on: self._risky_hint())
        self.confirm_list = QListWidget()
        self.confirm_list.setObjectName("keyList")
        self.confirm_list.setMinimumHeight(160)
        for aid in a["confirm_actions"]:
            self._add_confirm(aid)
        self._risky_hint()

    def risky_page(self):
        """Settings › Commands › Risky Commands: which commands wait for the phrase."""
        from dudecmd.ui.settings import page, side_buttons

        w, lay = page(
            "Risky Commands",
            "These won't run until you say the confirmation phrase, so a misheard command "
            "can't set them off.",
            back=("Commands", lambda: self.dlg.nav_to("Commands")),
        )
        add = QPushButton("Add")
        add.clicked.connect(self._pick_confirm)
        rm = QPushButton("Remove")
        rm.clicked.connect(self._remove_confirm)
        holder = QWidget()
        holder.setLayout(side_buttons(self.confirm_list, add, rm))
        lay.addWidget(holder)
        lay.addStretch(1)
        return w, lay

    def phrase(self) -> str:
        return " ".join(self.confirm_phrase.text().lower().split()) or "confirm"

    def _risky_hint(self) -> None:
        names = [self.confirm_list.item(i).text() for i in range(self.confirm_list.count())]
        shown = ", ".join(names[:2]) + (f" and {len(names) - 2} more" if len(names) > 2 else "")
        if not names:
            text = "None picked yet. Click Edit to pick some."
        else:
            text = f"Need “{self.phrase()}” after them: {shown}."
        self.risky_edit.setToolTip(text)  # the row keeps its own description
        self.phrase_row.setEnabled(self.confirm.isChecked())

    def _remove_confirm(self) -> None:
        for it in self.confirm_list.selectedItems():
            self.confirm_list.takeItem(self.confirm_list.row(it))
        self._risky_hint()

    def _add_confirm(self, aid: str) -> None:
        for i in range(self.confirm_list.count()):
            if self.confirm_list.item(i).data(ID_ROLE) == aid:
                return
        action = self.dlg.service.action(aid)
        it = QListWidgetItem(action.label if action else aid)
        it.setData(ID_ROLE, aid)
        it.setToolTip(aid)
        self.confirm_list.addItem(it)

    def _pick_confirm(self) -> None:
        from dudecmd.ui.commands_tab import ActionPicker

        dlg = ActionPicker(
            self.dlg.service,
            self.dlg,
            title="Commands to Confirm",
            subtitle="Pick actions that should wait for your confirmation phrase before they run.",
            mark_added=False,
        )
        if dlg.exec() == ActionPicker.DialogCode.Accepted:
            for aid in dlg.chosen():
                self._add_confirm(aid)
            self.confirm.setChecked(True)
            self._risky_hint()

    def _scale_changed(self, *_args) -> None:
        changed = self.scale.currentData() != int(self._start["scale"])
        self.scale_row.set_hint("Takes effect after a restart." if changed else "")
        self.restart_btn.setVisible(changed)

    def _restart(self) -> None:
        self.restart_now = True
        self.dlg.accept()

    def apply(self, c: dict) -> None:
        a = c.setdefault("access", {})
        a.update(
            {
                "talk_mode": self.talk_mode.currentData(),
                "auto_stop_s": float(self.auto_stop.currentData()),
                "patient": self.patient.isChecked(),
                "stutter": self.stutter.isChecked(),
                "voice_control": self.voice_control.isChecked(),
                "confirm_risky": self.confirm.isChecked(),
                "confirm_phrase": self.phrase(),
                "confirm_actions": [
                    self.confirm_list.item(i).data(ID_ROLE)
                    for i in range(self.confirm_list.count())
                ],
                "scale": int(self.scale.currentData()),
                "text_size": self.text_size.currentData(),
                "high_contrast": self.high_contrast.currentData(),
                "big_targets": self.big_targets.isChecked(),
                "focus_outline": self.focus_outline.isChecked(),
                "status_symbols": self.symbols.isChecked(),
                "color_vision": self.vision.currentData(),
                "reduce_motion": self.reduce_motion.currentData(),
                "visual_only": self.visual_only.isChecked(),
                "captions": self.captions.isChecked(),
                "simple_mode": self.simple.isChecked(),
                "tooltip_delay": self.tip_delay.currentData(),
                "tooltips_stay": self.tips_stay.isChecked(),
            }
        )


def _w(widget, px: int):
    widget.setFixedWidth(px)
    return widget


def _defaults() -> dict:
    from dudecmd.store.config import DEFAULTS

    return dict(DEFAULTS.get("access", {}))
