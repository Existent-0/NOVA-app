"""First-run wizard: game folder (keybinds read as soon as it's picked), how you talk,
microphone, recognition, voice, and how to set up the first command set. Runs with the
service already started, so the mic test and speed test use the real pipeline. Built on
the Builder shell (DESIGN.md §11), like the Keybind Builder: settings apply as you go, so
closing it early loses nothing."""

from __future__ import annotations

import copy
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QLineEdit,
    QProgressBar,
    QPushButton,
)

from dudecmd import system
from dudecmd.importer.channel import LIVE_HINT, validate_channel
from dudecmd.service import VoiceService
from dudecmd.ui.sets import ModePicker
from dudecmd.ui.settings import DEFAULT, TIER_TEXT
from dudecmd.ui.widgets.builder import BuilderPage, BuilderShell
from dudecmd.ui.widgets.common import PALETTE, LevelMeter, QtCall, label, row, run_in_thread
from dudecmd.ui.widgets.triggers import TriggerList


def find_game_folders() -> list[str]:
    """Common install locations that hold a Data.p4k."""
    found = []
    for p in system.game_folder_candidates():
        try:
            if (p / "Data.p4k").is_file():
                found.append(str(p))
        except OSError:
            continue
    return found


class _Page(BuilderPage):
    def __init__(self, wiz: SetupWizard, title: str, subtitle: str) -> None:
        super().__init__(title, subtitle)
        self.wiz = wiz
        self.service = wiz.service
        self.lay = self.body


class GamePage(_Page):
    def __init__(self, wiz) -> None:
        super().__init__(
            wiz,
            "Game Folder",
            "Pick the LIVE folder of your Star Citizen install, the one with Data.p4k in it. "
            "Your keybinds are read from there as soon as it's picked.",
        )
        self.path = QLineEdit(wiz.cfg.get("active_channel") or "")
        self.path.setPlaceholderText(f"Like {system.EXAMPLE_GAME_FOLDER}")
        browse = QPushButton("Browse")
        browse.clicked.connect(self._browse)
        self.lay.addLayout(row(self.path, browse, stretch_end=False))
        found = find_game_folders()
        if found and not self.path.text():
            self.path.setText(found[0])
        if found:
            self.lay.addWidget(label("Found: " + ", ".join(found), "muted", wrap=True))
        # Reading the keybinds is automatic: when the page opens with a folder, and whenever
        # you pick one. The button is only there to try again after a problem.
        self.import_btn = QPushButton("Try Again")
        self.import_btn.clicked.connect(self._import)
        self.import_btn.hide()
        self.path.editingFinished.connect(self._path_edited)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        self.status = label("", wrap=True)
        self.lay.addLayout(row(self.import_btn))
        self.lay.addWidget(self.progress)
        self.lay.addWidget(self.status)
        self.lay.addStretch(1)
        self.done = bool(self.service.index.actions)
        self._read = ""  # the folder last read, so the same one isn't read twice
        if self.done:
            self.status.setText(f"{len(self.service.index.actions)} actions already loaded.")
            self._read = self.path.text().strip()

    def entering(self) -> None:
        if self.path.text().strip() and not self.done:
            self._import()

    def _path_edited(self) -> None:
        if self.path.text().strip() and self.path.text().strip() != self._read:
            self._import()

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Pick the LIVE folder (…\\StarCitizen\\LIVE)"
        )
        if folder:
            from dudecmd.importer.channel import resolve_channel

            self.path.setText(str(resolve_channel(Path(folder))))
            self._import()

    def _import(self) -> None:
        folder = self.path.text().strip()
        if folder:
            from dudecmd.importer.channel import resolve_channel

            folder = str(resolve_channel(Path(folder)))
            self.path.setText(folder)
        v = validate_channel(Path(folder)) if folder else None
        if v is None or not v.ok:
            self.status.setStyleSheet(f"color: {PALETTE['error']};")
            self.status.setText((v.errors[0] if v else "Pick a folder first.") + " " + LIVE_HINT)
            self.done = False
            self.changed.emit()
            return
        self._read = folder
        self.import_btn.hide()
        self.import_btn.setEnabled(False)
        self.progress.show()
        self.status.setStyleSheet("")
        self.status.setText("Reading the game files. The first time can take a minute\u2026")

        def done(index, err):
            self.progress.hide()
            self.import_btn.setEnabled(True)
            if err:
                self.status.setStyleSheet(f"color: {PALETTE['error']};")
                self.status.setText(f"Couldn't read your keybinds: {err}")
                self.import_btn.show()
                return
            folder_s = str(Path(folder))
            if folder_s not in self.wiz.cfg["channels"]:
                self.wiz.cfg["channels"].append(folder_s)
            self.wiz.cfg["active_channel"] = folder_s
            self.wiz.apply()
            ready = sum(1 for a in index.actions if a.status == "ready")
            self.status.setStyleSheet(f"color: {PALETTE['success']};")
            text = (
                f"Found {len(index.actions)} actions, and {ready} of them have a keyboard or "
                "mouse bind. You're all set."
            )
            for w in index.warnings:
                text += f"\n\u26a0 {w}"
            self.status.setText(text)
            self.done = True
            self.changed.emit()

        run_in_thread(lambda: self.service.import_index(folder), done)

    def complete(self) -> bool:
        return self.done


