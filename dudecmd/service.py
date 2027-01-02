"""The voice service behind the window: imported binds, speech model, mic, push-to-talk,
command set, live bind reload. No Qt here; the UI listens through plain callbacks, which
may arrive on any thread (the UI bridge moves them to the Qt thread).
"""

from __future__ import annotations

import copy
import logging
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path

from dudecmd import system
from dudecmd.importer.model import ActionIndex, Bind
from dudecmd.pipeline import ActivityLog, LogEntry, VoicePipeline
from dudecmd.store.commands import CommandSet, active_set_path, load_commands, save_commands
from dudecmd.store.config import active_wake_phrases, clean_wake_phrases, save_config
from dudecmd.store.files import data_root

log = logging.getLogger(__name__)

GAME_EXE = system.GAME_EXE


def empty_index() -> ActionIndex:
    return ActionIndex(channel="", language="english", actions=[], activation_modes={}, devices=[])


def trigger_conflicts(trigger_text: str, index: ActionIndex) -> list[str]:
    """Actions in the game that are bound to the same key/button as a push-to-talk trigger."""
    from dudecmd.triggers.base import Trigger

    try:
        t = Trigger.parse(trigger_text)
    except ValueError:
        return []
    if t.joy is not None:
        return _joystick_conflicts(t, index)
    out = []
    for a in index.actions:
        for b in a.binds:
            if b.device not in ("keyboard", "mouse"):
                continue
            if b.input == t.input and sorted(b.modifiers) == sorted(t.modifiers):
                out.append(a.label)
                break
    return out


def _joystick_conflicts(t, index: ActionIndex) -> list[str]:
    """Match the device by name. With several same-named devices (two vJoys), assume the
    game numbers them in the same order; the warning wording allows for that."""
    same = sorted(d.instance for d in index.devices if d.device == "joystick"
                  and d.product.strip().lower() == t.joy.name.strip().lower())  # fmt: skip
    if not same:
        return []
    instance = same[min(t.joy.occurrence, len(same)) - 1]
    out = []
    for a in index.actions:
        for b in a.binds:
            if b.device == "joystick" and b.instance == instance and b.input == t.input:
                if not b.modifiers:
                    out.append(a.label)
                    break
    return out


PATIENT_TAIL_S = 0.35  # Patient listening: keep recording a moment after release
WAKE_TAP_S = 0.35  # a push-to-talk press shorter than this is a tap
LIVE_EVERY_S = 0.6  # live words: how often the words so far are worked out while talking
LIVE_MIN_S = 0.4  # ...once this much has been said
PATIENT_END_S = 1.2  # Patient listening: Open Mic waits this long for you to finish


class SilenceWatch:
    """Push-to-talk recording ends on its own after `after_s` of quiet, once you've spoken.
    Audio thread only."""

    SPEECH = 0.012  # louder than this counts as talking
    QUIET = 0.007

    def __init__(self) -> None:
        self.after_s = 0.0
        self.reset()

    def reset(self) -> None:
        self.spoke = False
        self.quiet_s = 0.0

    def feed(self, block, rate: int) -> bool:
        """True when the recording should stop now."""
        import numpy as np

        if self.after_s <= 0 or not block.size:
            return False
        level = float(np.sqrt(np.mean(block * block)))
        if level > self.SPEECH:
            self.spoke, self.quiet_s = True, 0.0
        elif level < self.QUIET and self.spoke:
            self.quiet_s += block.size / rate
        return self.spoke and self.quiet_s >= self.after_s


def is_game_focused() -> bool | None:
    """True / False, or None when the system can't tell (Linux on Wayland)."""
    return system.game_focused()


RELOADED = "Binds reloaded:"


