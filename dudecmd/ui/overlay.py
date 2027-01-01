"""On-screen overlay: a small box over the game that shows what you said and whether it ran.

Normally the box is see-through to the mouse and never takes focus, so the game keeps
getting your keys. It appears while you hold push-to-talk (if wanted), shows the result
with a colored edge, then fades away.

The Arrange Overlay hotkey (or Settings › Overlays › Arrange) turns on arrange mode: the
box takes the mouse, shows drag handles on every edge and corner, and a small toolbar
underneath sets the text sizes, text color and background. Done, Esc or the hotkey again
saves it.

A sequence's message step ("🚀 Reload missiles") shows on this overlay, or on a second
one of its own (the same class, with its own place, size and look in "message_overlay").

Overlays only show over Star Citizen in Borderless or Windowed mode; exclusive Fullscreen
draws over everything else.
"""

from __future__ import annotations

import math
import time
from collections import deque

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPropertyAnimation,
    QRect,
    QRectF,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QFontMetricsF,
    QGuiApplication,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import (
    QColorDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QWidget,
)

from dudecmd.ui.widgets.common import PALETTE

MIN_W, MIN_H = 180, 64
DEFAULT_W, DEFAULT_H = 440, 104
SCAN_LINGER_S = 2  # Mining Signatures fades this long after the scan leaves the screen
SCAN_HOLD_S = 8  # ...or this long after the reader last said anything (it stopped)
SCAN_H = 72  # Mining Signatures at first; it fits itself to what it shows
GRIP = 10  # px from an edge that resizes instead of moves
RADIUS = 10
FADE_MS = 800  # appears at once; fades out gently in under a second
LEVEL_BARS = 28  # the live microphone level drawn while listening

SHOW_CHOICES = {
    "both": "What you said and the command",
    "heard": "Only what you said",
    "command": "Only the command",
}
FONT_RANGE = (9, 48)
NAME_MAX = 24  # letters in the assistant's name
BODY_RANGE = (7, 48)  # the small lines can go a little smaller

# What a result looks like: (status, caption)
OK, MISS, FAIL = "ok", "miss", "fail"
PROMPT = "prompt"  # a risky command is waiting for "confirm"
MESSAGE = "message"  # a sequence's message step
SCAN = "scan"  # what a mining scan's signature means
CONFIRM_LINGER_S = 10
CAPTION_FRESH_S = 4.0  # a voice caption belongs with the result shown around the same time

# Settings › Overlays › Large and Clear
LARGE_AND_CLEAR = {
    "font_size": 26,
    "body_size": 18,
    "opacity": 0.95,
    "show": "both",
    "linger_s": 7,
}
HEAD_SIZE, BODY_SIZE = 16, 12  # pt: the headline (what happened) and the lines under it
PAD_Y = 9
# "Working it out…" goes after this long. A long sequence's result still shows at its end.
WORKING_MAX_S = 10
# The badge beside the headline: the result at a glance, without leaning on color.
SYMBOL = {OK: "✓", MISS: "?", FAIL: "!", PROMPT: "!", "working": "…"}


def describe(e) -> tuple[str, str] | None:
    """(status, caption) for a log entry, or None if the overlay should ignore it."""
    if not e.ok and str(e.outcome).startswith("Open Mic"):
        return None  # Open Mic stays quiet unless something runs
    if e.ok:
        return OK, ("Recognized · Test Mode, not sent" if e.dry else "Ran")
    kind = getattr(e, "kind", "")
    if kind == "reject" or not getattr(e, "accepted", False):
        return MISS, ("Didn't catch that" if (e.transcript or "").strip() else "No words heard")
    return FAIL, {
        "unavailable": "No keybind for that",
        "dropped": "Still busy with the last command",
        "aborted": "Aborted",
        "confirm": "Confirmation phrase required",
    }.get(kind, "Couldn't run that")


def entry_note(e, confirm_phrase: str = "confirm") -> str:
    """The small line under what was heard when a command didn't run: why, or what it
    was closest to, so a miss says more than "Didn't catch that"."""
    kind = getattr(e, "kind", "")
    name = e.command if e.command and e.command != "no match" else ""
    if kind == "confirm":
        return f"End with “{confirm_phrase}”"
    if kind in ("unavailable", "dropped", "aborted") or getattr(e, "accepted", False):
        return name
    if not (e.transcript or "").strip():
        return ""
    if name and e.score > 0:
        return f"Closest: {name} ({e.score:.0f}% match)"
    return "No close match"


def status_color(status: str) -> str:
    return {
        OK: PALETTE["success"],
        MISS: PALETTE["warning"],
        FAIL: PALETTE["error"],
        PROMPT: PALETTE["warning"],
        "listening": PALETTE["accent_light"],
        "working": PALETTE["accent_light"],
    }.get(status, PALETTE["accent_light"])


def loudness(rms: float) -> float:
    """A microphone level (RMS, 0..1) as a bar height (0..1) that follows loudness as
    you hear it: -55 dB (room hum) is empty, -10 dB is full. Plain RMS left ordinary
    speech at a few pixels, too small to see on most microphones."""
    if rms <= 0:
        return 0.0
    db = 20 * math.log10(rms)
    return max(0.0, min(1.0, (db + 55) / 45))


def default_geometry(below: int = 0, height: int = DEFAULT_H, right: bool = False) -> QRect:
    """Top center of the main screen; `below` moves it down (the message overlay sits
    under the main one, so both can show at once). `right` puts it on the right side
    instead, clear of the middle where the game shows scans."""
    screen = QGuiApplication.primaryScreen()
    area = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)
    top = area.top() + 80 + below
    x = area.right() - DEFAULT_W - 40 if right else area.center().x() - DEFAULT_W // 2
    return QRect(x, top, DEFAULT_W, height)


def on_a_screen(r: QRect) -> bool:
    """Whether a saved box is on a screen that still exists (monitors come and go)."""
    return any(s.availableGeometry().intersects(r) for s in QGuiApplication.screens())


