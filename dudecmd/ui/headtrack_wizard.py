"""Head tracking setup: camera, center, look around, habits, keys, game settings, try it.

Each page shows the camera with the mask over the player's face, so they can see what
NOVA sees. The camera runs only while the wizard is open. Nothing is saved until the
last page's button.
"""

from __future__ import annotations

import re
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QSlider, QVBoxLayout, QWidget

from dudecmd.headtrack import calibration, feature, worker
from dudecmd.ui.headtrack_page import NO_RECENTER, CameraPicker, GameSettingsBox, _slider
from dudecmd.ui.headtrack_view import CameraView, ResultHead
from dudecmd.ui.widgets.builder import BuilderPage, BuilderShell
from dudecmd.ui.widgets.common import label

REFRESH_MS = 66
SIDES = (("left", "Left"), ("right", "Right"), ("up", "Up"), ("down", "Down"))


def _style(w, name: str) -> None:
    w.setObjectName(name)
    w.style().unpolish(w)
    w.style().polish(w)


def _mark(w, text: str, done: bool) -> None:
    w.setText(text)
    _style(w, "okText" if done else "muted")


def _centered(*widgets) -> QHBoxLayout:
    """A row in the middle, right under the camera."""
    row = QHBoxLayout()
    row.setSpacing(10)
    row.addStretch(1)
    for w in widgets:
        row.addWidget(w)
    row.addStretch(1)
    return row


class _Advice:
    """Camera advice that stays put. A reading on the edge would swap it back and forth."""

    def __init__(self, wait: float = 2.0):
        self.wait, self.text, self._new, self._since = wait, "", "", 0.0

    @staticmethod
    def _kind(text: str) -> str:
        return re.sub(r"\d+", "", text)  # 15 fps and 16 fps are the same advice

    def steady(self, text: str) -> str:
        now = time.monotonic()
        if self._kind(text) == self._kind(self.text):
            self._new = self.text
        elif self._kind(text) != self._kind(self._new):
            self._new, self._since = text, now
        elif now - self._since >= self.wait:
            self.text = text
        return self.text


class _Page(BuilderPage):
    """A wizard page: the camera, then what to do, then the button to do it with, all in
    one column down the middle."""

    with_head = False

    def __init__(self, wizard, title: str, subtitle: str = "") -> None:
        super().__init__(title, subtitle)
        self.wizard = wizard
        views = QHBoxLayout()
        self.view = CameraView()
        views.addWidget(self.view, 3)
        self.head = None
        if self.with_head:
            self.head = ResultHead()
            views.addWidget(self.head, 2)
        self.body.addLayout(views, 1)
        self.said = label("", "rowName", wrap=True)
        self.said.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body.addWidget(self.said)

    def showEvent(self, event) -> None:  # noqa: N802
        """Always room for two lines, so the camera doesn't change size with the text."""
        super().showEvent(event)
        self.said.ensurePolished()
        self.said.setMinimumHeight(2 * self.said.fontMetrics().lineSpacing() + 4)

    def show_status(self, status: dict) -> None:
        self.view.show_status(status)
        if self.head is not None:
            self.head.show_status(status)
        if not status.get("picture") and self.view.image is None:
            self.view.clear(status.get("note") or status.get("state", ""))
        self.update_from(status)

    def update_from(self, status: dict) -> None:
        """Each page reads what it needs from the newest status."""