class VoiceService:
    def __init__(self, config: dict) -> None:
        self.config = config
        p = config.setdefault("push_to_talk", {})
        if p.get("open_mic_history_keep") != "always":
            p["open_mic_history"] = False  # "This Session Only": off again at every start
        self.change_hooks: list = []  # called after every edit to the command set (Undo)
        self.index: ActionIndex = empty_index()
        self.index_error: str | None = None
        self.commands_path: Path = active_set_path(config)
        self._keep_damaged(self.commands_path)
        self.commands: CommandSet = load_commands(self.commands_path)
        self.engine = None
        self.engine_error: str | None = None
        self.pipeline: VoicePipeline | None = None
        self.mic = None
        self.source = None  # keyboard/mouse hooks
        self.joy_source = None  # joystick buttons (only while a joystick trigger is set)
        self.router = None
        self.muted = False
        self.feedback = None
        self.matcher = None
        # In memory only (the Diagnostics page shows it); nothing is written to disk.
        self.activity = ActivityLog(None)
        self.state = "Idle"
        self.import_time: float | None = None
        # listeners
        self.on_state: list[Callable[[str], None]] = []
        self.on_entry: list[Callable[[LogEntry], None]] = []
        self.on_index: list[Callable[[ActionIndex], None]] = []
        self.on_headtrack: list[Callable[[dict], None]] = []  # head tracking's status
        self.head_tracking = None  # headtrack.feature.Feature, once started
        self.on_message: list[Callable[[str], None]] = []
        self.on_muted: list[Callable[[bool], None]] = []
        self.on_app: list[Callable[[str], None]] = []  # spoken app commands: pages, show, mute
        self.on_dictate: list[Callable[[tuple], None]] = []  # (text, at_cursor) into a note
        self.on_price: list[Callable[[str], None]] = []  # a spoken price lookup
        self.on_partial: list[Callable[[str], None]] = []  # words so far, while talking
        self._live_gen = 0  # one live-words loop per push-to-talk press
        self.on_caption: list[Callable[[str], None]] = []  # what the voice just said
        self.on_prompt: list[Callable[[str], None]] = []  # "Say confirm to run X"
        # A sequence's message step: (step, sequence name)
        self.on_seq_message: list[Callable[[tuple], None]] = []
        self._silence = SilenceWatch()  # Accessibility › Stop after silence
        self.activity.listeners.append(lambda e: self._emit(self.on_entry, e))
        self._observer = None
        self._reload_timer: threading.Timer | None = None
        self._try_active = False
        self._lock = threading.Lock()
        self._detector = None  # Open Mic UtteranceDetector, when on
        self.ui_focused = False  # NOVA's own window is in front (set by the UI)
        self.streamdeck = None  # the link Macro Pad buttons talk to, while it's allowed
        self.game_link = None  # Game Link (dudecmd/telemetry), while it's on
        self._helper = False  # this is the Macro Pad helper, with no window (helper.py)
        self.screen = None  # the mining scan reader, while it's turned on in Settings
        self.contract_reader = None  # reads mobiGlas contract pages for the board
        # (title, objectives) read off a mobiGlas contract page
        self.on_contract_page: list[Callable[[object], None]] = []
        self._ocr = None  # the OCR engine, while Optical Character Recognition is on
        self._ocr_lock = threading.Lock()
        self.on_scan: list[Callable[[object], None]] = []  # a mining scan value read on screen
        self.notes_editing = False  # a note takes keys now (set by the UI)
        self.overlay_windows: tuple[int, ...] = ()  # the overlays, never read (set by the UI)
        self.in_armistice = False  # the game log says so (set by the UI): mining search slows

    @staticmethod
    def _keep_damaged(path: Path) -> None:
        """A command set that can't be read (and has no good backup) would be saved over
        as an empty set. Keep a copy beside it first, so nothing is lost for good."""
        from dudecmd.store.commands import is_command_set

        if not path.is_file() or path.stat().st_size == 0 or is_command_set(path):
            return
        import shutil

        keep = path.with_name(f"{path.stem} (damaged {time.strftime('%Y-%m-%d %H%M')}).json")
        try:
            shutil.copy2(path, keep)
            log.warning("Couldn't read %s; kept a copy as %s", path, keep.name)
        except OSError as exc:
            log.warning("Couldn't keep a copy of damaged %s: %s", path, exc)

    # -- events --
    @staticmethod
    def _emit(listeners, value) -> None:
        for fn in list(listeners):
            try:
                fn(value)
            except Exception:
                log.exception("listener failed")

    def _set_state(self, s: str) -> None:
        self.state = s
        self._emit(self.on_state, s)

    def message(self, text: str) -> None:
        self._emit(self.on_message, text)

    # -- loading (blocking; run off the UI thread) --
    def import_index(self, channel: str | None = None) -> ActionIndex:
        from dudecmd.importer.channel import import_channel

        channel = channel or self.config.get("active_channel")
        if not channel:
            self.index_error = "No game folder chosen yet."
            return self.index
        try:
            index = import_channel(Path(channel))
        except Exception as exc:
            self.index_error = str(exc)
            raise
        self.index_error = None
        self.import_time = time.time()
        from dudecmd.binds import moved

        if moved.remember(self.config, (a.id for a in index.actions), self.before_update()):
            save_config(self.config)
            self._apply_access()
        self.set_index(index)
        return index

    def before_update(self) -> Path:
        """The last import before a game update, while there's anything to fix from it."""
        from dudecmd.importer.channel import BEFORE_FILE, default_cache_root

        return (
            default_cache_root() / Path(self.config.get("active_channel") or "").name / BEFORE_FILE
        )

    def set_index(self, index: ActionIndex) -> None:
        self.index = index
        if self.pipeline is not None:
            self.pipeline.set_index(index)
        self._emit(self.on_index, index)

    def load_engine(self) -> None:
        from dudecmd.speech.engine import SpeechEngine, available_tiers

        rec = self.config["recognition"]
        tier = rec["tier"]
        tiers = available_tiers()
        if tier not in tiers and tiers:
            tier = tiers[0]
        try:
            engine = SpeechEngine(tier)
        except Exception as exc:
            self.engine_error = str(exc)
            raise
        self.engine_error = None
        self.engine = engine
        if self.pipeline is not None:
            self.pipeline.engine = engine
            self.pipeline.reload_phrases()

    # -- running (UI thread) --
    def start(self, listen: bool = True, helper: bool = False) -> None:
        """Build the pipeline and open the mic and push-to-talk. Needs the engine loaded.
        listen=False: only press keys, for the Macro Pad helper (helper=True), which has no
        speech model, microphone, triggers, screen reading or Game Link."""
        from dudecmd.feedback.player import FeedbackPlayer, FeedbackSettings
        from dudecmd.feedback.rotation import FILE_NAME, Rotation
        from dudecmd.input.activation import TimingSettings
        from dudecmd.matching.matcher import PRESETS, Matcher

        rec = self.config["recognition"]
        self.matcher = Matcher(threshold=PRESETS[rec["sensitivity"]], fillers=tuple(rec["fillers"]))
        self.feedback = FeedbackPlayer(FeedbackSettings(None), Rotation(data_root() / FILE_NAME))
        self._apply_feedback()
        sender, guard, timer = self._sender()
        self.pipeline = VoicePipeline(
            engine=self.engine,
            matcher=self.matcher,
            commands=self.commands,
            index=self.index,
            sender=sender,
            guard=guard,
            feedback=self.feedback,
            activity=self.activity,
            timing=TimingSettings.from_config(self.config),
            on_state=self._set_state,
            timer_ctx=timer,
        )
        self.pipeline.on_app = lambda name: self._emit(self.on_app, name)
        self.pipeline.on_dictate = lambda text, at: self._emit(self.on_dictate, (text, at))
        self.pipeline.dictating = lambda: self.notes_editing
        self.pipeline.on_price = lambda words: self._emit(self.on_price, words)
        self.pipeline.layout_names = lambda: list(self.config.get("overlay_layouts") or {})
        self.pipeline.on_prompt = lambda text: self._emit(self.on_prompt, text)
        self.pipeline.on_message = lambda step, name: self._emit(self.on_seq_message, (step, name))
        from dudecmd.input.game_action import GameActions

        self.pipeline.game = GameActions(
            lambda: self.game_link,
            lambda: bool(self.config.get("game_link", {}).get("actions", True)),
        )
        from dudecmd.ocr.find import TextFinder

        self.pipeline.text_finder = TextFinder(self.ocr_engine, hide=lambda: self.overlay_windows)
        self.feedback.on_played = lambda text: self._emit(self.on_caption, text)
        self._apply_access()
        self.pipeline.start()
        self._helper = helper
        if listen:
            self.open_mic()
            self.start_triggers()
        self.watch_binds()
        self.apply_streamdeck()
        if listen:  # the Macro Pad helper has nothing that uses Game Link
            self.apply_game_link()
            self.apply_screen()
            self.apply_head_tracking()

    def set_streamdeck(self, on: bool) -> None:
        """Turn Macro Pad buttons on or off straight away (Install Plug-in does this)."""
        self.config.setdefault("streamdeck", {})["enabled"] = bool(on)
        save_config(self.config)
        if self.pipeline is not None:
            self.apply_streamdeck()

    def game_now(self):
        """What the game says right now through Game Link (telemetry.situation.Live), or
        None, and each feature carries on its own way. Only ever read: nothing is pressed
        because of it."""
        if self.game_link is None:
            return None
        from dudecmd.telemetry import situation

        return situation.live(self.game_link)

    def game_frame(self):
        """The newest telemetry frame, menus and loading included, or None when the game
        isn't telling. Only ever read, like game_now."""
        if self.game_link is None:
            return None
        from dudecmd.telemetry import situation

        return situation.fresh(self.game_link)

    def apply_game_link(self) -> None:
        """Open or close the connection to the game's telemetry service.
        Nothing it receives presses anything (see dudecmd/telemetry); what the player asks
        for goes to the game over it too (input.game_action)."""
        on = bool(self.config.get("game_link", {}).get("enabled", True))
        if on and self.game_link is None:
            from dudecmd.telemetry import client, passphrase

            secret = os.environ.get("NOVA_GAME_LINK_PASSPHRASE")  # tools/replay_telemetry.py
            self.game_link = client.Link(
                lambda: passphrase.channels_from_config(self.config),
                secret=(lambda: secret) if secret else None,
            )
            self.game_link.start()
        elif not on and self.game_link is not None:
            self.game_link.stop()
            self.game_link = None

    def apply_head_tracking(self) -> None:
        """Settings › Head Tracking. Nothing is loaded and no camera opens until the
        player turns it on or opens that page."""
        if self.head_tracking is None:
            on = bool((self.config.get("head_tracking") or {}).get("enabled"))
            if not on:
                return
            self.head_tracking_feature()
        self.head_tracking.apply()

    def head_tracking_feature(self):
        """Head tracking's controller, made the first time it's needed."""
        if self.head_tracking is None:
            from dudecmd.headtrack.feature import Feature

            self.head_tracking = Feature(self)
            self.on_index.append(lambda index: self.head_tracking.refresh_binds(index))
        return self.head_tracking

    def apply_streamdeck(self) -> None:
        """Settings › Macro Pad: open or close the link the plug-in talks to."""
        on = bool(self.config.get("streamdeck", {}).get("enabled"))
        if on and self.streamdeck is None:
            from dudecmd.streamdeck.link import StreamDeckLink

            link = StreamDeckLink(self, helper=self._helper)
            problem = link.start()
            if problem:
                self.message(problem)
                return
            self.streamdeck = link
        elif not on and self.streamdeck is not None:
            self.streamdeck.stop()
            self.streamdeck = None
        if not self._helper:  # whether the plug-in may start the helper while we're closed
            from dudecmd.streamdeck import helper

            if on:
                helper.write_launcher()
            else:
                helper.remove_launcher()

    def ocr_on(self) -> bool:
        s = self.config.get("screen", {})
        return bool(s.get("enabled")) and system.screen_capture_available()

    def ocr_engine(self):
        """The OCR engine, made the first time something needs it, while Optical Character
        Recognition is on (and its files are there). None otherwise. One engine serves
        the mining scan reader and Sequences' text steps."""
        if not self.ocr_on():
            return None
        with self._ocr_lock:
            if self._ocr is None:
                from dudecmd.ocr import engine

                if not engine.installed():
                    return None
                self._ocr = engine.Ocr(threads=engine.default_threads())
            return self._ocr

    def apply_screen(self) -> None:
        """Settings › Optical Character Recognition: run the mining scan reader only while
        it's turned on. Off, it stops, and with OCR off the models go too."""
        s = self.config.get("screen", {})
        on = self.ocr_on() and bool(s.get("scan"))
        if not self.ocr_on():
            with self._ocr_lock:
                self._ocr = None
        if on and self.screen is None:
            from dudecmd.ocr.reader import ScreenReader

            reader = ScreenReader(
                lambda scan: self._emit(self.on_scan, scan),
                on_gone=lambda: self._emit(self.on_scan, None),
                hide=lambda: self.overlay_windows,
                on_problem=self.message,
                engine=self.ocr_engine(),
                calm=lambda: self.in_armistice,
                game=self.game_now,
            )
            if reader.start():
                self.screen = reader
        elif not on and self.screen is not None:
            self.screen.stop()
            self.screen = None
        self._apply_contract_reader()

    def contract_reading_on(self) -> bool:
        k = self.config.get("contracts") or {}
        return self.ocr_on() and bool(k.get("enabled", True)) and bool(k.get("read_screen", True))

    def _apply_contract_reader(self) -> None:
        """Read mobiGlas contract pages while the Contract Board and its screen reading
        are on."""
        on = self.contract_reading_on()
        if on and self.contract_reader is None:
            from dudecmd.ocr.contract_reader import ContractReader

            reader = ContractReader(
                lambda title, objectives: self._emit(self.on_contract_page, (title, objectives)),
                self.ocr_engine(),
                hide=lambda: self.overlay_windows,
            )
            if reader.start():
                self.contract_reader = reader
        elif not on and self.contract_reader is not None:
            self.contract_reader.stop()
            self.contract_reader = None

    def _sender(self):
        try:
            return system.make_sender(self.config["behavior"]["only_when_game_focused"])
        except system.SystemProblem as exc:
            from dudecmd.pipeline import NullSender

            log.warning("Can't press keys: %s", exc)
            self.message(str(exc))
            return NullSender(), None, None

    def _apply_feedback(self) -> None:
        from dudecmd.feedback.packs import discover_packs
        from dudecmd.feedback.player import FeedbackSettings

        if self.feedback is None:
            return
        fb = self.config["feedback"]
        packs = discover_packs()
        self.feedback._packs = {}  # voices may have been made or deleted: look again
        pack = next((p for p in packs if p.name == fb["pack"]), packs[0] if packs else None)
        self.feedback.settings = FeedbackSettings(
            pack,
            self.config["audio"]["output_device"],
            fb["volume"],
            fb["confirmed_on"],
            fb["repeat_on"],
            fb["aborted_on"],
            fb["unavailable_on"],
            fb.get("repeat_volume"),
            bool(self.config.get("access", {}).get("visual_only")),
        )
        self.feedback._cache.clear()

    def open_mic(self) -> None:
        from dudecmd.speech.capture import Microphone

        if self.mic is not None:
            self.mic.close()
        self.mic = Microphone(self.config["audio"]["input_device"])
        try:
            self.mic.open()
        except Exception as exc:
            self.message(f"Couldn't open the microphone: {exc}")
            return
        if self.mic.fell_back:
            self.message(
                f"Microphone {self.mic.device_name!r} not found; using {self.mic.opened_name}."
            )
        self.set_open_mic()

    # -- Open Mic --
    @property
    def open_mic_on(self) -> bool:
        return self._detector is not None

    def set_open_mic(self) -> None:
        """Start or stop Open Mic to match the settings."""
        from dudecmd.speech.capture import UtteranceDetector

        p = self.config["push_to_talk"]
        on = bool(p.get("open_mic")) and self.mic is not None and self.pipeline is not None
        if self.pipeline is not None:
            pl = self.pipeline
            pl.open_mic_history = bool(p.get("open_mic_history"))
            wake = active_wake_phrases(p)
            pl.wake_grace_s = float(p.get("wake_grace_s") or 6.0)
            if wake != pl.wake_phrases:
                pl.wake_phrases = wake
                pl.reload_phrases()  # helps the speech model spell the wake phrase
        end_s = PATIENT_END_S if self.access.get("patient") else None
        if on and (
            self._detector is None or self._detector.END_S != (end_s or UtteranceDetector.END_S)
        ):
            self._detector = UtteranceDetector(end_s=end_s)
        elif not on:
            self._detector = None
        if self.mic is not None:
            self.mic.buffer.listener = self._mic_block

    def skip_wake_phrase(self) -> None:
        """Open Mic with a wake phrase: listen for one command without saying it. A quick
        tap of push-to-talk does this."""
        if self._detector is None or self.muted or self.pipeline is None:
            return
        if not self._open_mic_may_listen():
            return
        self.pipeline.wake_now()

    def _open_mic_may_listen(self) -> bool:
        """With "only while the game is in front" on, Open Mic also listens while Void
        Command itself is in front (to try it on the Diagnostics page). Keys still only reach
        the game while the game is in front."""
        if not self.config["behavior"]["only_when_game_focused"]:
            return True
        return self.ui_focused or is_game_focused() is not False  # None: can't tell

    def open_mic_status(self) -> str | None:
        """For the Diagnostics page: None when Open Mic is off."""
        if self._detector is None:
            return None
        if self.muted:
            return "Paused: voice commands are muted."
        if not self._open_mic_may_listen():
            return "Paused: Star Citizen isn't the active window."
        wake = active_wake_phrases(self.config["push_to_talk"])
        if wake:
            names = " or ".join(f"“{w}”" for w in wake)
            return f"Listening. Start with {names}, then say a command."
        return "Listening. Say a command."

    @property
    def access(self) -> dict:
        return self.config.get("access") or {}

    def _mic_block(self, block) -> None:
        """Audio thread: every block from the microphone."""
        buf = self.mic.buffer if self.mic is not None else None
        if buf is not None and buf.recording and not self._try_active:
            if self._silence.feed(block, buf.rate):
                self._silence.reset()
                threading.Thread(target=self._finish_recording, daemon=True).start()
        if self._detector is not None:
            self._open_mic_block(block)

    def _apply_access(self) -> None:
        """Accessibility settings that change how listening and matching work."""
        from dudecmd.matching.matcher import DEFAULT_MARGIN, PATIENT, PATIENT_MARGIN, PRESETS

        a = self.access
        if self.matcher is not None:
            base = PRESETS[self.config["recognition"]["sensitivity"]]
            patient = bool(a.get("patient"))
            self.matcher.threshold = min(base, PATIENT) if patient else base
            self.matcher.margin = PATIENT_MARGIN if patient else DEFAULT_MARGIN
            self.matcher.set_stutter(bool(a.get("stutter")))
        self._silence.after_s = float(a.get("auto_stop_s") or 0.0)
        if self.pipeline is not None:
            self.pipeline.voice_control = bool(a.get("voice_control"))
            b = self.config["behavior"]
            self.pipeline.voice_abort = bool(b.get("voice_abort", True))
            self.pipeline.abort_phrases = clean_wake_phrases(b.get("abort_phrases"))
            n = self.config.get("notes") or {}
            if "dictate_phrases" in n:
                self.pipeline.dictate_phrases = clean_wake_phrases(n.get("dictate_phrases"))
            pr = self.config.get("prices") or {}
            self.pipeline.prices_on = bool(pr.get("enabled"))
            if "phrases" in pr:
                self.pipeline.price_phrases = clean_wake_phrases(pr.get("phrases"))
            self.pipeline.note_phrases = {
                f"app:{k}_notes": clean_wake_phrases(n.get(f"{k}_phrases"))
                for k in ("show", "hide", "edit")
                if f"{k}_phrases" in n
            }
            word = " ".join(str(b.get("combine_word") or "").lower().split())
            self.pipeline.combine_word = word if b.get("combine") else ""
            self.pipeline.concurrent = bool(b.get("concurrent", True))
            ids = a.get("confirm_actions") or []
            self.pipeline.confirm_ids = set(ids) if a.get("confirm_risky") else set()
            phrase = " ".join(str(a.get("confirm_phrase") or "").lower().split())
            self.pipeline.confirm_phrase = phrase or "confirm"
            self.pipeline.reload_phrases()

    def _open_mic_block(self, block) -> None:
        """Audio thread. Hands finished utterances to the pipeline."""
        det = self._detector
        if det is None:
            return
        if self.muted or self._try_active or self.mic.buffer.recording:
            if det.active:
                det.reset()  # push-to-talk (or Try it) has the mic
            return
        audio = det.feed(block)
        if audio is None:
            return
        if not self._open_mic_may_listen():
            return  # not even recognized while another app is in front
        self.pipeline.heard(audio)

    def start_triggers(self) -> None:
        """Push-to-talk plus the abort and mute hotkeys, from keys, mouse and joystick."""
        from dudecmd.store.config import talk_triggers
        from dudecmd.triggers.base import (
            HookTriggerSource,
            HotkeyState,
            PushToTalkState,
            TriggerRouter,
            parse_triggers,
        )

        ptt = parse_triggers(talk_triggers(self.config), self.message)
        b = self.config["behavior"]
        abort = parse_triggers(b.get("abort_hotkeys") or [], self.message)
        mute = parse_triggers(b.get("mute_hotkeys") or [], self.message)
        hide = parse_triggers(b.get("hide_overlay_hotkeys") or [], self.message)
        focus = parse_triggers(b.get("overlay_focus_hotkeys") or [], self.message)
        board = parse_triggers(b.get("contract_board_hotkeys") or [], self.message)
        prices = parse_triggers(b.get("price_check_hotkeys") or [], self.message)
        states = [
            PushToTalkState(ptt, self._ptt_down, self._ptt_up),
            HotkeyState(abort, self.abort),
            HotkeyState(mute, lambda: self.set_muted(not self.muted)),
            # Hide All runs on the UI thread, like a spoken app command.
            HotkeyState(hide, lambda: self._emit(self.on_app, "overlays")),
            HotkeyState(focus, lambda: self._emit(self.on_app, "focus")),
            HotkeyState(board, lambda: self._emit(self.on_app, "contracts")),
            HotkeyState(prices, lambda: self._emit(self.on_app, "prices")),
        ]
        if self.router is None:
            self.router = TriggerRouter(states)
        else:
            self.router.states = states  # read on every event, so a swap is enough
        if self.source is None:
            source = HookTriggerSource(self.router)
            # Typing in a note: push-to-talk still works, but its key doesn't type there.
            source.hold_back = lambda: self.notes_editing and system.own_window_in_front()
            try:
                source.start()
                self.source = source
            except (system.SystemProblem, OSError) as exc:
                # Joystick push-to-talk can still work, so carry on.
                log.warning("Can't watch the keyboard: %s", exc)
                self.message(str(exc))
        every = [*ptt, *abort, *mute, *hide, *focus, *board, *prices]
        wants_joy = any(t.joy is not None for t in every)
        if wants_joy and self.joy_source is None:
            from dudecmd.triggers.joystick import JoystickTriggerSource

            self.joy_source = JoystickTriggerSource(self.router)
            self.joy_source.start()
            if self.joy_source.hub.error:
                self.message(self.joy_source.hub.error)
        elif not wants_joy and self.joy_source is not None:
            self.joy_source.stop()
            self.joy_source = None

    # -- hotkeys --
    def abort(self) -> None:
        """Abort hotkey: stop a running sequence or command and release held keys."""
        if self.pipeline is not None and self.pipeline.abort():
            self.message("Aborted.")

    def set_muted(self, on: bool) -> None:
        self.muted = bool(on)
        if self.pipeline is not None:
            self.pipeline.muted = self.muted
            if self.muted and self.mic is not None and self.mic.buffer.recording:
                self.mic.buffer.stop()
                self.pipeline.recording_finished(None, time.perf_counter())
        self._emit(self.on_muted, self.muted)

    @property
    def toggle_talk(self) -> bool:
        return self.access.get("talk_mode") == "toggle"

    def _ptt_down(self) -> None:
        if self.mic is None or self._try_active:
            return
        if self.toggle_talk and self.mic.buffer.recording:
            self._finish_recording()  # second press: done talking
            return
        self._silence.reset()
        self._ptt_down_at = time.perf_counter()
        self.mic.buffer.start()
        self.pipeline.recording_started()
        self._start_live_words()

    def _live_words_on(self) -> bool:
        o = self.config.get("overlay", {})
        return bool(
            o.get("enabled", True) and o.get("show_listening", True) and o.get("live_words", True)
        )

    def _start_live_words(self) -> None:
        """While push-to-talk is held, work out the words so far every LIVE_EVERY_S and
        show them on the overlay. Only for showing: the command still comes from the whole
        clip once the key is let go, and it never waits behind these."""
        if self.engine is None or self.muted or not self._live_words_on():
            return
        self._live_gen += 1
        gen = self._live_gen
        threading.Thread(target=self._live_words, args=(gen,), daemon=True).start()

    def _live_words(self, gen: int) -> None:
        last = ""
        while True:
            time.sleep(LIVE_EVERY_S)
            mic, engine = self.mic, self.engine
            if gen != self._live_gen or mic is None or engine is None:
                return
            audio = mic.buffer.snapshot()
            if audio is None:
                return  # let go
            from dudecmd.speech.capture import PRE_ROLL_S, SAMPLE_RATE

            if audio.size < (PRE_ROLL_S + LIVE_MIN_S) * SAMPLE_RATE:
                continue
            try:
                text = engine.partial(audio)
            except Exception:
                log.exception("Live words failed")
                return
            if text and text != last and gen == self._live_gen and mic.buffer.recording:
                last = text
                self._emit(self.on_partial, text)

    def _ptt_up(self) -> None:
        if self.mic is None or self._try_active or self.toggle_talk:
            return
        if self._wake_tap():
            return
        if self.access.get("patient"):
            # Catch the end of a word said just as the key comes up.
            threading.Timer(PATIENT_TAIL_S, self._finish_recording, (time.perf_counter(),)).start()
            return
        self._finish_recording()

    def _wake_tap(self) -> bool:
        """Open Mic with a wake phrase: a quick tap of push-to-talk (too short to say
        anything) skips the wake phrase. Holding it and talking works as always."""
        if time.perf_counter() - getattr(self, "_ptt_down_at", 0.0) > WAKE_TAP_S:
            return False
        if self._detector is None or self.pipeline is None or not self.pipeline.wake_phrases:
            return False
        with self._lock:
            if self.mic is not None and self.mic.buffer.recording:
                self.mic.buffer.stop()  # nothing was said: drop it
        self.skip_wake_phrase()
        if not self.pipeline.awake:  # paused or muted: nothing is listening after all
            self.pipeline.recording_finished(None, time.perf_counter())
        return True

    @property
    def listening(self) -> bool:
        """Is anything you say being taken down right now? False once the clip is full,
        as when push-to-talk's release was never seen (another window took it)."""
        if self.pipeline is not None and self.pipeline.awake:
            return True
        if self.mic is None or not self.mic.buffer.recording:
            return False
        from dudecmd.speech.capture import MAX_CLIP_S

        return time.perf_counter() - getattr(self, "_ptt_down_at", 0.0) < MAX_CLIP_S

    def _finish_recording(self, t: float | None = None) -> None:
        with self._lock:
            if self.mic is None or not self.mic.buffer.recording:
                return  # already ended (silence, mute or a second press)
            t = t or time.perf_counter()
            audio = self.mic.buffer.stop()
        self.pipeline.recording_finished(audio, t)

    def shutdown(self) -> None:
        self.stop_watch()
        if self.head_tracking is not None:
            self.head_tracking.shutdown()
        if self.game_link is not None:
            self.game_link.stop()
            self.game_link = None
        if self.streamdeck is not None:
            self.streamdeck.stop()
            self.streamdeck = None
        if self.screen is not None:
            self.screen.stop()
            self.screen = None
        if self.contract_reader is not None:
            self.contract_reader.stop()
            self.contract_reader = None
        if self.source is not None:
            self.source.stop()
            self.source = None
        if self.joy_source is not None:
            self.joy_source.stop()
            self.joy_source = None
        from dudecmd.triggers.joystick import JoystickHub

        if JoystickHub._instance is not None:
            JoystickHub._instance.shutdown()
        if self.pipeline is not None:
            self.pipeline.stop()
        if self.mic is not None:
            self.mic.close()
            self.mic = None
        self.flush()

    # -- settings --
    def apply_config(self, new: dict) -> None:
        """Save new settings and restart only the parts that changed."""
        # Changed in place: parts that kept a reference to the config (a box's saved
        # height, say) would otherwise save their stale copy later, undoing these settings.
        old = copy.deepcopy(self.config)
        fresh = copy.deepcopy(new)
        self.config.clear()
        self.config.update(fresh)
        save_config(self.config)
        if self.pipeline is None:
            return
        self.apply_streamdeck()
        self.apply_game_link()
        self.apply_screen()
        self.apply_head_tracking()
        rec_o, rec_n = old["recognition"], new["recognition"]
        if rec_o["tier"] != rec_n["tier"]:
            threading.Thread(target=self._reload_engine, daemon=True).start()
        if (rec_o["sensitivity"], rec_o["fillers"]) != (rec_n["sensitivity"], rec_n["fillers"]):
            from dudecmd.matching.matcher import PRESETS

            self.matcher.threshold = PRESETS[rec_n["sensitivity"]]
            self.matcher.fillers = tuple(rec_n["fillers"])
            self.pipeline.reload_phrases()
        self._apply_access()
        if old["audio"]["input_device"] != new["audio"]["input_device"]:
            self.open_mic()
        else:
            self.set_open_mic()
        hotkeys = (
            "abort_hotkeys",
            "mute_hotkeys",
            "hide_overlay_hotkeys",
            "overlay_focus_hotkeys",
            "contract_board_hotkeys",
            "price_check_hotkeys",
        )
        if old["push_to_talk"] != new["push_to_talk"] or any(
            old["behavior"].get(k) != new["behavior"].get(k) for k in hotkeys
        ):
            self.start_triggers()
        self._apply_feedback()
        if old["behavior"] != new["behavior"] or old.get("preferences") != new.get("preferences"):
            from dudecmd.input.activation import TimingSettings

            sender, guard, timer = self._sender()
            self.pipeline.guard = guard
            self.pipeline.timing = TimingSettings.from_config(new)
        if old.get("active_channel") != new.get("active_channel"):
            threading.Thread(target=self._reimport, daemon=True).start()
            self.watch_binds()

    def _reload_engine(self) -> None:
        self.message("Loading the speech model…")
        try:
            self.load_engine()
            self.message(f"The {self.engine.tier.title()} speech model is ready.")
        except Exception as exc:
            self.message(f"Couldn't load the speech model: {exc}")

    def _reimport(self) -> None:
        try:
            self.import_index()
            self.message(f"{RELOADED} {len(self.index.actions)} actions.")
        except Exception as exc:
            self.message(f"Couldn't read binds: {exc}")

    def reload_binds(self) -> None:
        threading.Thread(target=self._reimport, daemon=True).start()

    # -- live bind reload --
    def watch_binds(self) -> None:
        self.stop_watch()
        channel = self.config.get("active_channel")
        if not channel:
            return
        from dudecmd.importer.channel import ACTIONMAPS_REL

        folder = (Path(channel) / ACTIONMAPS_REL).parent
        if not folder.is_dir():
            return
        try:
            from watchdog.events import FileSystemEventHandler
            from watchdog.observers import Observer
        except ImportError:
            return
        service = self

        class Handler(FileSystemEventHandler):
            def on_any_event(self, event):
                if Path(str(event.src_path)).name.lower() == "actionmaps.xml":
                    service._schedule_reload()

        self._observer = Observer()
        self._observer.schedule(Handler(), str(folder), recursive=False)
        self._observer.daemon = True
        self._observer.start()

    def _schedule_reload(self) -> None:
        with self._lock:
            if self._reload_timer is not None:
                self._reload_timer.cancel()
            self._reload_timer = threading.Timer(0.5, self._reimport)  # debounce
            self._reload_timer.daemon = True
            self._reload_timer.start()

    def stop_watch(self) -> None:
        if self._observer is not None:
            self._observer.stop()
            self._observer = None

    # -- command sets --
    def save(self) -> None:
        save_commands(self.commands, self.commands_path)
        if self.pipeline is not None:
            self.pipeline.commands_dirty = False

    def flush(self) -> None:
        """Save use counts collected while playing."""
        if self.pipeline is not None and self.pipeline.commands_dirty:
            self.save()

    def commands_changed(self) -> None:
        """Call after editing phrases: save and update the matcher and model hints."""
        self.save()
        if self.pipeline is not None:
            self.pipeline.reload_phrases()
        for hook in self.change_hooks:
            hook()

    def use_set(self, commands: CommandSet, path: Path) -> None:
        self.commands, self.commands_path = commands, Path(path)
        self.config["command_set"] = str(path)
        save_config(self.config)
        self.save()
        if self.pipeline is not None:
            self.pipeline.set_commands(commands)
        for hook in self.change_hooks:  # a new set: Undo starts over
            hook()

    def save_copy(self, path: Path) -> None:
        """Write a backup copy of the current set; keep working in the current file."""
        save_commands(self.commands, Path(path))

    def open_set(self, path: Path) -> None:
        self.use_set(load_commands(Path(path)), Path(path))

    def unusable_commands(self) -> list[str]:
        """Commands in the current set that can't run with this PC's binds: the action has
        no keyboard or mouse bind here, or isn't in this game version. Empty until binds
        are loaded."""
        from dudecmd.importer.model import STATUS_READY

        actions = {a.id: a for a in self.index.actions}
        if not actions:
            return []
        out = []
        for cmd in self.commands.commands:
            if not cmd.enabled or not cmd.phrases:
                continue
            action = actions.get(cmd.action_id)
            if action is None:
                out.append(f"{cmd.action_id} (not in this game version)")
            elif action.status != STATUS_READY:
                out.append(action.label)
        return sorted(set(out), key=str.lower)

    def save_as(self, path: Path) -> None:
        """Copy the current set to a new file and keep working in the copy."""
        self.use_set(self.commands, Path(path))

    # -- "Try it" (records outside push-to-talk, never executes) --
    def try_start(self) -> bool:
        if self.mic is None or self.pipeline is None or self.engine is None:
            return False
        self._try_active = True
        self.mic.buffer.start()
        return True

    def try_stop(self, callback) -> bool:
        """callback(transcript, match) runs on the recognition thread."""
        self._try_active = False
        if self.mic is None or self.pipeline is None:
            return False
        audio = self.mic.buffer.stop()
        if audio is None:
            return False
        self.pipeline.probe(audio, callback)
        return True

    # -- helpers for the UI --
    def action(self, action_id: str):
        return next((a for a in self.index.actions if a.id == action_id), None)

    def target_label(self, target_id: str) -> str:
        """What a command or sequence id is called in messages."""
        seq = self.commands.sequence(target_id)
        if seq is not None:
            return f"sequence “{seq.name}”"
        c = self.commands.get(target_id)
        if c is None:
            return target_id
        a = self.action(c.action_id)
        return a.label if a else c.action_id

    def voice_binds(self, action) -> list[Bind]:
        from dudecmd.pipeline import voice_binds

        prefer = self.config.get("preferences", {}).get("prefer_device", "keyboard")
        return voice_binds(action, prefer)