class ColorButton(QPushButton):
    """A swatch that opens a color picker."""

    changed = Signal(str)

    def __init__(self, color: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("swatch")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Text color")
        self.setFixedSize(46, 26)
        self.clicked.connect(self.pick)
        self.set_color(color)

    def set_color(self, color: str) -> None:
        self.color = QColor(color).name()
        self.setStyleSheet(
            f"QPushButton#swatch {{ background: {self.color}; border: 2px solid "
            f"{PALETTE['border']}; border-radius: 6px; }}"
            f"QPushButton#swatch:hover {{ border-color: {PALETTE['accent_light']}; }}"
        )

    def pick(self) -> None:
        c = QColorDialog.getColor(QColor(self.color), self.window(), "Overlay Text Color")
        if c.isValid():
            self.set_color(c.name())
            self.changed.emit(self.color)


class ArrangeBar(QFrame):
    """The toolbar under the box while arranging it."""

    done = Signal()

    def __init__(self, overlay: Overlay) -> None:
        super().__init__(None)
        self.overlay = overlay
        self.setObjectName("overlayBar")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        cfg = overlay.cfg
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 8, 8)
        lay.setSpacing(10)
        # Two text sizes: the header (what happened, a Sequence's name, the ores) and the
        # body under it (what was heard, the message, the signature).
        head_key, body_key = overlay.size_keys
        head, body = overlay.text_sizes()
        what_head, what_body = overlay.size_hints
        self.size = self.body_size = None
        for text, key, value, rng, tip in (
            ("Header", head_key, head, FONT_RANGE, what_head),
            ("Body", body_key, body, BODY_RANGE, what_body),
        ):
            lay.addWidget(QLabel(text))
            spin = QSpinBox()
            spin.setRange(*rng)
            spin.setSuffix(" pt")
            spin.setValue(value)
            spin.setAccessibleName(f"{text} size")
            spin.setToolTip(tip)
            spin.valueChanged.connect(lambda v, k=key: overlay.set_style(**{k: v}))
            lay.addWidget(spin)
            if self.size is None:
                self.size = spin
            else:
                self.body_size = spin
        self.color = ColorButton(cfg["color"])
        self.color.changed.connect(lambda c: overlay.set_style(color=c))
        lay.addWidget(self.color)
        lay.addSpacing(6)
        lay.addWidget(QLabel(overlay.opacity_label))
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(0, 100)
        self.opacity.setFixedWidth(110)
        self.opacity.setValue(round(float(cfg["opacity"]) * 100))
        self.opacity.setToolTip(overlay.opacity_tip)
        self.opacity.valueChanged.connect(lambda v: overlay.set_style(opacity=v / 100))
        lay.addWidget(self.opacity)
        lay.addSpacing(6)
        if not overlay.scan_mode:  # Mining Signatures stays up while the scan does
            lay.addWidget(QLabel("Stays"))
            self.linger = QSpinBox()
            self.linger.setRange(1, 30)
            self.linger.setSuffix(" s")
            self.linger.setValue(int(cfg.get("linger_s", 4)))
            self.linger.setToolTip("How long a result stays on screen before it fades")
            self.linger.valueChanged.connect(lambda v: overlay.set_style(linger_s=v))
            lay.addWidget(self.linger)
            lay.addSpacing(6)
        reset = QPushButton("Reset")
        reset.setToolTip("Put the overlay back where it started")
        reset.clicked.connect(overlay.reset_geometry)
        lay.addWidget(reset)
        ok = QPushButton("Done")
        ok.setObjectName("primary")
        ok.clicked.connect(self.done)
        lay.addWidget(ok)

    def follow(self, box: QRect) -> None:
        """Sit just under the box, or above it if there's no room below."""
        self.adjustSize()
        screen = QGuiApplication.screenAt(box.center()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        x = box.center().x() - self.width() // 2
        y = box.bottom() + 10
        if y + self.height() > area.bottom():
            y = box.top() - 10 - self.height()
        x = max(area.left() + 4, min(area.right() - self.width() - 4, x))
        y = max(area.top() + 4, y)
        self.move(x, y)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.done.emit()
        else:
            super().keyPressEvent(event)


class Overlay(QWidget):
    """The box itself. `service.config["overlay"]` is read live, so Settings changes apply
    straight away."""

    arranged = Signal()  # arrange mode ended and the layout was saved
    opacity_label = "Background"  # what the Arrange bar's slider changes
    opacity_tip = "How solid the background is"

    def __init__(
        self,
        service,
        save=None,
        *,
        title_font: str = "",
        body_font: str = "",
        key: str = "overlay",
    ) -> None:
        super().__init__(None)
        self.service = service
        self.key = key  # "message_overlay": the second box, for sequence messages only
        self.messages_only = key != "overlay"
        self.scan_mode = key == "scan_overlay"  # the third: mining scan results only
        self.scan = None  # the signatures.Scan it shows
        self.msg_color = ""
        self.title_font = title_font or "Segoe UI"
        self.body_font = body_font or "Segoe UI"
        self.save = save or (lambda: None)  # writes the config to disk
        self.arranging = False
        # The Overlay System (ui/overlays/manager.py) sets these when it registers the box.
        self.manager = None
        self.overlay_name = ""
        self.suppressed = False  # Hide All: keep track of results, but don't show them
        self.overlap = False  # Arrange All: it sits on top of another overlay
        self.status = "idle"  # idle | listening | working | ok | miss | fail
        self.caption = ""
        self.heard = ""
        self.command = ""
        self.note = ""  # under what was heard, when a command didn't run: why
        self.reply = ""  # caption: what the voice said back
        self._reply_t = 0.0
        self._pulse_t0 = time.monotonic()
        self.levels: deque[float] = deque([0.0] * LEVEL_BARS, maxlen=LEVEL_BARS)
        self._drag: tuple[str, QPoint, QRect] | None = None
        self.bar: ArrangeBar | None = None
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self._set_click_through(True)
        self.pulse = QTimer(self)
        self.pulse.setInterval(33)
        self.pulse.timeout.connect(self._tick)
        self._since = 0.0  # when it started showing what it shows
        self.leaving = QTimer(self)
        self.leaving.setInterval(1000)
        self.leaving.timeout.connect(self._check_leaving)
        self.linger = QTimer(self)
        self.linger.setSingleShot(True)
        self.linger.timeout.connect(self._fade_out)
        self.fade = QPropertyAnimation(self, b"windowOpacity", self)
        self.fade.setDuration(FADE_MS)
        self.fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.fade.finished.connect(self._faded)
        self.setGeometry(self.saved_geometry())

    # -- settings --
    @property
    def cfg(self) -> dict:
        if self.key not in self.service.config:
            from dudecmd.store.config import DEFAULTS

            self.service.config[self.key] = dict(DEFAULTS[self.key])
        return self.service.config[self.key]

    @property
    def size_keys(self) -> tuple[str, str]:
        """The config keys of the header and body text sizes. The Command Overlay's are
        its headline and the lines under it; the other two once had one size, font_size,
        that both came from (see text_sizes)."""
        return ("font_size", "body_size") if not self.messages_only else ("head_size", "body_size")

    @property
    def size_hints(self) -> tuple[str, str]:
        """What the header and the body are in this box (the Arrange bar's tooltips)."""
        if self.scan_mode:
            return "The ores and how many", "The signature and the rarity tags"
        if self.messages_only:
            return "The Sequence's name", "The message"
        return "What happened", "What was heard, and why"

    def text_sizes(self) -> tuple[int, int]:
        """(header, body) in points."""
        cfg = self.cfg
        if not self.messages_only:
            return int(cfg.get("font_size", HEAD_SIZE)), int(cfg.get("body_size", BODY_SIZE))
        size = int(cfg.get("font_size", 18 if self.scan_mode else 22))
        if self.scan_mode:
            head, body = max(8, size - 4), max(7, round(size * 0.42))
        else:
            head, body = max(8, round(size * 0.62)), size
        return int(cfg.get("head_size") or head), int(cfg.get("body_size") or body)

    def _message_sizes(self) -> tuple[int, int]:
        """(caption, message) for a Sequence's message. On the Command Overlay it follows
        the headline size; Custom Messages has its own two sizes."""
        if self.messages_only:
            return self.text_sizes()
        size = int(self.cfg.get("font_size", 15))
        return max(8, round(size * 0.62)), size

    @property
    def enabled(self) -> bool:
        if self.messages_only:
            return True  # it only ever shows the messages you put in a sequence
        # Visual Only (Settings › Accessibility) needs the overlay, so it's always on then.
        return bool(self.cfg.get("enabled") or self._access.get("visual_only"))

    @property
    def _below(self) -> int:
        if self.scan_mode:
            return 160
        return DEFAULT_H + 16 if self.messages_only else 0

    @property
    def _height(self) -> int:
        return SCAN_H if self.scan_mode else DEFAULT_H

    @property
    def _access(self) -> dict:
        return self.service.config.get("access") or {}

    def _still(self) -> bool:
        from dudecmd.ui.access import reduce_motion

        return reduce_motion(self.service.config)

    def saved_geometry(self) -> QRect:
        g = self.cfg.get("geometry")
        if isinstance(g, (list, tuple)) and len(g) == 4:
            r = QRect(int(g[0]), int(g[1]), max(MIN_W, int(g[2])), max(MIN_H, int(g[3])))
            return self.fit(r)
        return self.default_spot()

    def default_spot(self) -> QRect:
        """Where it sits until it's moved."""
        return default_geometry(self._below, self._height, self.scan_mode)

    def fit(self, r: QRect) -> QRect:
        """r if it's still on a screen, else this box's own default spot."""
        return r if on_a_screen(r) else self.default_spot()

    def set_style(self, **values) -> None:
        self.cfg.update(values)
        self.fit_scans()
        self.update()

    def reset_geometry(self) -> None:
        self.setGeometry(self.default_spot())
        if self.bar is not None:
            self.bar.follow(self.geometry())

    def settings_changed(self) -> None:
        """Settings were saved: pick up the new look, or hide if turned off."""
        if not self.enabled and not self.arranging:
            self._hide_now()
        self.update()

    def _set_click_through(self, on: bool) -> None:
        visible = self.isVisible()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.NoDropShadowWindowHint
            | (Qt.WindowType.WindowDoesNotAcceptFocus if on else Qt.WindowType.Widget)
            | (Qt.WindowType.WindowTransparentForInput if on else Qt.WindowType.Widget)
        )
        if visible:
            self.show()  # changing flags hides the window

    def _tick(self) -> None:
        if self.status == "listening":
            mic = getattr(self.service, "mic", None)
            level = float(mic.buffer.level) if mic is not None else 0.0
            self.levels.append(loudness(level))
        self.update()

    # -- what it shows --
    def set_state(self, state: str) -> None:
        """Service state: Listening while push-to-talk is held, Processing after."""
        if self.messages_only or self.arranging:
            return
        if state == "Idle":  # muted or not: "Listening…" never outlasts the listening
            if self.status in ("listening", "working"):
                self.linger.start(600)  # released too early, or Open Mic noise: just go away
            return
        if not self.enabled or self.service.muted:
            return
        if self._message_up():
            return  # a sequence's message stays up its full time
        if state == "Listening" and self.cfg.get("show_listening", True):
            self._show("listening", "Listening…", "", "")
        elif state == "Processing" and self.status == "listening":
            self._show("working", "Working it out…", self.heard, "")  # keep the words

    def _check_leaving(self) -> None:
        """Once a second while it's up: whatever it shows must have an end coming. If the
        signal that would take it down never came, it goes anyway."""
        if self.arranging or self.linger.isActive():
            return
        if self.fade.state() == QPropertyAnimation.State.Running:
            return
        up = time.monotonic() - self._since
        if self.status == "listening" and (up < 1 or getattr(self.service, "listening", False)):
            return
        if self.status == "working" and up < WORKING_MAX_S:
            return
        self.linger.start(600)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        self.leaving.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt override
        self.leaving.stop()
        super().hideEvent(event)

    def show_partial(self, text: str) -> None:
        """The words so far, while push-to-talk is held."""
        if self.status != "listening" or self.arranging or not self.cfg.get("live_words", True):
            return
        self.heard = text
        self.fit_text()
        self.update()

    def _message_up(self) -> bool:
        return self.status == MESSAGE and self.linger.isActive()

    def show_message(self, text: str, icon: str = "", color: str = "", name: str = "") -> None:
        """A sequence's message step. Shows even with the result overlay switched off: you
        put it in the sequence to see it."""
        if self.arranging:
            return
        self.msg_color = color or str(self.cfg.get("color") or PALETTE["text"])
        line = f"{icon} {text}".strip() if icon else text
        self._show(MESSAGE, name or "Sequence", "", line)
        more = 1.5 * line.count("\n")  # a list takes longer to read
        self.linger.start(int((float(self.cfg.get("linger_s", 4)) + more) * 1000))

    def show_scan(self, scan) -> None:
        """What the mining scan value on screen means (Settings › Optical Character
        Recognition). The reader sends it every second while the game shows it, and None
        once it's gone: it stays up as long as the scan does, and fades SCAN_LINGER_S
        after. A different value replaces it straight away."""
        if self.arranging:
            return
        if scan is None:  # gone from the screen
            if (
                self.status == SCAN
                and self.isVisible()
                and self.fade.state() != (QPropertyAnimation.State.Running)
            ):
                self.linger.start(SCAN_LINGER_S * 1000)
            return
        same = self.status == SCAN and self.isVisible() and self.scan == scan
        self.scan = scan
        if same and self.fade.state() != QPropertyAnimation.State.Running:
            self.linger.start(SCAN_HOLD_S * 1000)  # still there: stay up
            return
        self._show(SCAN, "", "", "")
        self.fit_scans()
        self.linger.start(SCAN_HOLD_S * 1000)

    def show_entry(self, e) -> None:
        if self.messages_only or not self.enabled or self.arranging:
            return
        if _from_macro_pad(e) and not (self.service.config.get("streamdeck") or {}).get(
            "on_overlay", False
        ):
            return  # Settings › Macro Pad: presses stay off the overlay
        what = describe(e)
        if what is None:
            if self.status in ("listening", "working"):
                self.linger.start(600)
            return
        status, caption = what
        if status == OK and self._message_up():
            return  # the sequence that showed the message finished: keep the message up
        heard = (e.transcript or "").strip()
        command = e.command if status == OK else ""
        phrase = (self.service.config.get("access") or {}).get("confirm_phrase") or "confirm"
        note = "" if status == OK else entry_note(e, phrase)
        if time.monotonic() - self._reply_t > CAPTION_FRESH_S:
            self.reply = ""
        self._show(status, caption, heard, command, keep_reply=True, note=note)
        self.fit_text()
        self.linger.start(int(float(self.cfg.get("linger_s", 4)) * 1000))

    def show_caption(self, text: str) -> None:
        """What the voice just said, written out (Settings › Accessibility › Captions)."""
        from dudecmd.ui.access import captions_on

        if self.messages_only or not captions_on(self.service.config):
            return
        self.reply, self._reply_t = text, time.monotonic()
        if self.isVisible() and self.status not in ("idle", "listening", "working"):
            self.linger.start(int(float(self.cfg.get("linger_s", 4)) * 1000))
            self.fit_text()
            self.update()

    def show_prompt(self, text: str) -> None:
        """A risky command is waiting: "Say “confirm” to run Self Destruct"."""
        if self.messages_only or self.arranging:
            return
        self._show(PROMPT, "⚠ Waiting for you to confirm", "", text)
        self.linger.start(CONFIRM_LINGER_S * 1000)

    def _show(
        self,
        status: str,
        caption: str,
        heard: str,
        command: str,
        keep_reply: bool = False,
        note: str = "",
    ) -> None:
        self.status, self.caption, self.heard, self.command = status, caption, heard, command
        self.note = note
        self._since = time.monotonic()
        if not keep_reply:
            self.reply = ""
        if self.suppressed:  # Hide All: nothing shows, and nothing animates unseen
            return
        self.linger.stop()
        self.fade.stop()
        self.setWindowOpacity(1.0)
        if status == "listening":
            self.levels.extend([0.0] * LEVEL_BARS)
        if status == "listening" or (status == "working" and not self._still()):
            self._pulse_t0 = time.monotonic()
            self.pulse.start()
        else:
            self.pulse.stop()
        if not self.isVisible():
            self.setGeometry(self.saved_geometry())
            self.show()
        self.raise_()  # stay above a borderless game window
        self.fit_text()
        self.update()

    def _fade_out(self) -> None:
        if self.arranging:
            return
        if self._still():  # Reduce motion: just go
            self._hide_now()
            return
        self.fade.setStartValue(self.windowOpacity())
        self.fade.setEndValue(0.0)
        self.fade.start()

    def _faded(self) -> None:
        if self.windowOpacity() <= 0.01 and not self.arranging:
            self._hide_now()

    def clear(self) -> None:
        """Take down whatever it shows, straight away."""
        self._hide_now()

    def _hide_now(self) -> None:
        self.pulse.stop()
        self.linger.stop()
        self.fade.stop()
        self.status = "idle"
        self.hide()
        self.setWindowOpacity(1.0)

    # -- arrange mode --
    def toggle_arrange(self) -> None:
        if self.arranging:
            self.end_arrange()
        else:
            self.arrange()

    def arrange(self, bar: bool = True) -> None:
        """bar=False: Arrange All, where one bar serves every overlay."""
        self.arranging = True
        self.linger.stop()
        self.fade.stop()
        self.pulse.stop()
        self.setWindowOpacity(1.0)
        self.setGeometry(self.saved_geometry())
        self.fit_scans()
        self._set_click_through(False)
        self.show()
        self.raise_()
        if bar:
            if self.bar is None:
                self.bar = ArrangeBar(self)
                self.bar.done.connect(self.end_arrange)
            self.bar.follow(self.geometry())
            self.bar.show()
            self.bar.raise_()
            self.bar.activateWindow()
        self.update()

    def end_arrange(self, quiet: bool = False) -> None:
        """quiet: Arrange All ends them all and says so once."""
        if not self.arranging:
            return
        self.arranging = False
        g = self.geometry()
        self.cfg["geometry"] = [g.x(), g.y(), g.width(), g.height()]
        self.save()
        if self.bar is not None:
            self.bar.hide()
        self._set_click_through(True)
        self.overlap = False
        self._hide_now()
        if not quiet:
            self.arranged.emit()

    def _edge(self, pos: QPoint) -> str:
        """Which part of the box the mouse is on: "" (inside) or a mix of l/r/t/b."""
        w, h = self.width(), self.height()
        e = ""
        if pos.y() < GRIP:
            e += "t"
        elif pos.y() > h - GRIP:
            e += "b"
        if pos.x() < GRIP:
            e += "l"
        elif pos.x() > w - GRIP:
            e += "r"
        return e

    CURSORS = {
        "": Qt.CursorShape.SizeAllCursor,
        "l": Qt.CursorShape.SizeHorCursor,
        "r": Qt.CursorShape.SizeHorCursor,
        "t": Qt.CursorShape.SizeVerCursor,
        "b": Qt.CursorShape.SizeVerCursor,
        "tl": Qt.CursorShape.SizeFDiagCursor,
        "br": Qt.CursorShape.SizeFDiagCursor,
        "tr": Qt.CursorShape.SizeBDiagCursor,
        "bl": Qt.CursorShape.SizeBDiagCursor,
    }

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if not self.arranging or event.button() != Qt.MouseButton.LeftButton:
            return
        self._drag = (self._edge(event.position().toPoint()), QCursor.pos(), self.geometry())

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt override
        if not self.arranging:
            return
        if self._drag is None:
            self.setCursor(self.CURSORS[self._edge(event.position().toPoint())])
            return
        edge, start, g0 = self._drag
        d = QCursor.pos() - start
        r = resize_rect(g0, edge, d.x(), d.y())
        if self.manager is not None and self.manager.arranging_all:
            r = self.manager.snap(self, r, edge)
        self.setGeometry(r)
        if self.bar is not None and self.bar.isVisible():
            self.bar.follow(self.geometry())
        if self.manager is not None:
            self.manager.moved()

    def mouseReleaseEvent(self, _event) -> None:  # noqa: N802 - Qt override
        self._drag = None

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self.arranging and event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Return):
            if self.manager is not None and self.manager.arranging_all:
                self.manager.end_arrange_all()
            else:
                self.end_arrange()

    # -- drawing --
    def _strip(self, max_width: float) -> _Strip:
        scan = _scan_preview() if self.arranging else self.scan
        head, body = self.text_sizes()
        # Measured on this window, so the sizes match the screen it draws on: with two
        # screens at different Windows scaling, the default metrics can be the other
        # screen's, and the ore's name was cut to "I…".
        return _Strip(scan, self.title_font, head, body, max_width, device=self)

    def _scan_height(self, width: int) -> int:
        """How tall Mining Signatures has to be at this width to show everything."""
        hint = 22 if self.arranging else 0
        return math.ceil(self._strip(width - STRIP_PAD).height + hint)

    def fit_scans(self) -> None:
        """Fit Mining Signatures to what it shows. The saved width is the most it takes:
        a short result makes a short strip, kept against the side of the screen it's on.
        While arranging it shows at the saved width, so you can set it."""
        if not self.scan_mode:
            return
        if self.arranging:
            need = self._scan_height(self.width())
            if need != self.height():
                self.resize(self.width(), need)
                if self.bar is not None:
                    self.bar.follow(self.geometry())
            return
        g = self.saved_geometry()
        strip = self._strip(g.width() - STRIP_PAD)
        # A few px spare: rounding on a scaled screen never costs the name its letters.
        w = min(g.width(), int(math.ceil(strip.width + STRIP_PAD)) + STRIP_SPARE)
        x = _strip_x(g, w)
        target = QRect(x, g.top(), w, math.ceil(strip.height))
        if target != self.geometry():
            self.setGeometry(target)

    def _widen(self) -> None:
        g = self.saved_geometry()
        if self.arranging or self.width() >= g.width():
            return
        self.setGeometry(QRect(g.left(), self.y(), g.width(), self.height()))

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        if self.scan_mode and (self.arranging or self.status == SCAN):
            QTimer.singleShot(0, self.fit_scans)

    def _draw_levels(self, p: QPainter, area: QRectF, color: QColor) -> None:
        """Bars showing the live microphone level: proof it can hear you."""
        h = min(area.height(), 34.0)
        if h < 8:
            return
        gap = 3.0
        bar_w = max(2.0, (min(area.width(), 260.0) - gap * (LEVEL_BARS - 1)) / LEVEL_BARS)
        mid = area.top() + h / 2
        c = QColor(color)
        p.setPen(Qt.PenStyle.NoPen)
        working = self.status == "working"
        for i, level in enumerate(self.levels):
            if working:  # a calm wave while it works out what you said
                t = time.monotonic() - self._pulse_t0
                level = 1.6 * (0.25 + 0.2 * math.sin(t * 6 - i * 0.45))
            bh = max(3.0, h * min(1.0, level))
            c.setAlphaF(0.35 + 0.65 * min(1.0, level))
            p.setBrush(c)
            x = area.left() + i * (bar_w + gap)
            p.drawRoundedRect(QRectF(x, mid - bh / 2, bar_w, bh), bar_w / 2, bar_w / 2)

    def _lines(self, status, heard, command, note, accent, text_color, message):
        """The lines under the caption row: (text, font, color)."""
        title_font, body_family = self.title_font, self.body_font
        size = int(self.cfg.get("font_size", 15))
        show = self.cfg.get("show", "both")
        lines: list[tuple[str, QFont, QColor]] = []
        if message:  # one big line in the message's own color
            f = QFont(title_font, self._message_sizes()[1])
            f.setWeight(QFont.Weight.DemiBold)
            c = QColor(accent if not self.arranging else text_color)
            lines += [(line, f, c) for line in command.split("\n")]
            return lines
        # What was heard: always on a miss, where it's the thing to go on.
        if heard and (show in ("both", "heard") or note):
            f = QFont(body_family, size)
            lines.append((f"“{heard}”", f, text_color))
        if command and show in ("both", "command"):
            f = QFont(title_font, max(8, round(size * (0.8 if show == "both" and heard else 1.0))))
            f.setWeight(QFont.Weight.DemiBold)
            c = (
                QColor(text_color)
                if show == "command" or not heard
                else QColor(status_color(status))
            )
            lines.append((("→ " if show == "both" and heard else "") + command, f, c))
        if note:  # why it didn't run, or what it was closest to
            f = QFont(body_family, max(8, round(size * 0.72)))
            lines.append((note, f, QColor(PALETTE["muted"])))
        if self.reply and not self.arranging:
            f = QFont(body_family, max(8, round(size * 0.85)))
            f.setItalic(True)
            lines.append((f"🔊 {self.reply}", f, QColor(PALETTE["muted"])))
        return lines

    # -- the result card: a badge, a headline, and smaller body lines under it --
    def _card(self, status, caption, heard, command, note):
        """(symbol, headline, headline color, body lines). A body line is a list of
        (text, color) pieces, drawn one after another."""
        text = QColor(self.cfg.get("color", PALETTE["text"]))
        muted = QColor(PALETTE["muted"])
        tone = QColor(status_color(status))
        show = self.cfg.get("show", "both")
        body: list[list[tuple[str, QColor]]] = []

        def said(words):
            body.append([("Heard ", muted), (f"“{words}”", text)])

        sym = SYMBOL.get(status, "")
        if status in ("listening", "working"):
            if heard:
                body.append([(f"“{heard}”", text)])
            return sym, caption, tone, body
        if status == OK:
            head = heard if show == "heard" and heard else command or caption
            if "Test Mode" in caption:
                body.append([("Test Mode, not sent", muted)])
            if heard and show == "both":
                said(heard)
            return sym, head, text, body
        if status == PROMPT:
            if command:
                body.append([(command, text)])
            return sym, caption.lstrip("⚠ ").strip(), tone, body
        if heard:
            said(heard)
        if note:
            body.append([(note, muted)])
        return sym, caption, tone, body

    def _card_fonts(self) -> tuple[QFont, QFont]:
        head = QFont(self.title_font, int(self.cfg.get("font_size", HEAD_SIZE)))
        head.setWeight(QFont.Weight.DemiBold)
        body = QFont(self.body_font, int(self.cfg.get("body_size", BODY_SIZE)))
        return head, body

    @property
    def speaker(self) -> str:
        """What the assistant is called, shown over what it says. Empty: not shown."""
        return " ".join(str(self.cfg.get("name") or "").split())[:NAME_MAX]

    def _name_font(self) -> QFont:
        f = QFont(
            self.title_font, max(BODY_RANGE[0], round(self._card_fonts()[1].pointSize() * 0.85))
        )
        f.setWeight(QFont.Weight.DemiBold)
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 108)
        return f

    def _name_height(self) -> int:
        return QFontMetrics(self._name_font()).height() if self.speaker else 0

    def _card_height(self, body_lines: int) -> int:
        head, body = self._card_fonts()
        hm, bm = QFontMetrics(head), QFontMetrics(body)
        reply = 1 if self.reply and not self.arranging else 0
        bars = 26 if self.status in ("listening", "working") else 0  # the mic level
        lines = (body_lines + reply) * (bm.height() + 1)
        return int(PAD_Y * 2 + self._name_height() + hm.height() + lines + 2 + bars)

    def _paint_card(self, p: QPainter, r: QRectF, status: str, accent: QColor) -> float:
        """Draw the card; returns where the text ends (the levels go under it)."""
        if self.arranging:
            caption, heard, command, note = "Ran", "landing gear", "Landing System (Toggle)", ""
        else:
            caption, heard, command, note = self.caption, self.heard, self.command, self.note
        sym, head_text, head_color, body = self._card(status, caption, heard, command, note)
        if self.reply and not self.arranging:
            body.append([(f"🔊 {self.reply}", QColor(PALETTE["muted"]))])
        head, body_font = self._card_fonts()
        hm, bm = QFontMetrics(head), QFontMetrics(body_font)
        # The badge: a tinted circle with the result's symbol, as tall as the headline.
        d = max(18.0, hm.height() * 0.92)
        top = r.top() + PAD_Y + self._name_height()
        bx, by = r.left() + 14, top + (hm.height() - d) / 2
        fill = QColor(accent)
        fill.setAlphaF(fill.alphaF() * 0.24)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fill)
        p.drawEllipse(QRectF(bx, by, d, d))
        if sym:
            sf = QFont(self.title_font)
            sf.setPixelSize(max(9, round(d * 0.6)))
            sf.setWeight(QFont.Weight.Bold)
            p.setFont(sf)
            p.setPen(accent)
            p.drawText(QRectF(bx, by, d, d), Qt.AlignmentFlag.AlignCenter, sym)
        else:  # listening: a solid dot that breathes with the pulse
            p.setBrush(accent)
            p.drawEllipse(QRectF(bx + d * 0.32, by + d * 0.32, d * 0.36, d * 0.36))
        left = bx + d + 12
        width = r.right() - 12 - left
        if self.speaker:  # who's talking, over what it says
            nf = self._name_font()
            nm = QFontMetrics(nf)
            p.setFont(nf)
            p.setPen(QColor(PALETTE["accent_light"]))
            p.drawText(
                QRectF(left, r.top() + PAD_Y, width, nm.height()),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                nm.elidedText(self.speaker, Qt.TextElideMode.ElideRight, int(width)),
            )
        y = top
        p.setFont(head)
        p.setPen(head_color)
        p.drawText(
            QRectF(left, y, width, hm.height()),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            hm.elidedText(head_text, Qt.TextElideMode.ElideRight, int(width)),
        )
        y += hm.height() + 1
        for line in body:
            if y + bm.height() > r.bottom() - 2:
                break
            x = left
            for i, (piece, color) in enumerate(line):
                f = QFont(body_font)
                if piece.startswith("🔊"):
                    f.setItalic(True)
                fm = QFontMetrics(f)
                room = int(left + width - x)
                if room <= fm.horizontalAdvance("…"):
                    break
                shown = fm.elidedText(piece, Qt.TextElideMode.ElideRight, room)
                p.setFont(f)
                p.setPen(color)
                p.drawText(
                    QRectF(x, y, room, bm.height()),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    shown,
                )
                x += fm.horizontalAdvance(shown)
                if shown != piece and i < len(line) - 1:
                    break
            y += bm.height() + 1
        return y

    def fit_text(self) -> None:
        """Grow taller than the saved size when a result has more to say than fits, so
        no line is dropped; back to the saved size when it fits again."""
        if self.scan_mode or self.arranging:
            return
        if self.status != MESSAGE:
            body = self._card(self.status, self.caption, self.heard, self.command, self.note)[3]
            h = max(self.saved_geometry().height(), self._card_height(len(body)))
            if h != self.height():
                self.resize(self.width(), h)
            return
        text = QColor(self.cfg.get("color", PALETTE["text"]))
        lines = self._lines(
            self.status, self.heard, self.command, self.note, text, text, self.status == MESSAGE
        )
        cap_h = QFontMetrics(QFont(self.title_font, self._message_sizes()[0])).height() + 4
        need = 1 + 10 + cap_h + sum(QFontMetrics(f).height() + 2 for _t, f, _c in lines) + 12
        h = max(self.saved_geometry().height(), int(need))
        if h != self.height():
            self.resize(self.width(), h)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        cfg = self.cfg
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        bg = QColor(PALETTE["background"])
        bg.setAlphaF(max(0.0, min(1.0, float(cfg.get("opacity", 0.8)))))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(r, RADIUS, RADIUS)

        if self.arranging:
            status = SCAN if self.scan_mode else MESSAGE if self.messages_only else OK
        else:
            status = self.status
        if status == SCAN:
            self._paint_strip(p, r)
            p.end()
            return
        message = status == MESSAGE
        if message:
            preview = self.arranging and not self.msg_color
            accent = QColor(PALETTE["accent_light"] if preview else self.msg_color)
        else:
            accent = QColor(status_color(status))
        if self.status in ("listening", "working") and not self.arranging and not self._still():
            # A slow breathing pulse while it listens.
            phase = (time.monotonic() - self._pulse_t0) * (2.2 if self.status == "working" else 1.4)
            accent.setAlphaF(0.45 + 0.55 * (0.5 + 0.5 * math.sin(phase * math.pi)))
        if message:  # a sequence's message: a colored edge on the left, in its color
            shape = QPainterPath()
            shape.addRoundedRect(r, RADIUS, RADIUS)
            p.save()
            p.setClipPath(shape)
            p.fillRect(QRectF(r.left(), r.top(), 5, r.height()), accent)
            p.restore()
        border = QColor(PALETTE["accent_light"] if self.arranging else PALETTE["border"])
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(
            QPen(
                border,
                2 if self.arranging else 1,
                Qt.PenStyle.DashLine if self.arranging else Qt.PenStyle.SolidLine,
            )
        )
        p.drawRoundedRect(r, RADIUS, RADIUS)

        if not message:
            y = self._paint_card(p, r, status, accent)
            if self.status in ("listening", "working") and not self.arranging:
                left = r.left() + 14
                self._draw_levels(
                    p, QRectF(left, y + 2, r.width() - 26, r.bottom() - y - 8), accent
                )
            if self.arranging:
                self._paint_arrange(p, r)
            p.end()
            return
        title_font = self.title_font
        cap_size = self._message_sizes()[0]
        text_color = QColor(cfg.get("color", PALETTE["text"]))
        left = r.left() + 18
        width = r.width() - 30
        y = r.top() + 10

        note = ""
        if self.arranging and self.messages_only:
            caption, heard, command = "Message preview", "", "🚀 Reload missiles"
        elif self.arranging:
            caption, heard, command = "Overlay preview", "landing gear", "Landing System (Toggle)"
        else:
            caption, heard, command, note = self.caption, self.heard, self.command, self.note

        lines = self._lines(status, heard, command, note, accent, text_color, message)
        # A small box may not fit the caption line: then it joins the status row instead.
        if self.reply and not self.arranging:
            cap_h = QFontMetrics(QFont(title_font, cap_size)).height() + 4
            need = cap_h + sum(QFontMetrics(f).height() + 2 for _t, f, _c in lines)
            if y + need > r.bottom() - 4:
                lines.pop()
                caption = f"{caption}  ·  🔊 {self.reply}"

        # Caption row: status dot and what happened.
        cap = QFont(title_font, cap_size)
        cap.setWeight(QFont.Weight.DemiBold)
        cap.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 104)
        fm = QFontMetrics(cap)
        dot = max(7, fm.ascent() * 0.6)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        p.drawEllipse(QRectF(left, y + (fm.height() - dot) / 2, dot, dot))
        p.setFont(cap)
        p.setPen(accent if message else QColor(status_color(status)))
        cap_rect = QRectF(left + dot + 8, y, width - dot - 8, fm.height())
        p.drawText(
            cap_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            fm.elidedText(caption, Qt.TextElideMode.ElideRight, int(cap_rect.width())),
        )
        y += fm.height() + 4

        for text, f, c in lines:
            fm = QFontMetrics(f)
            if y + fm.height() > r.bottom() - 4:
                break
            p.setFont(f)
            p.setPen(c)
            p.drawText(
                QRectF(left, y, width, fm.height()),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                fm.elidedText(text, Qt.TextElideMode.ElideRight, int(width)),
            )
            y += fm.height() + 2

        # Under the words so far (if any): the microphone level while you talk, a calm
        # wave while it works out what you said.
        if self.status in ("listening", "working") and not self.arranging:
            self._draw_levels(p, QRectF(left, y + 2, width, r.bottom() - y - 10), accent)

        if self.arranging:
            self._paint_arrange(p, r)
        p.end()

    def _paint_arrange(self, p: QPainter, r: QRectF) -> None:
        """Arrange mode: how to move it, and a handle on each corner. In Arrange All the
        bar says how, so the corner says which overlay it is instead, and the edge turns to
        a warning while it covers another one."""
        hint = QFont(self.body_font, 8)
        p.setFont(hint)
        corner = r.adjusted(14, 0, -14, -6)
        bottom_right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom
        if self.manager is not None and self.manager.arranging_all:
            p.setPen(QColor(PALETTE["warning"] if self.overlap else PALETTE["text"]))
            p.drawText(
                corner,
                bottom_right,
                self.overlay_name + ("  ·  Covers another overlay" if self.overlap else ""),
            )
            if self.overlap:
                p.save()
                p.setPen(QPen(QColor(PALETTE["warning"]), 2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(r.adjusted(1, 1, -1, -1), RADIUS, RADIUS)
                p.restore()
        else:
            p.setPen(QColor(PALETTE["muted"]))
            p.drawText(corner, bottom_right, "Drag to move · drag an edge or corner to resize")
        # Corner handles
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(PALETTE["accent_light"]))
        for cx, cy in (
            (r.left(), r.top()),
            (r.right(), r.top()),
            (r.left(), r.bottom()),
            (r.right(), r.bottom()),
        ):
            p.drawEllipse(QRectF(cx - 4, cy - 4, 8, 8))

    def _paint_strip(self, p: QPainter, r: QRectF) -> None:
        """Mining Signatures: one compact strip. What the value means on top (Quantainium
        × 2  LEGENDARY, with a dot between the options when it could be more than one),
        and the signature itself small underneath. The edge takes the rarity's color."""
        strip = self._strip(r.width() + 2 - STRIP_PAD)
        if strip.squeezed and not self.arranging and self.width() < self.saved_geometry().width():
            # Narrower than it measured (the window was rescaled on the way to its
            # screen): take the saved width rather than cut a name short.
            QTimer.singleShot(0, self._widen)
        bg = QColor(PALETTE["background"])
        bg.setAlphaF(max(0.0, min(1.0, float(self.cfg.get("opacity", 0.85)))))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(r, RADIUS, RADIUS)
        shape = QPainterPath()
        shape.addRoundedRect(r, RADIUS, RADIUS)
        p.save()
        p.setClipPath(shape)
        p.fillRect(QRectF(r.left(), r.top(), 5, r.height()), strip.edge)
        p.restore()
        border = QColor(PALETTE["accent_light"] if self.arranging else PALETTE["border"])
        dash = Qt.PenStyle.DashLine if self.arranging else Qt.PenStyle.SolidLine
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(border, 2 if self.arranging else 1, dash))
        p.drawRoundedRect(r, RADIUS, RADIUS)
        text = QColor(self.cfg.get("color", PALETTE["text"]))
        strip.draw(p, r.left() - 1 + STRIP_LEFT, r.top() - 1, text)
        if self.arranging:
            self._paint_arrange(p, r)