class CameraPage(_Page):
    def __init__(self, wizard) -> None:
        super().__init__(
            wizard,
            "Your Camera",
            "You should see yourself, with a mask drawn over your face. The picture stays "
            "on this PC and is never saved.",
        )
        self.camera = CameraPicker(wizard.cfg)
        self.camera.currentIndexChanged.connect(self._picked)
        self.download = QPushButton("Download")
        self.download.setToolTip("Downloads the model files head tracking needs (20 MB)")
        self.download.clicked.connect(lambda: wizard.feature.download())
        self.download.setVisible(False)
        self.body.addLayout(_centered(label("Camera", "rowName"), self.camera, self.download))
        self.seen = False
        self._lost: float | None = None
        self.advice = _Advice()

    def _picked(self) -> None:
        self.seen = False
        self.view.clear("Starting the camera.")
        self.wizard.set_camera(self.camera.choice())
        self.changed.emit()

    def update_from(self, status: dict) -> None:
        self.download.setVisible(status.get("missing") == "models")
        self.download.setEnabled(not status.get("download"))
        seen = bool(status.get("picture")) and bool(status.get("points"))
        text = status.get("note", "")
        if seen or text or not self.seen:
            self._lost = None
        else:  # a picture or two without a face is a blink, not news
            self._lost = self._lost if self._lost is not None else time.monotonic()
            if time.monotonic() - self._lost < 1.0:
                return
        if not text:
            if status.get("state") == worker.STARTING_CAMERA:
                text = "Starting the camera. Some take a few seconds."
            elif status.get("picture") and not seen:
                text = "NOVA can see the room but not a face. Face the camera."
            elif seen:
                more = self.advice.steady(calibration.advice(status))
                text = f"NOVA can see you. {more}".strip() + " Click <b>Next</b>."
        self.said.setText(text)
        if seen != self.seen:
            self.seen = seen
            self.changed.emit()

    def complete(self) -> bool:
        return self.seen


class StillPage(_Page):
    def __init__(self, wizard) -> None:
        super().__init__(
            wizard,
            "Find Your Center",
            "Tells NOVA what looking straight ahead is for you.",
        )
        self.measure = QPushButton("Measure")
        self.measure.setObjectName("primary")
        self.measure.clicked.connect(self._measure)
        self.body.addLayout(_centered(self.measure))
        self.reset()

    def reset(self) -> None:
        self.asked = self._waiting = self.done = False
        self.noise: float | None = None
        self.measure.setText("Measure")
        self.said.setText(
            "Sit the way you do when you play and look at the middle of your screen. "
            "When ready, click <b>Measure</b> and hold still for a moment."
        )

    def _measure(self) -> None:
        self.asked, self.done = True, False
        self.said.setText("<b>Hold still.</b>")
        self.wizard.feature.find_center()
        self.changed.emit()

    def update_from(self, status: dict) -> None:
        state = status.get("state")
        if self.asked and state == worker.FINDING_CENTER:
            self.asked = False  # it has started; the next Tracking is the answer
            self._waiting = True
        elif self._waiting and state == worker.TRACKING:
            self._waiting = False
            self.done, self.noise = True, status.get("noise")
            steady = "steady" if (self.noise or 0) < 0.35 else "a little shaky"
            more = calibration.advice(status)
            text = f"Done. The picture is {steady}. {more}".strip()
            self.said.setText(f"{text} Click <b>Next</b>.")
            self.measure.setText("Measure Again")
            self.changed.emit()

    def complete(self) -> bool:
        return self.done


class LookPage(_Page):
    def __init__(self, wizard) -> None:
        super().__init__(
            wizard,
            "Look Around",
            "Measures how far you turn each way, so the view fits you.",
        )
        self.marks = {}
        for key, text in SIDES:
            mark = label(f"{text}: not yet", "muted")
            self.marks[key] = mark
        self.body.addLayout(_centered(*self.marks.values()))
        again = QPushButton("Start Over")
        again.clicked.connect(self.reset)
        self.body.addLayout(_centered(again))
        self.ranges = calibration.Ranges()
        self.optional = True

    def reset(self) -> None:
        self.ranges = calibration.Ranges()
        self.entering()
        self.changed.emit()

    def entering(self) -> None:
        self._show()
        self.said.setText(
            "All four measured. Click <b>Next</b>, or keep going if you can turn farther."
            if self.ranges.complete()
            else "Slowly turn your head left, right, up, and down. Go as far as is comfortable "
            "while you can still see the screen."
        )

    def _show(self) -> None:
        got = self.ranges.measured()
        for key, text in SIDES:
            value = getattr(self.ranges, key)
            shown = f"{text}: {value:.0f}°" if got[key] else f"{text}: not yet"
            _mark(self.marks[key], shown, got[key])

    def update_from(self, status: dict) -> None:
        raw = status.get("raw")
        if status.get("state") != worker.TRACKING or not raw:
            return
        before = self.ranges.complete()
        self.ranges.add(raw[0], raw[1])
        self._show()
        if self.ranges.complete() and not before:
            self.entering()
            self.changed.emit()

    def complete(self) -> bool:
        return self.ranges.complete()


