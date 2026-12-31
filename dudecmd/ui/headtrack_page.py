"""Settings › Head Tracking: the switch, the camera picture, sensitivity, the game's keys and
options, and what the camera can and can't do."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from dudecmd.headtrack import calibration, feature, shape
from dudecmd.headtrack import game_settings as gs
from dudecmd.ui.headtrack_view import CameraView, ResultHead
from dudecmd.ui.widgets.common import label
from dudecmd.ui.widgets.settings_rows import Segments, Switch

REFRESH_MS = 66
CAMERAS = 4

# (profile field, row name, hint, lowest, highest), in hundredths on the slider
SENSITIVITY = (
    (
        "left_right",
        "Look left and right",
        "Higher turns the view further for the same head movement.",
        0.3,
        1.5,
    ),
    ("up", "Look up", "Higher raises the view further.", 0.3, 1.5),
    ("down", "Look down", "Higher lowers the view further.", 0.3, 1.5),
    ("roll", "Head tilt (roll)", "Tips the view with your head. Lowest keeps it level.", 0.0, 1.5),
    ("lean", "Lean to zoom", "Moves the view closer as you lean in. Lowest is off.", 0.0, 2.0),
    ("steadiness", "Smoothing", "Higher is steadier. Lower responds faster.", 0.5, 2.5),
)

LIMITS = (
    "A camera centered above or below the screen tracks best. Off to the side works too, "
    "with less range on the far side.",
    "Light on your face matters more than the camera. A bright window behind you is the "
    "most common cause of poor tracking.",
    "A camera running at 30 or 60 fps feels quicker. Many webcams drop to 15 fps in a dim room.",
    "The view trails a fast head turn slightly. Infrared trackers don't have that delay.",
    "Glasses are fine. A hand or a cup over your face pauses tracking until it's gone.",
    "Turn FOIP off in the game, or the game holds the camera.",
)


NO_RECENTER = (
    "⚠ You don't have a recenter key yet, and your view will drift off center as you move. "
    "Bind Recenter Head Tracking Device in the game, or use Suggest a Keybind in NOVA."
)


class CameraPicker(QComboBox):
    """The cameras by name. Remembers the camera itself, not its place in the list, which
    changes when another is plugged in. Opening the list looks for new ones."""

    def __init__(self, cfg: dict, parent=None) -> None:
        super().__init__(parent)
        self.setAccessibleName("Camera")
        self.show_saved(cfg)

    def show_saved(self, cfg: dict) -> None:
        name, device = cfg.get("camera_name") or "", cfg.get("camera_id") or ""
        self._fill((int(cfg.get("camera") or 0), name, device))

    def _fill(self, want: tuple[int, str, str]) -> None:
        from dudecmd import system

        index, name, device = want
        found = [(i, n, d) for i, (n, d) in enumerate(system.list_cameras())]
        names = [n for _i, n, _d in found]
        self.blockSignals(True)
        self.clear()
        if not found:  # this system can't name them
            found = [(i, "", "") for i in range(max(CAMERAS, index + 1))]
        pick = None
        for i, n, d in found:
            text = n or f"Camera {i + 1}"
            if names.count(n) > 1:
                text += f" ({names[: i + 1].count(n)})"  # two of the same model
            self.addItem(text, (i, n, d))
            if d and d == device:
                pick = self.count() - 1
        if pick is None and name:
            pick = next((k for k in range(self.count()) if self.itemData(k)[1] == name), None)
            if pick is None:
                self.addItem(f"{name} (not connected)", want)
                pick = self.count() - 1
        self.setCurrentIndex(pick if pick is not None else min(self.count() - 1, max(0, index)))
        self.blockSignals(False)
        self._want, self._shown = want, self.currentIndex()

    def choice(self, picked: bool = False) -> dict:
        """What to save. Until the player picks one, that's what was saved before; setup
        passes picked, since they've just seen themselves on it."""
        same = not picked and self.currentIndex() == self._shown
        index, name, device = self._want if same else self.currentData() or self._want
        return {"camera": int(index), "camera_name": name, "camera_id": device}

    def showPopup(self) -> None:  # noqa: N802
        self._fill(tuple(self.currentData() or (0, "", "")))
        super().showPopup()


def _slider(lo: float, hi: float, value: float) -> QSlider:
    s = QSlider(Qt.Orientation.Horizontal)
    s.setRange(round(lo * 100), round(hi * 100))
    s.setSingleStep(5)
    s.setPageStep(10)
    s.setValue(round(value * 100))
    return s