RARITY_COLORS = {
    "Legendary": "warning",
    "Epic": "accent_light",
    "Rare": "info",
    "Uncommon": "success",
    "Common": "muted",
}


def _scan_preview():
    from dudecmd.ocr.signatures import Scan, identify

    return Scan(6340, tuple(identify(6340)))


def _side(g: QRect) -> str:
    """Which edge of the saved box a short strip keeps: "left" or "right" when the box sits
    toward that side of its screen, "middle" when it's in the middle third, where a
    strip pinned to one edge would look like it moved."""
    screen = QGuiApplication.screenAt(g.center()) or QGuiApplication.primaryScreen()
    area = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)
    off = g.center().x() - area.center().x()
    if abs(off) <= area.width() / 6:
        return "middle"
    return "right" if off > 0 else "left"


def _strip_x(g: QRect, w: int) -> int:
    """Where a strip w wide starts inside the saved box g."""
    side = _side(g)
    if side == "right":
        return g.right() - w + 1
    if side == "middle":
        return g.left() + (g.width() - w) // 2
    return g.left()


STRIP_LEFT, STRIP_RIGHT = 17, 14  # text inset from the box's edges (the left has the bar)
STRIP_PAD = STRIP_LEFT + STRIP_RIGHT
STRIP_SPARE = 6  # px: a short strip's spare room
STRIP_TOP, STRIP_BOTTOM = 5, 6
SEP = "  ·  "