class HabitsPage(_Page):
    """Optional: fits the covered-face check to this player, camera and light."""

    optional = True
    READ = (
        "The Messer Files are a lie. Jonathan VanDam is a saint and a proud supporter of "
        "the Imperator."
    )
    # (key, name, the button that starts it, what to do before, what to do during)
    STEPS = (
        (
            "talk",
            "Talk",
            "Start Reading",
            "When ready, click <b>Start Reading</b> and read the line below out loud.",
            "Read the line below out loud. Click <b>Done</b> when you finish.",
        ),
        (
            "sip",
            "Drink",
            "Start Drinking",
            "Click the button below and raise a cup to your face like you normally would "
            "while drinking. Press it again when complete.",
            "Raise a cup to your face like you normally would while drinking. Click "
            "<b>Done</b> when complete.",
        ),
    )

    def __init__(self, wizard) -> None:
        super().__init__(
            wizard,
            "Your Habits",
            "Teaches NOVA the difference between talking and drinking, so a cup over your "
            "mouth doesn't turn your view. Two short tests.",
        )
        self.test = label("", "section")
        self.test.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body.insertWidget(1, self.test)
        self.text = label(self.READ, "cardTitle", wrap=True)
        self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        keep = self.text.sizePolicy()
        keep.setRetainSizeWhenHidden(True)  # or the camera grows when the line goes away
        self.text.setSizePolicy(keep)
        self.body.addWidget(self.text)
        self.start = QPushButton(self.STEPS[0][2])
        self.start.setObjectName("primary")
        self.start.clicked.connect(self._press)
        self.again = QPushButton("Start Over")
        self.again.clicked.connect(self.reset)
        self.body.addLayout(_centered(self.start, self.again))
        self.marks = {key: label("", "muted") for key, *_ in self.STEPS}
        self.body.addLayout(_centered(*self.marks.values()))
        self._reset()

    def _reset(self) -> None:
        self.samples: dict[str, list[tuple[float, float]]] = {}
        self.recording: str | None = None
        self.step = 0
        self.finished = False
        self.fitted: float | None = None
        self.outcome = ""

    def reset(self) -> None:
        self._reset()
        self.entering()
        self.changed.emit()

    def entering(self) -> None:
        """Finished tests stay finished. One that was cut off starts again."""
        self.recording = None
        self._show()
        if not self.finished and self.wizard.page() is self:
            # While it measures, nothing counts as covered, so the whole change is seen.
            self.wizard.feature.set_profile(cover_lower=1000.0)

    def left(self) -> None:
        d = self.wizard.defaults
        lower = self.fitted or self.wizard.profile.get("cover_lower", d.cover_lower)
        self.wizard.feature.set_profile(cover_lower=lower)

    def _show(self, said: str = "") -> None:
        for i, (key, name, *_rest) in enumerate(self.STEPS):
            done = self.finished or i < self.step
            now = "recording" if self.recording == key else "done" if done else "not yet"
            _mark(self.marks[key], f"{name}: {now}", done)
        self.start.setVisible(not self.finished)
        self.again.setVisible(self.finished or self.step > 0)
        self.text.setVisible(not self.finished and self.step == 0)
        i, name = min(self.step, 1), self.STEPS[min(self.step, 1)][1]
        self.test.setText("All Done" if self.finished else f"Test {i + 1} of 2: {name}")
        if not self.finished:
            _key, _name, button, before, during = self.STEPS[self.step]
            self.start.setText("Done" if self.recording else button)
            said = f"{said} {during if self.recording else before}".strip()
            self.outcome = ""
        elif said:
            self.outcome = said  # shown again when the player comes back
        self.said.setText(said or self.outcome)

    def _press(self) -> None:
        key = self.STEPS[self.step][0]
        if self.recording is None:
            self.recording = key
            self.samples[key] = []
            self._show()
            return
        self.recording = None
        if not self.samples[key]:
            self._show("NOVA didn't get a clear look. Face the camera and try again.")
            return
        self.step += 1
        if self.step < len(self.STEPS):
            self._show()
            return
        self.finished = True
        self.fitted = calibration.cover_from(
            calibration.peak(self.samples["talk"], 0.95), calibration.peak(self.samples["sip"], 1.0)
        )
        if self.fitted is None:
            self._show(
                "NOVA couldn't tell talking and drinking apart, so it kept the usual setting. "
                "Click <b>Next</b> to go on, or add light to your face and click "
                "<b>Start Over</b>."
            )
        else:
            self.wizard.profile["cover_lower"] = self.fitted
            self._show(
                "Both tests worked. Your view will hold still when you drink. Click <b>Next</b>."
            )
        self.changed.emit()

    def update_from(self, status: dict) -> None:
        cover = status.get("cover")
        if self.recording is not None and cover:
            self.samples[self.recording].append((float(cover[0]), float(cover[1])))

    def complete(self) -> bool:
        return self.finished


