"""Stick Setup Guide (spec B9): Joystick Gremlin, vJoy and HidHide, one step per page.

Each page says what to do, how to tell it worked, and the most common mistake there.
Where NOVA can see the result (vJoy devices and their axes, Gremlin running, a
press arriving through vJoy), the page checks it, and Next waits for that; Skip is there
for setups it can't see. Windows only: the three tools are Windows tools.

Only reads: nothing here installs, starts or changes anything.

The steps follow Subliminal's Subs Curated Bindings setup docs (subs-curated-bindings.github.io,
read 2026-12-11) and HidHide's own guide: vJoy configured first, then Gremlin, then HidHide
so that only Gremlin (and the stick maker's software) sees the real sticks.
Check a change against those docs, so no one gets bad suggestions.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from dudecmd.binds import stick_check as SC
from dudecmd.binds.devices import sdl_ids
from dudecmd.ui.widgets.builder import BuilderPage, BuilderShell
from dudecmd.ui.widgets.common import label

VJOY_URL = "https://github.com/BrunnerInnovation/vJoy/releases"
GREMLIN_URL = "https://whitemagic.github.io/JoystickGremlin/download"
HIDHIDE_URL = "https://github.com/nefarius/HidHide/releases"

DOUBLING = (
    "Star Citizen cannot use a stick button as a modifier, so each button does one thing. "
    "Three free Windows tools change that: hold one button, and every other button does "
    "something else while you hold it."
)

SECTION_GAP = 18  # between sections; a heading sits 4 px over its own text (DESIGN.md)


class Pic:
    """A picture of the real tool, marked up with numbers that match the lines around it
    (assets/stick_guide, made by tools/make_stick_guide_images.py)."""

    def __init__(self, name: str, alt: str) -> None:
        self.name = name
        self.alt = alt


def picture_path(name: str):
    from dudecmd.streamdeck.plugin import _base

    return _base() / "assets" / "stick_guide" / f"{name}.png"


class Picture(QLabel):
    """A screenshot at its own size, or narrower to fit: never stretched past it."""

    def __init__(self, pic: Pic) -> None:
        super().__init__()
        self.setObjectName("guidePicture")
        self._pix = QPixmap(str(picture_path(pic.name)))
        self.setAccessibleName(pic.alt)
        self.setToolTip(pic.alt)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setMinimumWidth(1)
        if self._pix.isNull():
            self.setText(pic.alt)
            self.setWordWrap(True)

    def narrow(self) -> bool:
        return not self._pix.isNull() and self._pix.width() < 450

    def _width(self, w: int) -> int:
        return max(1, min(w, self._pix.width()))

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt override
        return not self._pix.isNull()

    def heightForWidth(self, w: int) -> int:  # noqa: N802 - Qt override
        if self._pix.isNull():
            return super().heightForWidth(w)
        return round(self._pix.height() * self._width(w) / self._pix.width())

    def sizeHint(self):  # noqa: N802 - Qt override
        from PySide6.QtCore import QSize

        if self._pix.isNull():
            return super().sizeHint()
        return QSize(self._pix.width(), self._pix.height())

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        if not self._pix.isNull():
            w = self._width(self.width())
            self.setPixmap(self._pix.scaledToWidth(w, Qt.TransformationMode.SmoothTransformation))
        super().resizeEvent(event)


def text(t: str, name: str | None = None) -> QLabel:
    """A line of guide text. **Bold** marks a label on screen, as the tools show it."""
    import re

    w = label(re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t), name, wrap=True)
    w.setTextFormat(Qt.TextFormat.RichText)
    w.setAccessibleName(t.replace("**", ""))
    return w


def section(into: QVBoxLayout, title: str) -> QVBoxLayout:
    """A heading with its text close under it; sections sit SECTION_GAP apart."""
    box = QWidget()
    v = QVBoxLayout(box)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(4)
    v.addWidget(label(title, "cardSection"))
    into.addWidget(box)
    return v


def callout(lines: list[str]) -> QFrame:
    """What to know before you begin, in a soft box."""
    box = QFrame()
    box.setObjectName("tip")
    v = QVBoxLayout(box)
    v.setContentsMargins(14, 10, 14, 11)
    v.setSpacing(6)
    for t in lines:
        v.addWidget(text(t))
    return box


class _Step(BuilderPage):
    """One step: what you'll have, Steps, It Worked When, and If It Doesn't Work, in a
    column that scrolls. The check (or the step's own buttons) sits in a bar pinned at
    the bottom, so it never needs finding."""

    optional = True  # Skip, for setups NOVA can't see

    def __init__(self, guide: StickSetupGuide, title: str, subtitle: str, *,
                 do: tuple = (), worked: str = "", mistake: str = "",
                 link: tuple[str, str] | None = None, checks: bool = True,
                 before: tuple[str, ...] = (), pictures: tuple[Pic, ...] = ()) -> None:  # fmt: skip
        super().__init__(title, subtitle)
        from dudecmd.ui.widgets.builder import scroll_body

        outer = self.body
        self.body = scroll_body(self)  # large text: scrolls rather than squeezing
        self.body.setSpacing(SECTION_GAP)
        self.guide = guide
        self.checks = checks
        self._n = 0  # step numbers carry on past pictures
        if before:
            v = section(self.body, "Before You Begin")
            v.addWidget(callout(list(before)))
        self.do_box = section(self.body, "Steps")
        self.add(self.do_box, *do, *pictures)
        if link:
            row = QHBoxLayout()
            b = QPushButton(link[0])
            b.clicked.connect(lambda _=False, u=link[1]: QDesktopServices.openUrl(QUrl(u)))
            row.addWidget(b)
            row.addStretch(1)
            self.do_box.addLayout(row)
        if worked:
            section(self.body, "It Worked When").addWidget(text(worked))
        if mistake:
            section(self.body, "If It Doesn't Work").addWidget(text(mistake, "muted"))
        self.body.addStretch(1)
        # The bar: the check, and the buttons that act on it.
        self.bar = QFrame()
        self.bar.setObjectName("checkBar")
        bar = QHBoxLayout(self.bar)
        bar.setContentsMargins(12, 8, 8, 8)
        bar.setSpacing(10)
        self.status = label("", "muted", wrap=True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        bar.addWidget(self.status, 1)
        self.bar_buttons = QHBoxLayout()
        self.bar_buttons.setSpacing(8)
        bar.addLayout(self.bar_buttons)
        if checks:
            again = QPushButton("Check Again")
            again.clicked.connect(self.check)
            self.bar_buttons.addWidget(again)
        outer.addSpacing(8)
        outer.addWidget(self.bar)
        self.bar.setVisible(checks)
        self.ok = not checks

    def add(self, into: QVBoxLayout, *parts) -> None:
        """Paragraphs (str), numbered steps (a list of str), and pictures, in order. A
        narrow window's picture gets the steps after it beside it, not under it."""
        parts = list(parts)
        while parts:
            part = parts.pop(0)
            if isinstance(part, str):
                into.addWidget(text(part))
            elif isinstance(part, list):
                into.addLayout(self._numbered(part))
            elif isinstance(part, Pic):
                pic = Picture(part)
                if pic.narrow() and parts and isinstance(parts[0], list):
                    row = QHBoxLayout()
                    row.setSpacing(16)
                    row.addWidget(pic, 0, Qt.AlignmentFlag.AlignTop)
                    row.addLayout(self._numbered(parts.pop(0)), 1)
                    into.addLayout(row)
                else:
                    into.addWidget(pic)

    def _numbered(self, steps: list[str]) -> QVBoxLayout:
        col = QVBoxLayout()
        col.setSpacing(5)
        for t in steps:
            self._n += 1
            row = QHBoxLayout()
            row.setSpacing(8)
            n = label(f"{self._n}.", "muted")
            n.setMinimumWidth(n.fontMetrics().horizontalAdvance("00."))
            n.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            row.addWidget(n, 0, Qt.AlignmentFlag.AlignTop)
            row.addWidget(text(t), 1)
            col.addLayout(row)
        col.addStretch(0)
        return col

    def say(self, t: str, name: str = "muted") -> None:
        self.status.setText(t)
        self.status.setObjectName(name)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.bar.setVisible(bool(t) or self.checks or self.bar_buttons.count() > 0)

    def entering(self) -> None:
        if self.checks:
            self.check()

    def check(self) -> None:
        ok, t = self.test()
        self.ok = ok
        self.say(("✓ " if ok else "") + t, "okText" if ok else "warnText")
        self.changed.emit()

    def test(self) -> tuple[bool, str]:
        return True, ""

    def complete(self) -> bool:
        return self.ok


class IntroStep(BuilderPage):
    """Before the work: what you'll have, what to download first (one restart, not
    three), that your place is kept, and a macro pad as another way."""

    def __init__(self, guide: StickSetupGuide) -> None:
        super().__init__(
            "Before You Start",
            "This guide sets up your sticks so every button can do two jobs. It takes "
            "about 30 minutes, and you can stop at any step.",
        )
        from dudecmd.ui.widgets.builder import scroll_body

        self.body = scroll_body(self)
        self.body.setSpacing(SECTION_GAP)
        section(self.body, "What You Will Have").addWidget(
            text(
                "Hold one button on your stick, your Modifier, and every other button gets "
                "a second bind. Star Citizen has hundreds of binds, so this puts far more "
                "of the game under your hands."
            )
        )
        section(self.body, "Before You Begin").addWidget(
            callout(
                [
                    "Download and install the three tools below first. vJoy and HidHide "
                    "each ask for a restart, so install both, then restart your PC once.",
                    "New sticks? Calibrate them in your stick maker's app before you start, "
                    "such as **VKBDevCfg** for VKB sticks. Gremlin and Star Citizen read "
                    "what that calibration reports.",
                    "Your place is saved. If you close this guide or restart your PC, it "
                    "opens on the same step.",
                ]
            )
        )
        need = section(self.body, "What You Need")
        for name, what, button, url in (
            ("vJoy", "Makes the virtual sticks that Star Citizen binds to.",
             "Download vJoy", VJOY_URL),
            ("Joystick Gremlin", "Reads your real sticks and decides what each button "
             "sends. It has no installer: you unzip it.", "Download Gremlin", GREMLIN_URL),
            ("HidHide", "Hides your real sticks from the game, so a press never counts "
             "twice.", "Download HidHide", HIDHIDE_URL),
        ):  # fmt: skip
            box = QFrame()
            box.setObjectName("builderRow")
            h = QHBoxLayout(box)
            h.setContentsMargins(12, 8, 8, 8)
            h.setSpacing(10)
            names = QVBoxLayout()
            names.setSpacing(0)
            names.addWidget(label(name, "cardTitle"))
            names.addWidget(label(what, "muted", wrap=True))
            h.addLayout(names, 1)
            b = QPushButton(button)
            b.clicked.connect(lambda _=False, u=url: QDesktopServices.openUrl(QUrl(u)))
            h.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
            need.addWidget(box)
        section(self.body, "Another Way to Get More Binds").addWidget(
            text(
                "A macro pad, such as a Stream Deck. Each key runs a bind or a Sequence, "
                "with its name on the key, so there is nothing to remember. It works with or "
                "without this setup. Set it up in **Settings › Macro Pad**."
            )
        )
        row = QHBoxLayout()
        later = QPushButton("Not Now")
        later.clicked.connect(guide.reject)
        row.addWidget(later)
        row.addStretch(1)
        self.body.addLayout(row)
        self.body.addStretch(1)


class VJoyStep(_Step):
    def __init__(self, guide: StickSetupGuide) -> None:
        n = guide.sticks
        super().__init__(
            guide,
            "Set Up vJoy",
            "vJoy creates the virtual sticks that Gremlin sends your presses to. Star "
            "Citizen binds to these instead of your real sticks.",
            do=(
                f"Open **Configure vJoy** from the Start menu, and set up "
                f"{_many(n, 'device')} as shown.",
                Pic(
                    "vjoy_device_1",
                    "Configure vJoy on device 1: every axis ticked, 128 buttons, Continuous "
                    "POV with 4 POVs, then Apply.",
                ),
                [
                    "Click the device's tab" + (" (1 first, then 2)." if n > 1 else " (1)."),
                    "Tick every axis.",
                    "Set **Number of Buttons** to " + _button_counts(n),
                    "Select **Continuous**, then **4** in the **POVs** list.",
                    "Click **Apply**. Leave **Enable vJoy** ticked at the bottom.",
                ],
                *(
                    (
                        Pic(
                            "vjoy_device_2",
                            "Configure vJoy on device 2: the same, with 127 buttons.",
                        ),
                    )
                    if n > 1
                    else ()
                ),
                "Close Configure vJoy before you start Gremlin. If it asks you to restart, "
                "close this guide first. It opens on this step when you come back.",
            ),
            worked=(
                f"The check at the bottom shows {_many(n, 'vJoy device')}, each with axes. "
                "Windows' game controllers list (press Win+R, then type joy.cpl) shows them "
                "as vJoy Device."
            ),
            mistake="Leaving the axes unticked. The device appears, but nothing can steer.",
            link=("Download vJoy", VJOY_URL),
        )

    def test(self) -> tuple[bool, str]:
        vjoy = [s for s in self.guide.seen() if SC.is_vjoy(s.name, sdl_ids(s.guid))]
        if not vjoy:
            return False, "No vJoy device yet."
        if any(s.axes == 0 for s in vjoy):
            return False, "A vJoy device has no axes. Turn them on in Configure vJoy."
        if len(vjoy) < self.guide.sticks:
            return False, f"Only {_many(len(vjoy), 'vJoy device')} so far."
        return True, f"{_many(len(vjoy), 'vJoy device')}, with axes."


class GremlinStep(_Step):
    def __init__(self, guide: StickSetupGuide) -> None:
        super().__init__(
            guide,
            "Start Joystick Gremlin",
            "Gremlin reads your real sticks and decides what each button sends to vJoy.",
            do=(
                [
                    "Unzip Gremlin to a folder you will keep, such as Documents. Keep only "
                    "one copy of Gremlin on your PC.",
                    "Plug in your sticks, then open **joystick_gremlin.exe**.",
                    "Run Gremlin the same way you run Star Citizen. Most players run "
                    "neither as administrator. If you run the game or the RSI Launcher as "
                    "administrator, do the same for Gremlin and NOVA: right-click "
                    "**joystick_gremlin.exe**, select **Properties › Compatibility**, and "
                    "tick **Run this program as an administrator**.",
                    "Leave Gremlin open. The next step writes its profile for you.",
                ],
            ),
            worked="Gremlin is running, and the check at the bottom says so.",
            mistake=(
                "Running the game as administrator and Gremlin without it. Your stick "
                "buttons still work, but key presses from Gremlin never reach the game. Two "
                "copies of Gremlin cause trouble too: HidHide lets only one of them see "
                "your sticks, and it is easy to pick the wrong one."
            ),
            link=("Download Gremlin", GREMLIN_URL),
        )

    def test(self) -> tuple[bool, str]:
        from dudecmd import system

        if system.gremlin_running():
            return True, "Gremlin is running."
        return False, "Gremlin isn't running yet."


class StarterStep(_Step):
    """B10: a Gremlin profile for the player's own sticks, made by pressing (confirm by
    input): a button on each stick, then the one they want as Modifier. Comes before
    HidHide, while NOVA can still see the real sticks."""

    def __init__(self, guide: StickSetupGuide) -> None:
        super().__init__(
            guide,
            "Make a Starter Profile",
            "NOVA writes a Gremlin profile for your sticks. Every button and axis "
            "goes to vJoy, and one button becomes your Modifier: hold it, and button 11 "
            "sends 41 instead.",
            do=(
                [
                    "Click **Save Profile** at the bottom once every line above is green.",
                    "In Gremlin, select **File › Load Profile** and pick the file.",
                    "Click the joystick icon in Gremlin's toolbar to turn the profile on.",
                ],
                Pic(
                    "gremlin_toolbar",
                    "Gremlin's toolbar: Save, the Input Viewer, and the joystick icon that "
                    "turns the profile on.",
                ),
            ),
            worked=(
                "Gremlin shows your buttons in two modes, Base and Modifier, and the status "
                "at its bottom left no longer reads Not Running."
            ),
            mistake="Picking a Modifier you also need for something else. The Modifier "
            "only switches modes and never reaches the game. Gremlin also does not save "
            "with Ctrl+S: click its Save icon after any change.",
            checks=False,
        )
        from dudecmd.ui.widgets.stick_listen import StickListener

        roles = (
            (("left", "Press any button on your left stick."),
             ("right", "Press any button on your right stick."))
            if guide.sticks > 1 else (("stick", "Press any button on your stick."),)
        )  # fmt: skip
        self.roles = (
            *roles,
            (
                "modifier",
                "Press the button you want as your Modifier. You'll hold it to give your "
                "other buttons a second job.",
            ),
            ("confirm", "Press the same button again to confirm it."),
        )
        self.picks: dict[str, tuple] = {}  # role -> (GremlinDevice, SdlStick, token)
        self.lines: dict[str, object] = {}
        asks = QFrame()  # the presses come first: they're the step
        asks.setObjectName("tip")
        v = QVBoxLayout(asks)
        v.setContentsMargins(14, 10, 14, 11)
        v.setSpacing(6)
        for role, ask in self.roles:
            line = label(ask, "muted", wrap=True)
            v.addWidget(line)
            self.lines[role] = line
        self.do_box.insertWidget(1, asks)
        self.note = label(
            "Buttons past 30 are left out, because some sticks report far more than they "
            "have. Add any you need in Gremlin.",
            "muted",
            wrap=True,
        )
        self.do_box.insertWidget(2, self.note)
        self.again = QPushButton("Start Over")
        self.again.clicked.connect(self._again)
        self.save = QPushButton("Save Profile")
        self.save.setObjectName("primary")
        self.save.clicked.connect(self._save)
        self.bar_buttons.addWidget(self.again)
        self.bar_buttons.addWidget(self.save)
        self.bar.show()
        self.say("Press each button the lines above ask for, then save.")
        self.listener = StickListener(self, hub=guide.hub)
        self.listener.pressed.connect(self._heard)
        self.devices: list = []

    def entering(self) -> None:
        from dudecmd.binds import gremlin as GR

        self.devices = GR.devices_from_log(self.guide.gremlin_log())
        if not self.devices:
            self.say(
                "Gremlin hasn't seen your sticks yet. Start it once with them plugged in, "
                "then come back to this step.",
                "warnText",
            )
            self.status.show()
        if not self.listener.error() and self.devices:
            self.listener.start()
        self._show()

    def left(self) -> None:
        self.listener.stop()

    def _next(self) -> str | None:
        return next((r for r, _a in self.roles if r not in self.picks), None)

    def _show(self, role: str | None = None, warn: str = "") -> None:
        now = self._next()
        for r, ask in self.roles:
            line = self.lines[r]
            if r == role and warn:
                text, name = warn, "warnText"
            elif r in self.picks:
                dev, _s, token = self.picks[r]
                dev_name = " ".join(dev.name.split())  # Gremlin pads names with spaces
                if r == "modifier":
                    text = f"✓ Heard: {dev_name}, {_input_name(token)}"
                elif r == "confirm":
                    text = f"✓ Confirmed: {_input_name(token)} is your Modifier."
                else:
                    text = f"✓ Heard: {dev_name}"
                name = "okText"
            elif r == now and self.devices:
                text, name = ask, "accentText"
            else:
                text, name = ask, "muted"
            line.setText(text)
            line.setObjectName(name)
            line.style().unpolish(line)
            line.style().polish(line)
        self.save.setEnabled(now is None)

    def _heard(self, stick, token: str) -> None:
        from dudecmd.binds import gremlin as GR

        role = self._next()
        if role is None:
            return
        if SC.is_vjoy(stick.name, sdl_ids(stick.guid)):
            self._show(role, "That's a vJoy device. Press a button on the real stick.")
            return
        same = [d for d in self.devices if GR.same_name(d.name, stick.name)]
        if not same:
            self._show(role, f"Gremlin hasn't seen {stick.name}. Start it with the stick "
                             "plugged in, then Start Over.")  # fmt: skip
            return
        dev = same[min(stick.occurrence, len(same)) - 1]
        if role == "confirm":
            want_dev, _s, want = self.picks["modifier"]
            if dev != want_dev or token != want:
                self._show(
                    role,
                    f"That was a different button. Press {_input_name(want)} again to "
                    "confirm it, or Start Over to pick another.",
                )
                return
        elif role == "modifier":
            n = token[6:] if token.startswith("button") else ""
            sticks = [p[0] for r, p in self.picks.items() if r not in ("modifier", "confirm")]
            if not n.isdigit() or dev not in sticks:
                self._show(role, "Press a button (not a hat) on one of your sticks.")
                return
            if int(n) > 30:
                self._show(role, "Pick a button numbered 30 or lower.")
                return
        elif any(p[0] == dev for p in self.picks.values()):
            self._show(role, "That's the same stick. Use the other one.")
            return
        self.picks[role] = (dev, stick, token)
        if self._next() is None:
            self.listener.stop()
        self._show()

    def _again(self) -> None:
        self.picks.clear()
        if not self.listener.error() and self.devices:
            self.listener.start()
        self._show()

    def plans(self) -> tuple[list, tuple[str, int]]:
        from dudecmd.binds import gremlin as GR

        hub = self.guide.table()
        plans, axes_used = [], {}
        for vjoy, (role, _ask) in enumerate(
            r for r in self.roles if r[0] not in ("modifier", "confirm")
        ):
            dev, stick, _t = self.picks[role]
            axes, buttons, hats = hub.size(stick.guid, stick.occurrence)
            plans.append(GR.Plan(dev, vjoy + 1, max(buttons, 0), max(axes, 0), max(hats, 0)))
            axes_used[vjoy + 1] = max(axes, 0)
        # Pedals and other axis-only devices: their axes go on the vJoy devices' free ones.
        picked = {p.device.guid for p in plans}
        for g, occ, name, axes in hub.with_axes(pads=False):
            _a, buttons, _h = hub.size(g, occ)
            same = [d for d in self.devices if GR.same_name(d.name, name)]
            if buttons == 0 and axes > 0 and same and same[0].guid not in picked:
                plans += GR.place_axes(same[0], axes, axes_used)
        dev, _s, token = self.picks["modifier"]  # confirmed by a second press
        return plans, (dev.guid, int(token[6:]))

    def _save(self) -> None:
        from pathlib import Path

        from PySide6.QtWidgets import QFileDialog

        from dudecmd import system
        from dudecmd.binds import gremlin as GR

        plans, modifier = self.plans()
        folder = system.documents_dir() or Path.home()
        path, _f = QFileDialog.getSaveFileName(
            self, "Save the Gremlin Profile", str(Path(folder) / "NOVA starter.xml"),
            "Gremlin profile (*.xml)",
        )  # fmt: skip
        if not path:
            return
        self.write(path, GR.starter_profile(plans, modifier))

    def write(self, path: str, text: str) -> None:
        from pathlib import Path

        try:
            Path(path).write_text(text, encoding="utf-8")
        except OSError as exc:
            self.say(f"Couldn't save it: {exc}", "warnText")
        else:
            self.say(
                f"✓ Saved {Path(path).name} in {Path(path).parent}. Load it in Gremlin, "
                "then turn it on with the joystick icon.",
                "okText",
            )
        self.status.show()


class MatchStep(_Step):
    """Gremlin's Tools › Swap Devices, made plain. A profile names each device by the id
    Windows gave it; one made elsewhere (downloaded, another PC, or before Windows gave a
    stick a new id) has binds for devices Gremlin can't find. NOVA reads the
    profile Gremlin opened last and its log (read only) and names each From and To."""

    def __init__(self, guide: StickSetupGuide) -> None:
        super().__init__(
            guide,
            "Match the Profile to Your Sticks",
            "A Gremlin profile remembers each stick by an ID that Windows assigns. A profile "
            "from somewhere else (a download, a friend, or your old PC) points at other IDs, "
            "so your presses do nothing. Swap Devices moves those binds onto your sticks.",
            do=(
                "The starter profile from the last step already matches, so most players "
                "skip this. Load your profile in Gremlin, then read the check at the bottom. "
                "Only if it names a device:",
                Pic("gremlin_tools_menu", "Gremlin's Tools menu, with Swap Devices marked."),
                ["In Gremlin, select **Tools › Swap Devices**."],
                Pic(
                    "gremlin_swap",
                    "Gremlin's Swap Devices window: From profile device is the left stick "
                    "with 66 actions, To connected device is the same left stick, then Swap "
                    "Bindings.",
                ),
                [
                    "Under **From profile device**, pick a stick the check names. The number "
                    "beside it is how many binds it has.",
                    "Under **To connected device**, pick the same stick, the one you have "
                    "plugged in. Left goes to left, and right goes to right.",
                    "Click **Swap Bindings**. Gremlin says how many inputs it moved.",
                    "Repeat for each device the check names, one at a time.",
                    "Click **Save** in Gremlin's toolbar. Without saving, you redo this every "
                    "time Gremlin starts.",
                ],
            ),
            worked=(
                "Gremlin says Swapped with a number, and the check at the bottom says the "
                "profile matches your sticks."
            ),
            mistake=(
                "Swapping the left stick onto the right stick. From and To should be the "
                "same stick. If you mix them up, swap them back the same way."
            ),
        )

    def test(self) -> tuple[bool, str]:
        from pathlib import Path

        from dudecmd.binds import gremlin as GR

        path = GR.last_profile(self.guide.gremlin_file("configuration.json"))
        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace") if path else ""
        except OSError:
            text = ""
        devices = GR.profile_devices(text)
        if not devices:
            return False, "Gremlin hasn't opened a profile yet. Load one, then Check Again."
        missing = GR.unmatched(devices, GR.devices_from_log(self.guide.gremlin_log()))
        name = Path(path).name
        if not missing:
            return True, f"{name} matches your sticks. Nothing to swap: go to the next step."
        lines = [f"{name} needs Swap Devices:"]
        for d, to in missing:
            if to is None:
                lines.append(
                    f"{d.name} isn't plugged in. Plug it in and Check Again, or swap it to "
                    "the device you use instead."
                )
            else:
                lines.append(f"From {d.name}, To {' '.join(to.name.split())}")
        return False, "\n".join(lines)


class WhichButtonStep(_Step):
    """Explain Gremlin's Input Viewer, and show presses live here: the real stick's
    button, and what came out of vJoy (confirm by input)."""

    def __init__(self, guide: StickSetupGuide) -> None:
        super().__init__(
            guide,
            "Which Button Is Which",
            "Before you hide your real sticks, check what each press turns into. Come back "
            "to this any time a bind does something you did not expect.",
            do=(
                [
                    "With the profile on, press a few buttons.",
                    "Hold your Modifier and press them again.",
                    "Read the check at the bottom. It shows the button on your stick and the "
                    "vJoy button it sent.",
                ],
                "Gremlin's **Input Viewer** shows the same for every device. Open it with "
                "the Viewer icon or **Tools › Input Viewer**. It only updates while its "
                "window is in front.",
                Pic(
                    "gremlin_toolbar",
                    "Gremlin's toolbar: Save, the Input Viewer, and the joystick icon that "
                    "turns the profile on.",
                ),
            ),
            worked="Each press shows on your stick and on vJoy, 30 higher with your Modifier held.",
            mistake=(
                "Nothing arrives from vJoy because the profile is off. Click the joystick "
                "icon in Gremlin's toolbar."
            ),
        )
        from dudecmd.ui.widgets.stick_listen import StickListener

        self.listener = StickListener(self, hub=guide.hub)
        self.listener.pressed.connect(self._heard)
        self.real: list[str] = []
        self.virtual: list[str] = []

    def entering(self) -> None:
        if self.listener.error():
            self.ok = True  # nothing to show here: Gremlin's Input Viewer still works
            self.say("NOVA can't read sticks here. Use Gremlin's Input Viewer.")
            return
        self.listener.start()
        self.check()

    def left(self) -> None:
        self.listener.stop()

    def _heard(self, stick, token: str) -> None:
        what = f"{' '.join(stick.name.split())}: {_input_name(token)}"
        if SC.is_vjoy(stick.name, sdl_ids(stick.guid)):
            self.virtual = [what, *self.virtual][:3]
        else:
            self.real = [what, *self.real][:3]
        self.check()

    def test(self) -> tuple[bool, str]:
        if not self.real and not self.virtual:
            return False, "Waiting for a press."
        lines = [f"Your stick: {self.real[0] if self.real else 'nothing yet'}"]
        lines.append(f"vJoy: {self.virtual[0] if self.virtual else 'nothing yet'}")
        if self.real and not self.virtual:
            lines.append("Nothing from vJoy yet: is the profile on?")
        return bool(self.virtual), "\n".join(lines)


def _input_name(token: str) -> str:
    """A press as words: button41 is Button 41, hat1_up is Hat 1 up."""
    if token.startswith("button") and token[6:].isdigit():
        return f"Button {token[6:]}"
    if token.startswith("hat"):
        return token.replace("hat", "Hat ").replace("_", " ")
    return token


class HidHideStep(_Step):
    def __init__(self, guide: StickSetupGuide) -> None:
        super().__init__(
            guide,
            "Set Up HidHide",
            "HidHide hides your real sticks from every app except the ones you list. Star "
            "Citizen then sees only the vJoy sticks, so a press never counts twice.",
            before=(
                "Using a VKB stick? Add **VKBDevCfg.exe** in step 2 below. Without it, the "
                "VKB Configuration App cannot see your stick once it is hidden.",
            ),
            do=(
                "Open **HidHide Configuration Client** from the Start menu. It opens on "
                "**Applications**.",
                Pic(
                    "hidhide_applications",
                    "HidHide's Applications tab: the plus button, and joystick_gremlin.exe "
                    "in the list. Inverse application cloak stays off.",
                ),
                [
                    "Click **+** and pick **joystick_gremlin.exe**.",
                    "Add your stick maker's app the same way, such as **VKBDevCfg.exe** "
                    "for VKB sticks, or the Virpil or Thrustmaster app if you use one.",
                    "Leave **Inverse application cloak** off, and never add Star Citizen.",
                ],
                Pic(
                    "hidhide_devices",
                    "HidHide's Devices tab: the real sticks ticked with a red lock, the vJoy "
                    "devices left unticked, and Enable device hiding ticked.",
                ),
                [
                    "Click the **Devices** tab.",
                    "Tick your real sticks, throttle, and pedals. A red lock appears on each.",
                    "Tick **Enable device hiding**.",
                    "Leave the vJoy devices unticked. They are listed as Shaul Eizikovich "
                    "vJoy - Virtual Joystick.",
                    "Unplug your sticks and plug them back in, or restart your PC.",
                ],
            ),
            worked=(
                "The check at the bottom shows only vJoy devices. Windows' game controllers "
                "list (press Win+R, then type joy.cpl) shows only vJoy devices too."
            ),
            mistake=(
                "Adding Star Citizen to the Applications list. The game sees the real sticks "
                "again, and every press counts twice. Ticking Enable device hiding before "
                "adding Gremlin hides the sticks from Gremlin too."
            ),
            link=("Download HidHide", HIDHIDE_URL),
        )
        self.vkb = self.findChild(QFrame, "tip").findChild(QLabel)  # the VKB line

    def entering(self) -> None:
        names = " ".join(s.name for s in self.guide.seen()) + " " + self.guide.first_seen
        if "VKB" in names.upper():  # said plainly when the stick is right there
            self.vkb.setText(
                "NOVA sees a VKB stick. Add <b>VKBDevCfg.exe</b> in step 2 below. "
                "Without it, the VKB Configuration App cannot see your stick once it is hidden."
            )
            self.vkb.setObjectName("accentText")
            self.vkb.style().unpolish(self.vkb)
            self.vkb.style().polish(self.vkb)
        super().entering()

    def test(self) -> tuple[bool, str]:
        real = [s for s in self.guide.seen() if not SC.is_vjoy(s.name, sdl_ids(s.guid))]
        if real:
            names = " and ".join(sorted({s.name for s in real}))
            return False, f"Still visible: {names}. Hide it, then unplug and replug it."
        return True, "Only the vJoy devices are visible."


class PressStep(_Step):
    """Confirm by input (DESIGN.md §11): press a real button, and it should come
    through vJoy."""

    def __init__(self, guide: StickSetupGuide) -> None:
        super().__init__(
            guide,
            "Try It",
            "Turn Gremlin's profile on before you start Star Citizen. The game only looks "
            "for sticks as it starts, so restart it if it was running while you hid them.",
            do=(
                [
                    "Make sure Gremlin is running with its profile on.",
                    "Press any button on your stick.",
                ],
            ),
            worked="The check at the bottom says the press came through vJoy, and only "
            "through vJoy.",
            mistake="Star Citizen still running from before HidHide. Close it and start it again.",
        )
        from dudecmd.ui.widgets.stick_listen import StickListener

        self.listener = StickListener(self, hub=guide.hub)
        self.listener.pressed.connect(self._heard)
        self.heard = ""

    def entering(self) -> None:
        if self.listener.error():
            self.ok = False
            self.say("NOVA can't read sticks here. Skip this step.")
            return
        self.listener.start()
        self.check()

    def left(self) -> None:
        self.listener.stop()

    def _heard(self, stick, token: str) -> None:
        vjoy = SC.is_vjoy(stick.name, sdl_ids(stick.guid))
        self.heard = stick.name if vjoy else "!" + stick.name
        self.check()

    def test(self) -> tuple[bool, str]:
        if not self.heard:
            return False, "Waiting for a press."
        if self.heard.startswith("!"):
            return False, (
                f"That came from {self.heard[1:]} itself, not vJoy. Hide it with HidHide."
            )
        return True, "It came through vJoy."


class SwapStep(_Step):
    def __init__(self, guide: StickSetupGuide) -> None:
        super().__init__(
            guide,
            "If the Sticks Come Up Swapped",
            "Windows decides the order of your sticks, so your left stick can land on the "
            "game's second stick.",
            do=(
                [
                    "In Star Citizen, open **Options › Keybindings** and bind something to a "
                    "button on your left stick.",
                    "If it shows as Joystick 2, open the console with the **`** key, left of 1.",
                    "Type **pp_resortdevices joystick 1 2** and press Enter. The game keeps "
                    "this order from then on.",
                ],
            ),
            worked="Your left stick shows as Joystick 1.",
            mistake=(
                "Swapping js1 and js2 inside a layout file instead. It works until the "
                "next game update, then the binds land on the wrong stick."
            ),
            checks=False,
        )


class DoneStep(_Step):
    """The end: what comes next is binding, and the Keybind Builder does it."""

    def __init__(self, guide: StickSetupGuide) -> None:
        super().__init__(
            guide,
            "Ready to Bind",
            "Your sticks are set up. Next, bind them: the Keybind Builder does it for you.",
            checks=False,
        )
        self.apply_text = (
            "Back to the Keybind Builder" if guide.from_builder else "Open the Keybind Builder"
        )
        self.do_box.parentWidget().hide()  # no steps here: what's next instead
        at = self.body.count() - 1  # before the stretch
        for title, words in (
            ("What Comes Next",
             "The Keybind Builder hears each press through vJoy, the same way the game "
             "does. Pick your setup and press a button for each action, and it writes the "
             "binds. It goes through every keybind the game has by default, with a "
             "toggle, separate buttons, or both wherever the game offers them. Start "
             "from the game's defaults, a blank slate, or your own keybinds."),
            ("Using Your Modifier",
             "Hold your Modifier while you press, to give a button its second job. In Star "
             "Citizen it shows as the higher number, such as button 41. Never bind the "
             "Modifier button itself."),
            ("Come Back Any Time",
             "This guide is under **Tools › Stick Setup Guide (Beta)**. Run the Keybind Builder "
             "again later for a deeper pass, such as keys for voice commands."),
        ):  # fmt: skip
            box = QWidget()
            v = QVBoxLayout(box)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(4)
            v.addWidget(label(title, "cardSection"))
            v.addWidget(text(words))
            self.body.insertWidget(at, box)
            at += 1


class BlankSlateStep(_Step):
    """The blank-slate layout file: every stick bind cleared, the game's and the
    player's own, so binds start clean on the vJoy sticks. Like the Clear Bindings layout
    Subliminal's docs load first."""

    NAME = "NOVA_Blank_Sticks"

    def __init__(self, guide: StickSetupGuide) -> None:
        super().__init__(
            guide,
            "Start From a Blank Slate",
            "Star Citizen ships with its own stick binds, and your old ones may still be "
            "there. They would fight your new setup, so start with every stick bind "
            "cleared. Your keyboard and mouse binds stay as they are.",
            do=(
                [
                    "Click **Make the Blank Slate** at the bottom. It saves a layout file in "
                    "your game's **Controls › Mappings** folder.",
                    "In Star Citizen, open **Options › Keybindings › Control Profiles** and "
                    f"select **{self.NAME}**.",
                    "When it asks which devices, tick **Joystick 1** and **Joystick 2**, "
                    "then confirm.",
                ],
            ),
            worked=(
                "**Options › Keybindings › Advanced Controls Customization** shows no stick "
                "binds, and your keyboard and mouse work as before."
            ),
            mistake=(
                "Loading it after binding your sticks, which clears those binds too. Load it "
                "first, then bind. Your current keybinds are kept as a layout called "
                "Before_NOVA if you want them back."
            ),
            checks=False,
        )
        self.make = QPushButton("Make the Blank Slate")
        self.make.setObjectName("primary")
        self.make.clicked.connect(self._make)
        self.folder = QPushButton("Open Folder")
        self.folder.hide()
        self.bar_buttons.addWidget(self.folder)
        self.bar_buttons.addWidget(self.make)
        self.bar.show()
        self.saved = self.status  # what was made, and where
        self.path = None
        if guide.service is None and guide.session is None:
            self.make.setEnabled(False)
            self.say("Pick your game folder in Settings first.")

    def _say(self, t: str, ok: bool) -> None:
        self.say(t, "okText" if ok else "warnText")

    def _make(self) -> None:
        from dudecmd.binds import builder as B
        from dudecmd.binds.session import LAYOUT
        from dudecmd.ui.suggest_dialog import open_folder_of, session_for

        session = self.guide.session
        try:
            if session is None:
                session = session_for(self.guide.service)
        except Exception as exc:  # the game folder can't be read
            self._say(f"Couldn't read your keybinds: {exc}", False)
            return
        if session is None:
            self._say("Pick your game folder in Settings first.", False)
            return
        if session.keep_before() is not None and self.guide.service is not None:
            from dudecmd.store.config import save_config  # the keybinds as they are, once

            save_config(self.guide.service.config)
        changes = B.clear_stick_defaults(session)
        try:
            out = session.apply(changes, LAYOUT, "Clear every stick bind", layout_name=self.NAME)
        except Exception as exc:  # never a silent failure: say what happened
            self._say(f"Couldn't save the layout file: {exc}", False)
            return
        self.path = out.layout
        self._say(
            f"✓ Saved {out.layout.name} ({_many(len(changes), 'stick bind')} cleared) in "
            f"{out.layout.parent}. Load it in the game as above.",
            True,
        )
        try:
            self.folder.clicked.disconnect()
        except (RuntimeError, TypeError):
            pass
        self.folder.clicked.connect(open_folder_of(out.layout))
        self.folder.show()


def _button_counts(n: int) -> str:
    """vJoy devices can't share a button count, so each gets one fewer."""
    if n == 1:
        return "128."
    counts = ", ".join(f"{128 - i} on device {i + 1}" for i in range(n))
    return f"{counts}. Two devices can't have the same number."


def _many(n: int, word: str) -> str:
    return f"{n} {word}{'s' if n != 1 else ''}"


class StickSetupGuide(BuilderShell):
    def __init__(self, sticks: int = 2, parent=None, hub=None, service=None, *,
                 config: dict | None = None, session=None,
                 from_builder: bool = False) -> None:  # fmt: skip
        super().__init__("Stick Setup Guide (Beta)", parent)
        self.sticks = max(1, sticks)
        self.hub = hub
        self.service = service  # with it, the blank slate step can save a layout file
        self.session = session  # or the Keybind Builder's own, when it opened this
        self.config = config if config is not None else (service.config if service else None)
        self.from_builder = from_builder
        self.handoff = False  # finished: open the Keybind Builder next
        self.first_seen = ""  # stick names at the start, before HidHide hides them
        self._resume_row()
        self.set_pages(
            [
                IntroStep(self),
                VJoyStep(self),
                GremlinStep(self),
                StarterStep(self),
                MatchStep(self),
                WhichButtonStep(self),
                HidHideStep(self),
                PressStep(self),
                SwapStep(self),
                BlankSlateStep(self),
                DoneStep(self),
            ]
        )
        saved = self.saved_place()
        self.go(saved)
        self.resume.setVisible(saved > 0)

    # -- your place, kept across closing and restarting --
    def _resume_row(self) -> None:
        self.resume = QWidget()
        h = QHBoxLayout(self.resume)
        h.setContentsMargins(0, 2, 0, 0)
        h.setSpacing(8)
        h.addWidget(label("Picked up where you left off.", "accentText"))
        over = QPushButton("Start from the Beginning")
        over.setObjectName("rowLink")
        over.setCursor(Qt.CursorShape.PointingHandCursor)
        over.clicked.connect(self._start_over)
        h.addWidget(over)
        h.addStretch(1)
        self.resume.hide()
        self.layout().insertWidget(3, self.resume)  # under the subtitle

    def saved_place(self) -> int:
        if self.config is None:
            return 0
        n = int((self.config.get("stick_guide") or {}).get("page", 0) or 0)
        return n if 0 < n < len(self.pages) else 0

    def _keep_place(self, n: int) -> None:
        if self.config is None:
            return
        if n > 0:
            self.config["stick_guide"] = {"page": n}
        else:
            self.config.pop("stick_guide", None)
        if self.service is not None:
            from dudecmd.store.config import save_config

            save_config(self.service.config)

    def _start_over(self) -> None:
        self.resume.hide()
        self.go(0)

    def went(self, page) -> None:
        if not self.first_seen:
            try:
                self.first_seen = " ".join(s.name for s in self.seen())
            except Exception:  # no sticks to read here: the VKB note just stays off
                self.first_seen = " "
        if self.index != self.saved_place() and self.index > 0:
            self.resume.hide()
        self._keep_place(self.index)

    def finish(self) -> None:
        self._keep_place(0)  # done: next time starts at the beginning
        self.handoff = True
        self.accept()

    def has_answers(self) -> bool:
        return False  # nothing to lose: closing never asks

    def table(self):
        hub = self.hub
        if hub is None:
            from dudecmd.triggers.joystick import JoystickHub

            hub = JoystickHub.shared()
            hub.ensure_started()
        return hub.table

    def seen(self) -> list[SC.SeenStick]:
        return [SC.SeenStick(g, n, a) for g, _o, n, a in self.table().with_axes(pads=False)]

    def gremlin_log(self) -> str:
        """Gremlin's system.log, read only, for the devices it has seen."""
        return self.gremlin_file("system.log")

    def gremlin_file(self, name: str) -> str:
        """A file in Gremlin's own folder, read only, or "" without one."""
        from dudecmd import system

        folder = system.gremlin_folder()
        try:
            return (folder / name).read_text(encoding="utf-8", errors="replace")
        except (OSError, TypeError):
            return ""


def show_stick_guide(parent, sticks: int = 2, service=None, *, config=None, session=None,
                     from_builder: bool = False) -> bool:  # fmt: skip
    """Open the guide. True when the player finished it and wants the Keybind Builder."""
    from dudecmd import system

    if not system.IS_WINDOWS:
        from PySide6.QtWidgets import QMessageBox

        QMessageBox.information(
            parent,
            "Windows Only",
            "Joystick Gremlin, vJoy, and HidHide are Windows tools, so the Stick Setup "
            "Guide is only on Windows.",
        )
        return False
    g = StickSetupGuide(sticks, parent, service=service, config=config, session=session,
                        from_builder=from_builder)  # fmt: skip
    g.exec()
    return g.handoff