class _Strip:
    """Where everything in Mining Signatures goes, for one text size and widest width.
    Each thing the value could be is a piece (name, × count, rarity); they share a line
    with a dot between them and wrap whole when they don't fit. The signature goes on a
    small line underneath."""

    def __init__(
        self, scan, title_font: str, head: int, body: int, max_width: float, device=None
    ) -> None:
        """head: the ores' size in points; body: the signature line and rarity tags.
        device: the window it's drawn on, so it's measured at that screen's scale.
        Widths are in fractions of a pixel: on a scaled screen a name's true width is a
        hair over its rounded one, and a name given only the rounded room was cut to "I…"."""
        self.name = QFont(title_font, max(8, head))
        self.name.setWeight(QFont.Weight.DemiBold)
        self.small = QFont(title_font, max(7, body))
        self.small.setWeight(QFont.Weight.DemiBold)
        self.small.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 110)
        if device is not None:
            self.fm, self.fm_small = (
                QFontMetricsF(self.name, device),
                QFontMetricsF(self.small, device),
            )
        else:
            self.fm, self.fm_small = QFontMetricsF(self.name), QFontMetricsF(self.small)
        self.squeezed = False  # a piece didn't fit and its name is cut short
        self.value = scan.value_text if scan else ""
        self.label = "SIGNATURE  "
        matches = list(scan.matches) if scan else []
        self.edge = _edge_color(matches)
        self.pill_h = self.fm_small.height() + 4
        self.line_h = max(self.fm.height(), self.pill_h)
        self.sep_w = self.fm.horizontalAdvance(SEP)
        # Lay the pieces out in lines.
        self.lines: list[list[tuple[object, float]]] = [[]]
        used = 0.0
        for m in matches:
            full = self._piece_width(m)
            w = min(full, max_width)
            self.squeezed = self.squeezed or full > max_width
            line = self.lines[-1]
            if line and used + self.sep_w + w > max_width:
                self.lines.append([])
                line, used = self.lines[-1], 0.0
            used += (self.sep_w if line else 0) + w
            line.append((m, w))
        widths = [
            sum(w for _m, w in line) + self.sep_w * max(0, len(line) - 1) for line in self.lines
        ]
        sig_w = self.fm_small.horizontalAdvance(self.label + self.value)
        self.width = max([sig_w, *widths])
        self.sig_h = self.fm_small.height()
        self.height = STRIP_TOP + self.line_h * len(self.lines) + self.sig_h + STRIP_BOTTOM

    def _count(self, m) -> str:
        return f"  × {m.count}"

    def _pill_w(self, m) -> float:
        return self.fm_small.horizontalAdvance(m.rarity.upper()) + 14 if m.rarity else 0.0

    def _piece_width(self, m) -> float:
        # Name and count apart, as they're drawn.
        w = self.fm.horizontalAdvance(m.name) + self.fm.horizontalAdvance(self._count(m))
        pill = self._pill_w(m)
        return w + (10 + pill if pill else 0)

    def draw(self, p: QPainter, left: float, top: float, color: QColor) -> None:
        accent = QColor(PALETTE["accent_light"])
        muted = QColor(PALETTE["muted"])
        middle = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        y = top + STRIP_TOP
        for line in self.lines:
            x = left
            for i, (m, w) in enumerate(line):
                if i:
                    p.setFont(self.name)
                    p.setPen(muted)
                    p.drawText(QRectF(x, y, self.sep_w, self.line_h), middle, SEP)
                    x += self.sep_w
                count = self._count(m)
                pill = self._pill_w(m)
                name = m.name
                if w < self._piece_width(m):  # only a piece too wide for the box is cut
                    room = w - self.fm.horizontalAdvance(count) - (10 + pill if pill else 0)
                    name = self.fm.elidedText(m.name, Qt.TextElideMode.ElideRight, room)
                name_w = self.fm.horizontalAdvance(name)
                p.setFont(self.name)
                p.setPen(color)
                p.drawText(QRectF(x, y, name_w + 2, self.line_h), middle, name)
                count_w = self.fm.horizontalAdvance(count)
                p.setPen(accent)
                p.drawText(QRectF(x + name_w, y, count_w + 2, self.line_h), middle, count)
                if pill:
                    tint = QColor(_rarity_color(m.rarity))
                    box = QRectF(
                        x + name_w + count_w + 10,
                        y + (self.line_h - self.pill_h) / 2,
                        pill,
                        self.pill_h,
                    )
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.setPen(QPen(tint, 1))
                    p.drawRoundedRect(box, self.pill_h / 2, self.pill_h / 2)
                    p.setFont(self.small)
                    p.drawText(box, Qt.AlignmentFlag.AlignCenter, m.rarity.upper())
                x += w
            y += self.line_h
        # SIGNATURE 6,340, small and out of the way
        p.setFont(self.small)
        label_w = self.fm_small.horizontalAdvance(self.label)
        dim = QColor(muted)
        dim.setAlphaF(0.75)
        p.setPen(dim)
        p.drawText(QRectF(left, y, label_w + 2, self.sig_h), middle, self.label)
        p.setPen(muted)
        p.drawText(QRectF(left + label_w, y, self.width, self.sig_h), middle, self.value)