SUGGESTED_TEXT = "These settings are suggested for first-time players to get used to the controls."


class GameSettingsBox(QWidget):
    """The suggested game options beside the player's own: a tick box for each one NOVA can
    set, and a green check in its place once the game has it."""

    def __init__(self, service, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(6)
        self.lay.addWidget(label(SUGGESTED_TEXT, "rowHint", wrap=True))
        self.rows = QVBoxLayout()
        self.rows.setSpacing(4)
        self.lay.addLayout(self.rows)
        self.said = label("", "rowHint", wrap=True)
        self.lay.addWidget(self.said)
        buttons = QHBoxLayout()
        self.use = QPushButton("Apply Settings")
        self.use.setToolTip("Writes the ticked settings to the game's options")
        self.use.clicked.connect(self.apply)
        self.undo = QPushButton("Restore My Settings")
        self.undo.setToolTip("Restores the game's options from before NOVA changed them")
        self.undo.clicked.connect(self.restore)
        buttons.addWidget(self.use)
        buttons.addWidget(self.undo)
        buttons.addStretch(1)
        self.lay.addLayout(buttons)
        self.boxes: list[tuple[QCheckBox, gs.Option]] = []
        self.refresh()

    def _path(self):
        return gs.attributes_path(self.service.config.get("active_channel"))

    def _sliders(self) -> tuple[float, float]:
        """NOVA's Head tilt and Lean to zoom, which two of the game's options go with."""
        profile = (self.service.config.get("head_tracking") or {}).get("profile") or {}
        return float(profile.get("roll", 0.0)), float(profile.get("lean", 0.0))

    def follow(self) -> None:
        """A slider was moved to or from 0: the list goes with it."""
        if tuple(v > 0 for v in self._sliders()) != self._shown:
            self._say("")
            self.refresh()

    def refresh(self) -> None:
        while self.rows.count():
            item = self.rows.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()  # now: deleting waits, and the new rows go on top
                item.widget().deleteLater()
        self.boxes = []
        path = self._path()
        wanted = gs.options(*self._sliders())
        self._shown = tuple(v > 0 for v in self._sliders())
        mine = gs.read(path, wanted) if path else {}
        for o in wanted:
            done = path is not None and gs.same(mine.get(o.attr), o.value)
            now = mine.get(o.attr)
            if done:
                self.rows.addWidget(self._set_row(o))
                continue
            yours = f"yours: {now if now is not None else 'default'}"
            box = QCheckBox(f"{o.name}: {o.shows}  ({o.kind}, {yours})")
            box.setToolTip(o.why)
            box.setChecked(o.kind != gs.YOUR_CALL)
            box.setEnabled(path is not None)
            box.toggled.connect(self._offer)
            self.rows.addWidget(box)
            self.boxes.append((box, o))
        if path is None:
            self._say(
                "NOVA couldn't find the game's options file. Set these in the game: "
                "Options, then Comms, FOIP, VR & Head Tracking."
            )
        self._offer()
        self.undo.setVisible(path is not None and gs.has_backup(path))

    def _set_row(self, o: gs.Option) -> QWidget:
        """An option the game already has. An empty box here would look like it was undone."""
        row = QWidget()
        row.setToolTip(o.why)
        row.setAccessibleName(f"{o.name}: {o.shows}, already set")
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        row.setMinimumHeight(QCheckBox("X").sizeHint().height())
        mark = label("<b>✓</b>", "okText")
        mark.setFixedWidth(20)  # as wide as a tick box, so the names line up
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(mark)
        lay.addWidget(label(f"{o.name}: {o.shows}"))
        lay.addWidget(label("(already set)", "okText"))
        lay.addStretch(1)
        return row

    def _offer(self, *_args) -> None:
        self.use.setEnabled(bool(self.chosen()))

    def _say(self, text: str, style: str = "rowHint") -> None:
        self.said.setText(text)
        if self.said.objectName() != style:
            self.said.setObjectName(style)
            self.said.style().unpolish(self.said)
            self.said.style().polish(self.said)

    def chosen(self) -> list:
        return [o for box, o in self.boxes if box.isChecked() and box.isEnabled()]

    def apply(self) -> None:
        from dudecmd import system

        path, chosen = self._path(), self.chosen()
        if path is None or not chosen:
            return
        try:
            gs.apply(path, chosen)
        except (system.SystemProblem, OSError) as e:
            self._say(str(e), "warnText")
            return
        self.refresh()
        if len(chosen) == 1:
            told = "✓ 1 setting applied. It takes"
        else:
            told = f"✓ {len(chosen)} settings applied. They take"
        self._say(f"{told} effect the next time Star Citizen starts.", "okText")

    def restore(self) -> None:
        from dudecmd import system

        path = self._path()
        if path is None:
            return
        try:
            gs.restore(path)
        except (system.SystemProblem, OSError) as e:
            self._say(str(e), "warnText")
            return
        self.refresh()
        self._say("Your own settings are back.", "okText")


def state_text(status: dict) -> str:
    """One line for the Status row."""
    if not status.get("enabled") and status.get("state") in (None, "Stopped"):
        return "Off"
    if status.get("paused") and status.get("state") in (None, "Stopped"):
        return "Paused, camera off"
    if status.get("paused"):
        return "Paused"
    state = status.get("state", "Stopped")
    if state == "Stopped":
        return "Waiting for Star Citizen" if not status.get("game") else "Starting"
    if state in ("Tracking", "Face lost", "Holding"):
        if state == "Holding":
            state = "Holding, something is over your face"
        elif status.get("resting"):
            state = "Tracking, resting while you're still"  # the models, not the view
        fps = status.get("fps", 0.0)
        reading = (
            "connected to Star Citizen"
            if status.get("game_reading")
            else "not connected to Star Citizen"
        )
        return f"{state}, {fps:.0f} fps, {reading}"
    return state


class HeadTrackPage:
    """Built by SettingsDialog like its other pages: build() then apply(config)."""

    def __init__(self, dlg) -> None:
        self.dlg = dlg
        self.built = False

    def _cfg(self) -> dict:
        return {**feature.DEFAULTS, **(self.dlg.cfg.get("head_tracking") or {})}

    def build(self) -> QWidget:
        from dudecmd.ui.settings import SLIDER_W, _width, page

        d, cfg = self.dlg, self._cfg()
        profile = shape.Profile.saved(cfg["profile"])
        w, lay = page(
            "Head Tracking",
            "Turn your head and your character's head turns. A webcam is all it needs.",
        )
        self.root = w

        g = d._group(lay, "Head Tracking")
        self.enabled = Switch("Use head tracking", bool(cfg["enabled"]))
        g.row(
            "Use head tracking",
            "Uses your camera while Star Citizen is running.",
            self.enabled,
            keywords="webcam camera trackir opentrack aitrack face head look",
        )
        self.status = label("Off", "muted", wrap=True)
        g.row("Status", "", self.status)
        self.note = g.note(label("", "warnText", wrap=True))
        self.note.setVisible(False)
        self.setup = QPushButton("Redo Setup" if cfg["set_up"] else "Set Up")
        self.setup.setObjectName("primary")
        self.setup.setToolTip("Measures your camera, your resting pose and how far you turn")
        self.setup.clicked.connect(self.run_wizard)
        g.row("Setup", "About two minutes, with your camera on.", self.setup, keywords="wizard")
        self.download = QPushButton("Download")
        self.download.clicked.connect(self._download)
        self.download_row = g.row(
            "Model files", "20 MB, once. They read your head pose on this PC.", self.download
        )
        self.download_row.setVisible(False)

        g = d._group(lay, "Camera")
        views = QHBoxLayout()
        self.camera_view = CameraView()
        self.camera_view.clear("The camera is off. Click Show Camera to see what NOVA sees.")
        self.head_view = ResultHead()
        views.addWidget(self.camera_view, 3)
        views.addWidget(self.head_view, 2)
        holder = QWidget()
        holder.setLayout(views)
        holder.setMinimumHeight(240)
        self.show_camera = QPushButton("Show Camera")
        self.show_camera.setCheckable(True)
        self.show_camera.toggled.connect(self._preview)
        self.center = QPushButton("Find Center")
        self.center.setToolTip("Look at the middle of the screen, then click")
        self.center.clicked.connect(self._find_center)
        self.center.setEnabled(False)
        buttons = QWidget()
        bl = QHBoxLayout(buttons)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(self.show_camera)
        bl.addWidget(self.center)
        g.row(
            "Camera picture",
            "On the left, what NOVA sees. On the right, what the game is told.",
            buttons,
            below=holder,
            keywords="preview mask",
        )
        self.camera = CameraPicker(cfg)
        g.row("Camera", "If you have more than one, pick the one facing you.", self.camera)
        self.boost = Segments([("auto", "Auto"), ("on", "On"), ("off", "Off")])
        self.boost.buttons.get(cfg["boost"], self.boost.buttons["auto"]).setChecked(True)
        g.row(
            "Low-light boost",
            "Lifts a dark picture so your face stands out.",
            self.boost,
            keywords="dim dark room brightness contrast night",
        )

        g = d._group(lay, "Sensitivity")
        self.sliders: dict[str, QSlider] = {}
        for name, title, hint, lo, hi in SENSITIVITY:
            s = _slider(lo, hi, getattr(profile, name))
            self.sliders[name] = s
            g.row(title, hint, _width(s, SLIDER_W), keywords="sensitivity speed curve")
        zone = profile.zone if profile.zone is not None else profile.zone_size()
        self.zone = _slider(0.0, 4.0, zone)
        self.zone_touched = profile.zone is not None
        self.zone.sliderMoved.connect(lambda _v: setattr(self, "zone_touched", True))
        g.row(
            "Deadzone",
            "How far your head can move before the view does.",
            _width(self.zone, SLIDER_W),
            keywords="still zone dead zone center jitter",
        )

        g = d._group(lay, "Game Keybinds")
        self.binds = label("", "muted", wrap=True)
        g.row(
            "Recenter",
            "You'll need this often: your center moves as your posture does.",
            self.binds,
            keywords="recentre reset center key button bind posture drift",
        )
        self.no_recenter = g.note(label(NO_RECENTER, "warnText", wrap=True))
        self.on_off_binds = label("", "muted", wrap=True)
        self.resume = QPushButton("Resume")
        self.resume.setToolTip("Starts NOVA's tracking again without pressing the game's key")
        self.resume.clicked.connect(self._resume)
        self.resume.setVisible(False)
        keys = QWidget()
        kl = QHBoxLayout(keys)
        kl.setContentsMargins(0, 0, 0, 0)
        kl.addWidget(self.on_off_binds)
        kl.addWidget(self.resume)
        g.row(
            "Head tracking on/off",
            "Star Citizen's own key, for use during play.",
            keys,
            keywords="toggle disable pause stop key button bind",
        )
        self.follow = Switch("Pause with the game's key", bool(cfg["follow_game_key"]))
        g.row(
            "Pause with the game's key",
            "NOVA stops tracking too. The camera closes after a minute.",
            self.follow,
            keywords="toggle idle cpu camera off sync",
        )

        g = d._group(lay, "Suggested Settings")
        self.game_settings = GameSettingsBox(d.service)
        g.row(
            "Star Citizen options",
            "",
            below=self.game_settings,
            keywords="suggested game settings foip look ahead smoothing g-force",
        )

        g = d._group(lay, "Camera Tips")
        g.note(label("<br>".join(f"• {line}" for line in LIMITS), "rowHint", wrap=True))

        g = d._group(lay, "Advanced")
        self.far_turns = Switch("Track far turns", bool(cfg["far_turns"]))
        g.row(
            "Track far turns",
            "Keeps tracking when your face turns away from the camera.",
            self.far_turns,
            keywords="profile side freeze lost",
        )
        self.adjusted = g.note(label("", "rowHint", wrap=True))
        self.adjusted.setVisible(False)
        self.adjust = Switch("Adjust settings automatically", not cfg["keep_settings"])
        g.row(
            "Adjust settings automatically",
            "Fine-tunes smoothing and range as you play.",
            self.adjust,
            keywords="learning adapt automatic lock",
        )
        self.notes = Switch("Show tracking alerts", bool(cfg["overlay_notes"]))
        g.row(
            "Show tracking alerts",
            "On the Command Overlay, when tracking stops, pauses, or resumes.",
            self.notes,
            keywords="overlay marker lost paused notification",
        )
        self.remove = QPushButton("Remove")
        self.remove.setToolTip("Puts the game's TrackIR setting back to what it was before NOVA")
        self.remove.clicked.connect(self._remove)
        g.row("Remove from the game", "Also turns head tracking off.", self.remove)
        lay.addStretch(1)

        self.timer = QTimer(w)
        self.timer.setInterval(REFRESH_MS)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        w.destroyed.connect(lambda *_: self._stop_preview())
        self.built = True
        self.refresh()
        return w

    # -- live --

    def _feature(self, make: bool = False):
        service = self.dlg.service
        if service is None:
            return None
        if make and getattr(service, "head_tracking", None) is None:
            return service.head_tracking_feature()
        return getattr(service, "head_tracking", None)

    def refresh(self) -> None:
        if not self.root.isVisible() and self.show_camera.isChecked():
            self.show_camera.setChecked(False)  # another page, or Settings closed
        f = self._feature()
        status = f.status if f is not None else {"state": "Stopped", "enabled": False}
        self.status.setText(state_text(status))
        self.game_settings.follow()
        note = status.get("note", "")
        self.note.setVisible(bool(note))
        if note:
            self.note.setText(note)
        self.download_row.setVisible(status.get("missing") == "models")
        self.download.setEnabled(not status.get("download"))
        if self.show_camera.isChecked():
            self.camera_view.show_status(status)
            self.head_view.show_status(status)
            if not status.get("picture") and self.camera_view.image is None:
                self.camera_view.clear(note or status.get("state", ""))
        self.center.setEnabled(
            status.get("state") in ("Tracking", "Face lost", "Holding", "Finding center")
        )
        self.adjusted.setText(status.get("adjusted", ""))
        self.adjusted.setVisible(bool(status.get("adjusted")))
        binds = f.recenter_binds() if f is not None else []
        if not binds and self.dlg.service is not None:
            from dudecmd.headtrack import recenter

            binds = recenter.RecenterWatch(lambda: None).describe(self.dlg.service.index)
        self.binds.setText(", ".join(binds) if binds else "Not set")
        self.no_recenter.setVisible(not binds)
        on_off = f.on_off_binds() if f is not None else []
        if f is None and self.dlg.service is not None:
            from dudecmd.headtrack import recenter

            watch = recenter.RecenterWatch(lambda: None, recenter.ON_OFF)
            on_off = watch.describe(self.dlg.service.index)
        self.on_off_binds.setText(", ".join(on_off) if on_off else "Not set")
        self.resume.setVisible(bool(status.get("paused")))

    def _preview(self, on: bool) -> None:
        self.show_camera.setText("Hide Camera" if on else "Show Camera")
        f = self._feature(make=on)
        if f is not None:
            f.set_preview(on)
        if not on:
            self.camera_view.clear("The camera is off. Click Show Camera to see what NOVA sees.")

    def _stop_preview(self) -> None:
        f = self._feature()
        if f is not None and f.preview:
            f.set_preview(False)

    def _find_center(self) -> None:
        f = self._feature()
        if f is not None:
            f.find_center()

    def _resume(self) -> None:
        f = self._feature()
        if f is not None:
            f.set_paused(False)

    def _download(self) -> None:
        self._feature(make=True).download()

    def _remove(self) -> None:
        self.enabled.setChecked(False)
        f = self._feature(make=True)
        f.remove()

    def run_wizard(self) -> None:
        from dudecmd.ui.headtrack_wizard import HeadTrackWizard

        self.show_camera.setChecked(False)
        self.dlg.save_now()
        wizard = HeadTrackWizard(self.dlg.service, self.dlg)
        wizard.exec()
        self.reload()

    def reload(self) -> None:
        """The wizard changed the settings: show them."""
        self.dlg.cfg["head_tracking"] = dict(self.dlg.service.config.get("head_tracking") or {})
        cfg = self._cfg()
        profile = shape.Profile.saved(cfg["profile"])
        self.enabled.setChecked(bool(cfg["enabled"]))
        self.setup.setText("Redo Setup" if cfg["set_up"] else "Set Up")
        self.camera.show_saved(cfg)
        for name, s in self.sliders.items():
            s.setValue(round(getattr(profile, name) * 100))
        self.zone_touched = profile.zone is not None
        self.zone.setValue(
            round((profile.zone if self.zone_touched else profile.zone_size()) * 100)
        )
        self.game_settings.refresh()

    # -- saving --

    def apply(self, c: dict) -> None:
        if not self.built:
            return
        section = c.setdefault("head_tracking", {})
        base = {**feature.DEFAULTS, **section}
        profile = dict(base.get("profile") or {})
        for name, s in self.sliders.items():
            profile[name] = s.value() / 100
        if self.zone_touched:
            profile["zone"] = self.zone.value() / 100
        boost = next((k for k, b in self.boost.buttons.items() if b.isChecked()), "auto")
        section.update(
            enabled=self.enabled.isChecked(),
            set_up=bool(base["set_up"]),
            **self.camera.choice(),
            boost=boost,
            far_turns=self.far_turns.isChecked(),
            keep_settings=not self.adjust.isChecked(),
            overlay_notes=self.notes.isChecked(),
            follow_game_key=self.follow.isChecked(),
            profile=calibration.changed_from_defaults(profile),
        )