class MicPage(_Page):
    def __init__(self, wiz) -> None:
        super().__init__(
            wiz,
            "Microphone",
            "Choose the microphone you use in the game, then hold the button and say something.",
        )
        from dudecmd.speech.capture import list_input_devices

        self.mic = QComboBox()
        self.mic.addItem(DEFAULT, None)
        for d in list_input_devices():
            self.mic.addItem(d.name, d.name)
        cur = wiz.cfg["audio"]["input_device"]
        i = self.mic.findData(cur) if cur else 0
        self.mic.setCurrentIndex(max(i, 0))
        self.mic.currentIndexChanged.connect(self._changed)
        self.lay.addWidget(self.mic)
        self.lay.addWidget(label("Level", "muted"))
        self.lay.addWidget(
            LevelMeter(lambda: self.service.mic.buffer.level if self.service.mic else 0)
        )
        self.talk = QPushButton("\U0001f399  Hold and say \u201clanding gear\u201d")
        self.talk.setObjectName("talk")
        self.talk.setProperty("quiet", True)  # Next is the page's one purple button
        self.talk.pressed.connect(self._down)
        self.talk.released.connect(self._up)
        self.lay.addWidget(self.talk)
        self.result = label("", wrap=True)
        self.lay.addWidget(self.result)
        self.lay.addWidget(
            label(
                "If the meter doesn't move when you talk, pick another microphone. Virtual "
                "mics (SteelSeries Sonar or NVIDIA Broadcast) are fine.",
                "muted",
                wrap=True,
            )
        )
        self.lay.addStretch(1)
        self._qt = QtCall()

    def _changed(self) -> None:
        self.wiz.cfg["audio"]["input_device"] = self.mic.currentData()
        self.wiz.apply()

    def _down(self) -> None:
        if not self.service.try_start():
            self.result.setText("Still loading the speech model\u2026 try again in a moment.")
            return
        self.result.setText("Listening\u2026")

    def _up(self) -> None:
        def cb(t, _m):
            text = t.text or "(nothing \u2013 is this the right microphone?)"
            self._qt.call(lambda: self.result.setText(f"Heard: \u201c{text}\u201d"))

        if not self.service.try_stop(cb):
            self.result.setText("That was too short. Keep holding the button while you speak.")


# How you talk to it: a choice, not a key you must set first.
TALK_CHOICES = (
    (
        "ptt",
        "Push-to-Talk",
        "Hold a key while you speak. Nothing else you say is acted on, so it's the best "
        "fit with voice chat open.",
    ),
    (
        "open",
        "Open Mic",
        "Always listening: just say the command. A Mute key pauses it when you need to.",
    ),
    (
        "voice",
        "Wake Phrase",
        "Always listening, but it only acts after a word like “NOVA”. Everything else "
        "you say is ignored.",
    ),
)