def _from_macro_pad(e) -> bool:
    from dudecmd.streamdeck.link import SOURCE

    return (getattr(e, "transcript", "") or "").strip() == SOURCE


def _rarity_color(rarity: str) -> str:
    key = RARITY_COLORS.get(rarity, "muted")
    return PALETTE.get(key, key)


def _edge_color(matches) -> QColor:
    """The rarity's color when every option shares one, gray otherwise (gems, salvage)."""
    rarities = {m.rarity for m in matches}
    if len(rarities) == 1 and "" not in rarities:
        return QColor(_rarity_color(rarities.pop()))
    return QColor(PALETTE["muted"])


def resize_rect(g: QRect, edge: str, dx: int, dy: int) -> QRect:
    """The box after dragging `edge` (inside = move) by (dx, dy), never below the minimum."""
    if not edge:
        return g.translated(dx, dy)
    left, top, right, bottom = g.left(), g.top(), g.right(), g.bottom()
    if "l" in edge:
        left = min(left + dx, right - MIN_W + 1)
    if "r" in edge:
        right = max(right + dx, left + MIN_W - 1)
    if "t" in edge:
        top = min(top + dy, bottom - MIN_H + 1)
    if "b" in edge:
        bottom = max(bottom + dy, top + MIN_H - 1)
    return QRect(QPoint(left, top), QPoint(right, bottom))