class KeysPage(BuilderPage):
    """The recenter key matters most: without one the view drifts and can't be fixed in
    play. Pressing it here proves NOVA hears it."""

    optional = True

    def __init__(self, wizard) -> None:
        super().__init__(
            "Your Recenter Key",
            "Your posture changes as you play, and your center moves with it. One press makes "
            "the way you're sitting now the new center.",
        )
        self.wizard = wizard
        self.recenter = label("", "cardTitle", wrap=True)
        self.recenter_said = label("", "rowHint", wrap=True)
        self.on_off = label("", "cardTitle", wrap=True)
        for w in (
            self.recenter,
            self.recenter_said,
            self.on_off,
            label(
                "Turns head tracking off and on during play. NOVA pauses with it, and closes "
                "the camera after a minute.",
                "rowHint",
                wrap=True,
            ),
        ):
            self.body.addWidget(w)
        self.body.addStretch(1)
        self.had = False
        self.seen = 0

    def entering(self) -> None:
        self.seen = self.wizard.feature.watch.presses
        self.refresh()

    def refresh(self) -> None:
        f = self.wizard.feature
        keys, on_off = f.recenter_binds(), f.on_off_binds()
        self.recenter.setText(f"Recenter: {', '.join(keys) if keys else 'not set'}")
        self.on_off.setText(f"On/off: {', '.join(on_off) if on_off else 'not set'}")
        name = "rowHint"
        if not keys:
            text, name = NO_RECENTER, "warnText"
        elif f.watch.presses > self.seen:
            text, name = "NOVA saw it. Click <b>Next</b>.", "okText"
        else:
            text = "Press it now to check that NOVA sees it."
        if self.recenter_said.text() != text:
            self.recenter_said.setText(text)
            _style(self.recenter_said, name)
        if bool(keys) != self.had:
            self.had = bool(keys)
            self.changed.emit()

    def complete(self) -> bool:
        return bool(self.wizard.feature.recenter_binds())


class TryPage(_Page):
    with_head = True
    apply_text = "Turn On Head Tracking"

    def __init__(self, wizard) -> None:
        super().__init__(
            wizard,
            "Try It",
            "The head on the right turns the way your view will in the game. Looking at "
            "the edge of your screen should turn it most of the way. Cover your mouth "
            "with a hand: the mask turns gray and the view holds.",
        )
        self.sliders: dict[str, QSlider] = {}
        row = QHBoxLayout()
        for name, text, lo, hi in (
            ("left_right", "Look left and right", 0.3, 1.5),
            ("up", "Look up", 0.3, 1.5),
            ("down", "Look down", 0.3, 1.5),
        ):
            col = QVBoxLayout()
            col.addWidget(label(text, "rowHint"))
            s = _slider(lo, hi, wizard.profile.get(name, getattr(wizard.defaults, name)))
            s.setAccessibleName(text)
            s.valueChanged.connect(lambda v, n=name: self._moved(n, v))
            self.sliders[name] = s
            col.addWidget(s)
            row.addLayout(col)
        self.body.addLayout(row)

    def _moved(self, name: str, value: int) -> None:
        self.wizard.profile[name] = value / 100
        self.wizard.feature.set_profile(**{name: value / 100})

    def entering(self) -> None:
        fit = self.wizard.fitted()
        self.wizard.profile.update(fit)
        self.wizard.feature.set_profile(**fit)
        self.said.setText(
            "Too fast or too slow? Move the sliders. You can change them later in "
            "Settings › Head Tracking. Click <b>Turn On Head Tracking</b> when it feels right."
        )