class TalkPage(_Page):
    def __init__(self, wiz) -> None:
        super().__init__(
            wiz,
            "How Do You Want to Talk?",
            "You can change this any time in Settings › Voice.",
        )
        from dudecmd.store.config import talk_mode
        from dudecmd.ui.widgets.builder import ChoiceCard, card_group, scroll_body

        self.lay = scroll_body(self)  # large text: scrolls rather than squeezing the cards
        self.mode = talk_mode(wiz.cfg)
        group = card_group(self)
        self.cards = {}
        for key, title, text in TALK_CHOICES:
            c = ChoiceCard(title, text)
            c.setChecked(key == self.mode)
            c.toggled.connect(lambda on, k=key: on and self._pick(k))
            group.addButton(c)
            self.lay.addWidget(c)
            self.cards[key] = c
        self.key_label = label("Your push-to-talk key", "groupTitle")
        self.triggers = TriggerList(wiz.service, wiz.cfg["push_to_talk"]["triggers"], 90)
        self.triggers.changed.connect(self._update)
        self.key_hint = label(
            "Pick the key, mouse button or stick button you'll hold. It still does its usual "
            "job in the game.",
            "muted",
            wrap=True,
        )
        self.wake_label = label("Your wake phrase", "groupTitle")
        phrases = wiz.cfg["push_to_talk"].get("wake_phrases") or ["nova"]
        self.wake = QLineEdit(phrases[0])
        self.wake.setAccessibleName("Wake phrase")
        self.wake.textChanged.connect(self._update)
        self.wake_hint = label(
            "Say it first: “NOVA, landing gear”. One or two words that don't come up in "
            "chat work best.",
            "muted",
            wrap=True,
        )
        self.open_hint = label(
            "Tip: set a Mute key in Settings › Hotkeys, for when you're talking to people.",
            "muted",
            wrap=True,
        )
        for w in (
            self.key_label,
            self.triggers,
            self.key_hint,
            self.wake_label,
            self.wake,
            self.wake_hint,
            self.open_hint,
        ):
            self.lay.addWidget(w)
        self.lay.addStretch(1)
        self._pick(self.mode)

    def _pick(self, mode: str) -> None:
        self.mode = mode
        for w in (self.key_label, self.triggers, self.key_hint):
            w.setVisible(mode == "ptt")
        for w in (self.wake_label, self.wake, self.wake_hint):
            w.setVisible(mode == "voice")
        self.open_hint.setVisible(mode == "open")
        self._update()

    def _update(self) -> None:
        from dudecmd.store.config import clean_wake_phrases

        p = self.wiz.cfg["push_to_talk"]
        p["triggers"] = self.triggers.texts()
        p["open_mic"] = self.mode != "ptt"
        p["wake_enabled"] = self.mode == "voice"
        if self.mode == "voice":
            p["wake_phrases"] = clean_wake_phrases([self.wake.text()])
        self.wiz.apply()
        self.changed.emit()

    def complete(self) -> bool:
        if self.mode == "ptt":
            return bool(self.triggers.texts())
        if self.mode == "voice":
            return bool(self.wake.text().strip())
        return True


class RecognitionPage(_Page):
    def __init__(self, wiz) -> None:
        super().__init__(
            wiz,
            "Speech Model",
            "Run a quick speed test to find the speech model that suits your PC.",
        )
        from dudecmd.speech.engine import available_tiers

        self.tier = QComboBox()
        for t in available_tiers() or ["standard"]:
            self.tier.addItem(TIER_TEXT.get(t, t), t)
        self.tier.setCurrentIndex(max(0, self.tier.findData(wiz.cfg["recognition"]["tier"])))
        self.tier.currentIndexChanged.connect(self._tier)
        test = QPushButton("Run Speed Test")
        test.clicked.connect(self._test)
        self.result = label("", wrap=True)
        self.lay.addWidget(self.tier)
        self.lay.addLayout(row(test))
        self.lay.addWidget(self.result)
        self.lay.addStretch(1)
        self._qt = QtCall()

    def _tier(self) -> None:
        self.wiz.cfg["recognition"]["tier"] = self.tier.currentData()
        self.wiz.apply()

    def _test(self) -> None:
        from dudecmd.speech.benchmark import SLOW_MS, load_wav, sample_path

        if self.service.pipeline is None:
            self.result.setText("Still loading\u2026")
            return
        audio = load_wav(sample_path())
        times: list[float] = []
        self.result.setText("Testing\u2026")

        def got(t, _m):
            times.append(t.decode_ms)
            if len(times) < 3:
                self.service.pipeline.probe(audio, got)
                return
            best = min(times)
            if best <= SLOW_MS:
                msg = f"{best:.0f} ms per command. Your PC handles this model well."
            else:
                msg = f"{best:.0f} ms per command \u2013 slow. Pick the Light model above."
            self._qt.call(lambda: self.result.setText(msg))

        self.service.pipeline.probe(audio, got)