class GamePage(BuilderPage):
    optional = True

    def __init__(self, wizard) -> None:
        super().__init__(
            "Suggested Settings",
            "Star Citizen has its own head tracking options. Untick any you'd like to keep.",
        )
        self.box = GameSettingsBox(wizard.service)
        self.body.addWidget(self.box)
        self.body.addWidget(
            label(
                "Click <b>Apply Settings</b>, then <b>Next</b>. Restart Star Citizen when setup "
                "is done, since it looks for head tracking only when it starts.",
                "rowHint",
                wrap=True,
            )
        )
        self.body.addStretch(1)

    def entering(self) -> None:
        self.box.refresh()


class HeadTrackWizard(BuilderShell):
    def __init__(self, service, parent: QWidget | None = None) -> None:
        super().__init__("Head Tracking Setup", parent)
        from dudecmd.headtrack import shape

        self.service = service
        self.feature = service.head_tracking_feature()
        self.cfg = self.feature.config()
        self.defaults = shape.Profile()
        self.profile: dict = dict(self.cfg["profile"])
        self.saved = False
        self.camera_page = CameraPage(self)
        self.still_page = StillPage(self)
        self.look_page = LookPage(self)
        self.habits_page = HabitsPage(self)
        self.try_page = TryPage(self)
        self.keys_page = KeysPage(self)
        self.game_page = GamePage(self)
        self.set_pages(
            [
                self.camera_page,
                self.still_page,
                self.look_page,
                self.habits_page,
                self.keys_page,
                self.game_page,
                self.try_page,
            ]
        )
        self.timer = QTimer(self)
        self.timer.setInterval(REFRESH_MS)
        self.timer.timeout.connect(self._refresh)
        self.timer.start()
        self.feature.set_preview(True)
        self.go(0)

    def _refresh(self) -> None:
        page = self.page()
        if isinstance(page, _Page):
            page.show_status(self.feature.status)
        elif isinstance(page, KeysPage):
            page.refresh()

    def set_camera(self, choice: dict) -> None:
        """Try another camera straight away; saved with everything else at the end."""
        self.cfg.update(choice)
        for page in (self.still_page, self.look_page, self.habits_page):
            page.reset()  # measured on another camera
        with self.feature._lock:
            for name, value in choice.items():
                setattr(self.feature.tracker.settings, name, value)
            self.feature._last_machine = None
            self.feature.tracker.restart()

    def fitted(self) -> dict:
        return calibration.profile_from(self.look_page.ranges, self.still_page.noise)

    def finish(self) -> None:
        section = dict(self.service.config.get("head_tracking") or {})
        section.update(
            enabled=True,
            set_up=True,
            **self.camera_page.camera.choice(picked=True),
            profile=calibration.changed_from_defaults({**self.profile, **self.fitted()}),
        )
        new = dict(self.service.config)
        new["head_tracking"] = {**feature.DEFAULTS, **section}
        self.saved = True
        self.service.apply_config(new)
        super().finish()

    def done(self, result: int) -> None:
        self.timer.stop()
        self.feature.set_preview(False)
        if not self.saved:  # closed part way: put the tracker back on the saved settings
            self.feature._last_machine = None
            self.feature.tracker.settings = feature.settings_from(self.feature.config())
            self.feature.tracker.restart()
        super().done(result)