class VoicePage(_Page):
    def __init__(self, wiz) -> None:
        super().__init__(
            wiz,
            "Who Do You Want to Hear?",
            "Characters answer your commands and tell you what's happening as you play. "
            "Tones only answer.",
        )
        from dudecmd.feedback.custom import is_custom
        from dudecmd.feedback.packs import CONFIRMED, REPEAT, discover_packs
        from dudecmd.feedback.player import list_output_devices
        from dudecmd.ui.widgets.voice_gallery import VoiceGallery

        self._packs = {p.name: p for p in discover_packs()}
        self.pack = VoiceGallery()
        self.pack.set_voices(list(self._packs.values()), is_custom)
        self.pack.set_current(wiz.cfg["feedback"]["pack"], quiet=True)
        self.pack.play.connect(self._hear)
        self.out = QComboBox()
        self.out.addItem(DEFAULT, None)
        for _i, n in list_output_devices():
            self.out.addItem(n, n)
        cur = wiz.cfg["audio"]["output_device"]
        self.out.setCurrentIndex(max(0, self.out.findData(cur)) if cur else 0)
        self.pack.changed.connect(self._changed)
        self.out.currentIndexChanged.connect(self._changed)
        self.lay.addWidget(self.pack)
        self.about = label("", wrap=True)  # who the picked one is
        self.lay.addWidget(self.about)
        self._describe()
        self.lay.addWidget(label("Audio output", "muted"))
        self.lay.addWidget(self.out)
        b1 = QPushButton("\u25b6  Confirmed")
        b1.clicked.connect(lambda: self.service.feedback.test(CONFIRMED))
        b2 = QPushButton("\u25b6  Say Again")
        b2.clicked.connect(lambda: self.service.feedback.test(REPEAT))
        self.lay.addLayout(row(b1, b2))
        self.lay.addWidget(
            label(
                "To hear what's happening, set Game Telemetry to Yes in Star Citizen's options. "
                "You can change the voice any time in Settings › Sound.",
                "muted",
                wrap=True,
            )
        )
        self.lay.addStretch(1)

    def _hear(self, name: str) -> None:
        pack = self._packs.get(name)
        path = pack.pick("confirmed") if pack else None
        if path is not None:
            self.service.feedback.play_file(path)

    def _describe(self) -> None:
        pack = self._packs.get(self.pack.current() or "")
        self.about.setText(f"{pack.name}: {pack.description}" if pack else "")

    def _changed(self, *_args) -> None:
        self._describe()
        self.wiz.cfg["feedback"]["pack"] = self.pack.current()
        self.wiz.cfg["audio"]["output_device"] = self.out.currentData()
        self.wiz.apply()


class SetPage(_Page):
    def __init__(self, wiz) -> None:
        super().__init__(
            wiz,
            "Your Commands",
            "How do you want to set up your voice commands? You can switch any time.",
        )
        self.picker = ModePicker(wiz.service.commands.mode)
        self.lay.addWidget(self.picker)
        self.lay.addWidget(
            label(
                "Tip: two or three words work best, so \u201cpower on\u201d beats \u201cturn "
                "the power on\u201d.",
                "muted",
                wrap=True,
            )
        )
        self.updates = QCheckBox("Check for updates when NOVA starts")
        self.updates.setChecked(wiz.cfg.get("updates", {}).get("check_on_start", True))
        self.lay.addSpacing(12)
        self.lay.addWidget(self.updates)
        self.lay.addWidget(
            label(
                "Each time it starts, NOVA can check GitHub for a newer version. "
                "Updates only download when you click Update.",
                "muted",
                wrap=True,
            )
        )
        self.lay.addStretch(1)


class SetupWizard(BuilderShell):
    def __init__(self, service: VoiceService, theme=None, parent=None) -> None:
        super().__init__("Set Up NOVA", parent)
        self.service = service
        self.cfg = copy.deepcopy(service.config)
        self.resize(760, 620)
        self.set_page = SetPage(self)
        self.set_page.apply_text = "Start"
        self.set_pages(
            [
                GamePage(self),
                TalkPage(self),
                MicPage(self),
                RecognitionPage(self),
                VoicePage(self),
                self.set_page,
            ]
        )
        self.go(0)

    def has_answers(self) -> bool:
        return False  # every page applies as it goes: closing early loses nothing

    def apply(self) -> None:
        """Push the wizard's settings to the running service right away."""
        self.service.apply_config(self.cfg)
        self.cfg = copy.deepcopy(self.service.config)

    def accept(self) -> None:
        self.cfg.setdefault("updates", {})["check_on_start"] = self.set_page.updates.isChecked()
        mode = self.set_page.picker.mode()
        cs = self.service.commands
        if cs.mode != mode:
            cs.mode = mode
            self.service.commands_changed()
        self.apply()
        super().accept()
