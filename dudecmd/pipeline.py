"""The voice pipeline: push-to-talk -> capture -> Whisper -> matcher -> key press -> clip.

Threads (spec, "Threads"):
* hook thread      - push-to-talk down/up (HookTriggerSource)
* audio callback   - fills the pre-roll/clip buffer only
* recognition      - owns the Whisper model, one job at a time
* executor         - single queue for key presses and sequences, so input never overlaps

Nothing reaches the game unless the matcher accepts the phrase.
"""

from __future__ import annotations

import logging
import queue
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from dudecmd.feedback.packs import ABORTED, REPEAT, UNAVAILABLE
from dudecmd.importer.model import KEYBOARD, MOUSE, Action, ActionIndex, Bind
from dudecmd.input.activation import Plan, TimingSettings, UnsupportedBind, build_plan
from dudecmd.input.arbiter import STICKY, ArbitratedSender, KeyArbiter
from dudecmd.input.base import InputSender
from dudecmd.input.keymap import KeyInfo
from dudecmd.input.player import PlayResult, play
from dudecmd.matching.matcher import MatchResult
from dudecmd.store.commands import Command, CommandSet

log = logging.getLogger(__name__)

OPEN_MIC_MIN_SCORE = 90.0  # Open Mic needs a closer match than push-to-talk
MAX_RUNNING = 3  # commands and Sequences running at the same time
MAX_JOINED = 3  # "gear and lights and doors": at most this many commands in one breath

IDLE = "Idle"
LISTENING = "Listening"
PROCESSING = "Processing"

# Built-in phrases that work on NOVA itself (Settings › Accessibility).
APP = "app:"
DEFAULT_ABORT_PHRASES = ["cancel", "abort", "abort sequence"]
APP_PHRASES = {
    "app:release": ["release", "let go"],  # sticky holds
    "app:abort": DEFAULT_ABORT_PHRASES,  # yours replace these (Settings › Voice)
    "app:confirm": ["confirm"],  # risky commands
    "app:repeat": ["repeat that", "do that again"],
    "app:mute": ["mute voice commands"],
    "app:commands": ["open commands"],
    "app:sequences": ["open sequences"],
    "app:diagnostics": ["open diagnostics"],
    "app:settings": ["open settings"],
    "app:show": ["show nova"],
    "app:overlays": ["hide overlays", "show overlays"],
    "app:focus": ["overlay focus"],
    "app:show_notes": ["show notes"],
    "app:hide_notes": ["hide notes"],
    "app:toggle_notes": ["toggle notes"],
    "app:edit_notes": ["edit notes"],
    "app:show_contracts": ["show contracts"],
    "app:hide_contracts": ["hide contracts"],
    "app:next_stop": ["next stop"],
    "app:prices": ["uex lookup", "price check"],
    "app:status": ["status report"],
}
APP_LABELS = {
    "app:release": "Let go of held keys",
    "app:abort": "Abort Sequence",
    "app:confirm": "Confirm",
    "app:repeat": "Repeat the last command",
    "app:mute": "Mute voice commands",
    "app:commands": "Open the Commands page",
    "app:sequences": "Open the Sequences page",
    "app:diagnostics": "Open the Diagnostics page",
    "app:settings": "Open Settings",
    "app:show": "Show NOVA",
    "app:overlays": "Hide or show the overlays",
    "app:focus": "Click the overlays (Overlay Focus)",
    "app:show_notes": "Show notes",
    "app:hide_notes": "Hide notes",
    "app:toggle_notes": "Show or hide notes",
    "app:edit_notes": "Edit notes",
    "app:show_contracts": "Show the Contract Board",
    "app:hide_contracts": "Hide the Contract Board",
    "app:next_stop": "Say the next stop",
    "app:prices": "Open UEX Lookup",
    "app:status": "Status report",
}
CONFIRM_S = 10.0  # how long a risky command waits for "confirm"
WAKE_TRIES = 3  # after the wake phrase, how many misses in a row can be retried


# -- bind choice -------------------------------------------------------------------------


DEFAULT_DICTATE_PHRASES = ("take a note", "note")
# Said before a name, these look up its price: "price check quantainium".
DEFAULT_PRICE_PHRASES = ("price check", "price of", "going rate for", "how much is")
# Phrases for a feature's own overlay work whenever the feature is on, like Abort's,
# without turning on Voice control (which runs the rest of the app by voice).
FEATURE_PHRASES = {
    "app:show_notes",
    "app:hide_notes",
    "app:toggle_notes",
    "app:edit_notes",
    "app:show_contracts",
    "app:hide_contracts",
    "app:next_stop",
    "app:status",
}
EXACT_SCORE = 95.0  # a phrase said in full, not just close


def strip_dictate_phrase(text: str, phrases) -> str | None:
    """ "Note: pick up medpens." -> "pick up medpens." None when it doesn't start with
    one of the phrases, or nothing follows it."""
    import re

    for p in sorted((" ".join(str(p).split()) for p in phrases), key=len, reverse=True):
        if not p:
            continue
        words = r"\W+".join(re.escape(w) for w in p.split())
        m = re.match(rf"\s*{words}\b[\s,:;.!\-–—]*", text, re.IGNORECASE)
        if m:
            rest = text[m.end() :].strip()
            return rest[:1].upper() + rest[1:] if rest else None
    return None


def bind_key(b: Bind) -> str:
    return f"{b.device}:{'+'.join([*b.modifiers, b.input])}"


def key_choice(token: str, modifiers=()) -> str:
    """The bind_choice of a generic step that presses ``token`` with ``modifiers``."""
    device = MOUSE if token.startswith(("mouse", "mwheel")) else KEYBOARD
    return f"{device}:{'+'.join([*modifiers, token])}"


def bind_from_key(choice: str | None) -> Bind | None:
    """The bind a generic step presses, from its bind_choice ("keyboard:lalt+q")."""
    device, _, keys = (choice or "").partition(":")
    parts = [k for k in keys.split("+") if k]
    if device not in (KEYBOARD, MOUSE) or not parts:
        return None
    return Bind(device, 1, parts[-1], parts[:-1])


def key_label(choice: str | None) -> str:
    """What a generic step's key is called on screen: "Left Alt + Q"."""
    from dudecmd.triggers.joystick import trigger_label

    _device, _, keys = (choice or "").partition(":")
    return trigger_label(keys) if keys else "?"


def voice_binds(action: Action, prefer: str = KEYBOARD) -> list[Bind]:
    """The binds voice can press, your preferred device first (keyboard unless you chose
    mouse in Preferences), each in the game's order."""
    usable = [b for b in action.binds if b.is_voice_usable]
    keys = [b for b in usable if b.device == KEYBOARD]
    mouse = [b for b in usable if b.device == MOUSE]
    return mouse + keys if prefer == MOUSE else keys + mouse


def choose_bind(action: Action, choice: str | None, prefer: str = KEYBOARD) -> Bind | None:
    binds = voice_binds(action, prefer)
    if choice:
        for b in binds:
            if bind_key(b) == choice:
                return b
    return binds[0] if binds else None


# -- decisions ----------------------------------------------------------------------------

BUSY = "It's already running, or too much else is. Try again in a moment."
EXECUTE = "execute"
REJECT = "reject"
NOT_AVAILABLE = "unavailable"


def reply_for(decision) -> str | None:
    """The command's or sequence's own reply setting (None: the voice pack's line)."""
    if decision.sequence is not None:
        return getattr(decision.sequence.sequence, "reply", None)
    return getattr(decision.command, "reply", None)


def is_undock(decision) -> bool:
    """Asked to undock, not to dock: the game has one key for both, so go by the phrase."""
    return bool(re.search(r"\bun-?dock", decision.match.phrase or "", re.IGNORECASE))


def asked_for(decision) -> set[str]:
    """Every game action a command sets off, by ID."""
    out: set[str] = set()
    for d in [decision, *decision.then]:
        if d.action is not None:
            out.add(d.action.id)
        if d.sequence is not None:
            out |= {s.step.action_id for s in d.sequence.steps if s.step.action_id}
    return out


@dataclass
class Decision:
    kind: str
    match: MatchResult
    command: Command | None = None
    action: Action | None = None
    plan: Plan | None = None
    note: str = ""
    sequence: object = None  # SequencePlan when the phrase belongs to a sequence
    then: list[Decision] = field(default_factory=list)  # joined commands, run after this

    @property
    def label(self) -> str:
        if self.sequence is not None:
            return f"Sequence: {self.sequence.sequence.name}"
        if self.action is not None:
            return self.action.label
        return self.command.action_id if self.command else "no match"


def decide(
    match: MatchResult,
    commands: CommandSet,
    actions: dict[str, Action],
    modes: dict,
    timing: TimingSettings,
    game=None,
) -> Decision:
    """game: input.game_action.GameActions, which can do some actions that have no key."""
    if not match.accepted:
        return Decision(REJECT, match, note=match.reason)
    seq = commands.sequence(match.command_id)
    if seq is not None:
        from dudecmd.sequences.runner import plan_sequence

        sp = plan_sequence(seq, actions, modes, timing, game)
        d = Decision(EXECUTE, match, sequence=sp)
        if sp.too_long:
            d.kind, d.note = NOT_AVAILABLE, f"sequence is over the limit ({sp.total_ms} ms)"
        elif sp.runnable_actions == 0:
            d.kind, d.note = NOT_AVAILABLE, "no step in this sequence can be pressed"
        return d
    cmd = commands.get(match.command_id)
    if cmd is None:
        return Decision(REJECT, match, note="command was deleted")
    action = actions.get(cmd.action_id)
    if action is None:
        return Decision(NOT_AVAILABLE, match, cmd, note=f"Missing action {cmd.action_id}")
    bind = choose_bind(action, cmd.bind_choice, timing.prefer_device if timing else KEYBOARD)
    if bind is None:
        if game is not None and game.call(action.id, None, cmd.hold_ms, cmd.sticky):
            return Decision(EXECUTE, match, cmd, action)
        return Decision(NOT_AVAILABLE, match, cmd, action, note="no keyboard or mouse bind")
    try:
        plan = build_plan(bind, modes, timing, hold_ms=cmd.hold_ms)
    except UnsupportedBind as exc:
        return Decision(NOT_AVAILABLE, match, cmd, action, note=str(exc))
    return Decision(EXECUTE, match, cmd, action, plan, note="; ".join(plan.warnings))


def split_joined(text: str, word: str) -> list[str]:
    """ "landing gear and lights on" -> ["landing gear", "lights on"] for the word "and".
    The joining word only counts as a whole word; empty pieces are dropped."""
    words = word.lower().split()
    if not words:
        return [text]
    pattern = r"\b" + r"\s+".join(map(re.escape, words)) + r"\b"
    parts = (p.strip(" ,.;:!?-") for p in re.split(pattern, text, flags=re.IGNORECASE))
    return [p for p in parts if p]


def _sounds_like(heard: str, word: str) -> bool:
    """One word of the confirmation phrase, allowing for how speech-to-text spells it:
    "confirmed" or "confirms" for "confirm", or a letter off ("conform")."""
    if heard == word or (heard.startswith(word) and len(heard) - len(word) <= 2):
        return True
    from difflib import SequenceMatcher

    return len(word) >= 4 and SequenceMatcher(None, heard, word).ratio() >= 0.8


def _clip_details(t) -> str:
    """Why a transcript came back empty: clip length, input level, speech found."""
    peak = getattr(t, "peak", None)
    if peak is None:
        return ""
    level = "silent" if peak < 0.003 else ("very quiet" if peak < 0.05 else "ok")
    db = 20 * __import__("math").log10(max(peak, 1e-6))
    return (
        f" (clip {t.duration_s:.1f} s, peak {db:.0f} dBFS = {level}, "
        f"speech found {getattr(t, 'voiced_s', 0):.1f} s)"
    )


# -- activity log --------------------------------------------------------------------------


@dataclass
class LogEntry:
    time: str
    transcript: str
    command: str  # matched command label, or "no match"
    score: float
    runner_up: str
    latency_ms: float | None
    outcome: str
    kind: str = ""  # execute | reject | unavailable | dropped
    clip_s: float | None = None  # push-to-talk clip length
    decode_ms: float | None = None  # speech recognition time
    recognized_ms: float | None = None  # release -> match decided
    trace: list[tuple[float, str]] = field(default_factory=list)  # (ms after release, event)
    dry: bool = False  # test mode: keys were not sent
    ok: bool = False  # the command ran (or would have, in test mode)
    command_id: str | None = None  # the closest command, matched or not (for the coach)
    runner_up_id: str | None = None
    runner_up_score: float = 0.0
    accepted: bool = False  # the matcher accepted it (it may still not have run)

    def line(self) -> str:
        lat = f"{self.latency_ms:.0f} ms" if self.latency_ms is not None else "-"
        return (
            f"{self.time}\t{self.transcript!r}\t{self.command}\t{self.score:.0f}\t"
            f"{self.runner_up}\t{lat}\t{self.outcome}"
        )


class ActivityLog:
    """Last 500 entries in memory and in a rolling text file."""

    LIMIT = 500

    def __init__(self, path: Path | None = None) -> None:
        self.entries: deque[LogEntry] = deque(maxlen=self.LIMIT)
        self.path = path
        self.listeners: list[Callable[[LogEntry], None]] = []
        self._writes = 0

    def add(self, entry: LogEntry) -> None:
        self.entries.append(entry)
        if self.path:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self._writes += 1
                if self._writes % 50 == 0:
                    text = "\n".join(e.line() for e in self.entries) + "\n"
                    self.path.write_text(text, encoding="utf-8")
                else:
                    with open(self.path, "a", encoding="utf-8") as f:
                        f.write(entry.line() + "\n")
            except OSError as exc:
                log.warning("Activity log write failed: %s", exc)
        for fn in self.listeners:
            fn(entry)


# -- executor -------------------------------------------------------------------------------


class NullSender(InputSender):
    """Test mode: goes through the full timing, sends nothing."""

    dry = True

    def press(self, key: KeyInfo) -> None:
        pass

    def release(self, key: KeyInfo) -> None:
        pass

    def wheel(self, key: KeyInfo) -> None:
        pass

    def is_physically_down(self, key: KeyInfo) -> bool:
        return False

    def move_mouse(self, x: int, y: int) -> None:
        pass


class _StampingSender(InputSender):
    """Records when each event went out: latency (first event) and the step-by-step trace."""

    def __init__(self, inner: InputSender, t0: float | None = None) -> None:
        self.inner = inner
        self.t0 = t0
        self.first: float | None = None
        self.trace: list[tuple[float, str]] = []

    def press(self, key: KeyInfo) -> None:
        self.inner.press(key)
        self._log(key, "down", True)

    def release(self, key: KeyInfo) -> None:
        self.inner.release(key)
        self._log(key, "up", False)

    def wheel(self, key: KeyInfo) -> None:
        self.inner.wheel(key)
        self._log(key, "notch", True)

    def _log(self, key: KeyInfo, what: str, starts: bool) -> None:
        from dudecmd.importer.display import key_name

        now = time.perf_counter()
        if starts and self.first is None:
            self.first = now
        if self.t0 is not None:
            self.trace.append(((now - self.t0) * 1000, f"{key_name(key.token)} {what}"))

    def note(self, what: str) -> None:
        """Something other than a key: the game did it itself."""
        now = time.perf_counter()
        if self.first is None:
            self.first = now
        if self.t0 is not None:
            self.trace.append(((now - self.t0) * 1000, what))

    def is_physically_down(self, key: KeyInfo) -> bool:
        return self.inner.is_physically_down(key)

    def move_mouse(self, x: int, y: int) -> None:
        self.inner.move_mouse(x, y)
        if self.first is None:
            self.first = time.perf_counter()


@dataclass
class Job:
    decision: Decision
    t_release: float
    transcript: object = None
    recognized_ms: float | None = None
    counts: bool = True  # False for the editor's Test button: don't bump use counts


@dataclass
class Probe:
    """A one-off "Try it" recording: recognize and match, never execute."""

    audio: object
    callback: Callable[[object, MatchResult], None]


class VoicePipeline:
    def __init__(
        self,
        *,
        engine,
        matcher,
        commands: CommandSet,
        index: ActionIndex,
        sender: InputSender,
        guard: Callable[[], str | None] | None,
        feedback,
        activity: ActivityLog,
        timing: TimingSettings | None = None,
        on_state: Callable[[str], None] | None = None,
        timer_ctx=None,
    ) -> None:
        self.engine = engine
        self.matcher = matcher
        self.commands = commands
        self.sender = sender
        self.guard = guard
        self.feedback = feedback
        self.activity = activity
        self.timing = timing or TimingSettings()
        self.on_state = on_state or (lambda s: None)
        self.timer_ctx = timer_ctx
        self.last_latency_ms: float | None = None
        self.last_transcript = None
        self.commands_dirty = False
        self.dry_run = False  # test mode: full pipeline and timing, no keys sent
        self.muted = False  # push-to-talk ignored entirely
        self.open_mic_history = False  # list Open Mic misses on the Diagnostics page (memory only)
        self._recog_q: queue.Queue = queue.Queue()
        # Jobs waiting for the executor. _submit decides how many may wait or run.
        self._exec_q: queue.Queue = queue.Queue()
        # Running at the same time (Settings › Commands): each job on its own thread,
        # sharing the keyboard through the arbiter. Off: one at a time, one waiting.
        self.concurrent = True
        self.arbiter = KeyArbiter()
        self._run_lock = threading.Lock()
        self._running: dict[int, tuple[Job, threading.Event]] = {}  # owner -> (job, abort)
        self._next_owner = 0
        # Accessibility (set by the service from Settings).
        self.voice_control = False  # the app:* phrases beyond release/confirm/abort
        self.voice_abort = True  # "abort" stops a running Sequence, like the Abort key
        self.abort_phrases = list(DEFAULT_ABORT_PHRASES)
        self.note_phrases: dict[str, list[str]] = {}  # app id -> the player's phrases
        # Settings › Commands › Chain commands: "gear and lights" runs both ("" = off).
        self.combine_word = ""
        # A sequence's message step: (step, sequence name), shown on an overlay.
        self.on_message: Callable[[object, str], None] = lambda step, name: None
        self.game = None  # asks the game to do it instead of a key press (GameActions)
        self.text_finder = None  # finds text on screen for a sequence's text steps (OCR on)
        self.confirm_ids: set[str] = set()  # actions that wait for the confirmation phrase
        self.confirm_phrase = "confirm"  # Settings › Commands › Confirmation phrase
        self.on_app: Callable[[str], None] = lambda name: None  # pages, mute, show
        # Dictation into notes (spec 7A.6, E5). While a note is being typed in, what's said
        # goes in at the cursor; otherwise "note, <words>" adds a line. (text, at_cursor)
        self.on_dictate: Callable[[str, bool], None] = lambda text, at_cursor: None
        self.dictating: Callable[[], bool] = lambda: False  # set by the service
        self.dictate_phrases: list[str] = list(DEFAULT_DICTATE_PHRASES)
        self.on_price: Callable[[str], None] = lambda words: None  # a spoken lookup
        self.price_phrases: list[str] = list(DEFAULT_PRICE_PHRASES)
        self.prices_on = False  # UEX Lookup is turned on in Settings
        self.on_prompt: Callable[[str], None] = lambda text: None  # "Say confirm…"
        self.held: list[KeyInfo] = []  # sticky holds still down
        self._held_lock = threading.Lock()
        self.pending: tuple | None = None  # (Job, expires) waiting for "confirm"
        # Open Mic wake phrases: only what follows one counts ("computer, landing gear").
        self.wake_phrases: list[str] = []
        self.wake_grace_s = 6.0  # after the wake phrase or a miss: no need to say it again
        self._awake_until = 0.0
        self._wake_misses = 0
        self._wake_timer: threading.Timer | None = None
        self.last_decision: Decision | None = None  # for "repeat that"
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self.set_index(index)
        self.reload_phrases()

    def set_index(self, index: ActionIndex) -> None:
        """New binds (live reload). Swapped as one reference, so threads see old or new."""
        self.index = index
        self.actions = {a.id: a for a in index.actions}

    def set_commands(self, commands: CommandSet) -> None:
        self.commands = commands
        self.reload_phrases()

    def reload_phrases(self) -> None:
        phrases = self.commands.phrases()
        from dudecmd.matching.normalize import normalize

        # A phrase you gave one of your own commands or Sequences stays yours.
        taken = {normalize(p, ()) for ps in phrases.values() for p in ps}
        app_phrases = dict(APP_PHRASES)
        for name in self.layout_names():  # Overlay layouts: "hauling layout"
            app_phrases[f"{APP}layout:{name}"] = [f"{name} layout"]
        for app_id, words in app_phrases.items():
            if app_id == "app:abort":
                words = self.abort_phrases
            elif app_id == "app:confirm":
                words = [self.confirm_phrase]
            elif app_id in self.note_phrases:
                words = self.note_phrases[app_id]
            if self._app_phrase_on(app_id):
                free = [w for w in words if normalize(w, ()) not in taken]
                if free:
                    phrases[app_id] = free
        self.matcher.set_phrases(phrases, self.commands.phrase_modes())
        if self.engine is not None:
            self.engine.set_vocabulary(self.wake_phrases + self.commands.phrases_by_use())

    def _app_phrase_on(self, app_id: str) -> bool:
        if app_id == "app:release":
            return self.voice_control or any(c.sticky for c in self.commands.commands)
        if app_id == "app:confirm":
            return False  # the phrase goes in the same breath: "Eject, confirm"
        if app_id == "app:abort":
            return self.voice_abort
        if app_id == "app:prices":
            return self.prices_on
        if app_id in FEATURE_PHRASES:
            return True
        return self.voice_control

    def layout_names(self) -> list[str]:
        """Set by the service: the names of the saved overlay layouts."""
        return []

    def release_held(self) -> bool:
        """Let go of every sticky hold. Returns True if anything was held."""
        with self._held_lock:
            keys, self.held = self.held, []
        for k in reversed(keys):
            try:
                self.sender.release(k)
            except Exception:
                log.exception("Couldn't release %s", k.token)
        self.arbiter.give_back_all(STICKY)
        return bool(keys)

    @property
    def busy(self) -> bool:
        """Something is pressing keys right now."""
        return bool(self._running)

    @staticmethod
    def _job_ids(job: Job) -> set[str]:
        out = set()
        for d in [job.decision, *job.decision.then]:
            if d.sequence is not None:
                out.add(d.sequence.sequence.id)
            elif d.command is not None:
                out.add(d.command.id)
            elif d.action is not None:  # a Stream Deck keybind button
                out.add(d.action.id)
        return out

    def _submit(self, job: Job) -> None:
        """Queue a job, or raise queue.Full: too much is already running, or this same
        command is (running it twice at once would only fight itself)."""
        with self._run_lock:
            with self._exec_q.mutex:
                waiting = [j for j in self._exec_q.queue if j is not None]
            if not self.concurrent:
                if waiting:
                    raise queue.Full
            else:
                if len(self._running) + len(waiting) >= MAX_RUNNING:
                    raise queue.Full
                busy_ids = set()
                for j in [*waiting, *(r[0] for r in self._running.values())]:
                    busy_ids |= self._job_ids(j)
                if self._job_ids(job) & busy_ids:
                    raise queue.Full
            self._exec_q.put_nowait(job)

    def needs_confirm(self, d: Decision) -> bool:
        if not self.confirm_ids:
            return False
        if d.sequence is not None:
            steps = d.sequence.sequence.steps
            return any(st.action_id in self.confirm_ids for st in steps if st.enabled)
        return d.command is not None and d.command.action_id in self.confirm_ids

    # Called from the hook thread: keep these fast.
    def recording_started(self) -> None:
        if not self.muted:
            self.on_state(LISTENING)

    def recording_finished(self, audio, t_release: float) -> None:
        if audio is None or self.muted:  # under 250 ms: accidental tap, ignore silently
            self.on_state(IDLE)
            return
        self.on_state(PROCESSING)
        self._recog_q.put((audio, t_release))

    def heard(self, audio) -> bool:
        """Open Mic: an utterance from the live stream. Dropped while muted or while the
        previous one is still waiting, so it never builds a backlog."""
        if self.muted or self._recog_q.qsize() > 0:
            return False
        self._recog_q.put((audio, time.perf_counter(), True))
        return True

    def abort(self) -> bool:
        """Abort hotkey: stop what's running, drop what's queued, release held keys.

        Returns True if there was anything to stop.
        """
        dropped = False
        try:
            while True:
                job = self._exec_q.get_nowait()
                if job is None:  # shutting down: put it back
                    self._exec_q.put_nowait(None)
                    break
                dropped = True
                self._log(job.decision, None, "aborted before it started", kind="aborted")
        except queue.Empty:
            pass
        released = self.release_held()
        self.pending = None
        with self._run_lock:
            running = [ev for _job, ev in self._running.values()]
        if running or dropped or released:
            for ev in running:  # stops every run, wherever it is
                ev.set()
            self.feedback.play(ABORTED)
            return True
        return False

    def probe(self, audio, callback: Callable[[object, MatchResult], None]) -> None:
        """Recognize a clip on the recognition thread and report the match. Never executes."""
        self._recog_q.put(Probe(audio, callback))

    # -- threads --
    def start(self) -> None:
        self._stop.clear()
        loops = ((self._recognition_loop, "recognition"), (self._executor_loop, "executor"))
        for target, name in loops:
            t = threading.Thread(target=target, name=name, daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self) -> None:
        # Never leave a key down when NOVA closes: stop whatever is running (each
        # run lets go of its own keys as it stops), wait a moment for that, then let go of
        # sticky holds.
        with self._run_lock:
            running = list(self._running.values())
        for _job, ev in running:
            ev.set()
        deadline = time.monotonic() + 1.0
        while self._running and time.monotonic() < deadline:
            time.sleep(0.01)
        self.release_held()
        self._stop.set()
        self._recog_q.put(None)
        self._exec_q.put_nowait(None)
        for t in self._threads:
            t.join(3)
        self._threads.clear()

    def _recognition_loop(self) -> None:
        while not self._stop.is_set():
            item = self._recog_q.get()
            if item is None:
                return
            if isinstance(item, Probe):
                try:
                    t = self.engine.transcribe(item.audio)
                    item.callback(t, self.matcher.match(t.text))
                except Exception:
                    log.exception("Try-it recognition failed")
                continue
            audio, t_release, *rest = item
            open_mic = bool(rest and rest[0])
            try:
                self.process(audio, t_release, open_mic=open_mic)
            except Exception:
                log.exception("Recognition failed")
                if not open_mic:
                    self.feedback.play(REPEAT)
                    self.on_state(IDLE)

    def process(self, audio, t_release: float, *, open_mic: bool = False) -> Decision:
        """Recognize one clip and queue the command.

        Open Mic clips are silent unless they run a command: no sound, no state change and
        nothing listed (unless open_mic_history is on) for anything else.
        """
        # Typing in a note: push-to-talk dictates. Decode without the command hints.
        into_note = not open_mic and self.dictating()
        if into_note:
            transcript = self.engine.transcribe(audio, hints=False)
        else:
            transcript = self.engine.transcribe(audio)
        text = transcript.text
        # With a wake phrase, Open Mic only acts on what's addressed to it, so it can use
        # the normal sensitivity instead of Open Mic's extra-close matching.
        addressed = open_mic and bool(self.wake_phrases)
        if addressed:
            text = self._after_wake(transcript, t_release)
            if text is None:
                return Decision(REJECT, MatchResult(transcript.text, "", False, reason="no wake"))
        core, confirmed = self._split_confirm(text)
        match = self.matcher.match(core)
        if confirmed:
            # A command that itself ends in the word wins if it fits better as said.
            whole = self.matcher.match(text)
            if whole.accepted and (not match.accepted or whole.score > match.score):
                match, core, confirmed = whole, text, False
            else:
                match.transcript = text  # show and list what was said, "confirm" and all
        if open_mic and not addressed and match.accepted and match.score < OPEN_MIC_MIN_SCORE:
            match.accepted = False
            match.reason = (
                f"only a {match.score:.0f}% match, Open Mic needs {OPEN_MIC_MIN_SCORE:.0f}%"
            )
        recognized_ms = (time.perf_counter() - t_release) * 1000
        info = {"transcript": transcript, "recognized_ms": recognized_ms}
        quiet = open_mic and not addressed and not self.open_mic_history
        if not open_mic or addressed:
            said = self._dictation(text, match, into_note)
            if said is not None:
                if addressed:
                    self._sleep()
                return self._dictate(said, into_note, match, transcript, recognized_ms)
            words = self._price_words(text, match)
            if words is not None:
                if addressed:
                    self._sleep()
                return self._price(words, match, transcript, recognized_ms)
        pending, self.pending = self.pending, None
        if match.accepted and (match.command_id or "").startswith(APP):
            if addressed:
                self._sleep()
            return self._app(match, pending, t_release, transcript, recognized_ms, confirmed)
        if pending is not None:  # anything but "confirm" cancels the risky command
            self._log_app(match, pending[0].decision.label, "canceled: not confirmed", **info)
        modes = self.index.activation_modes
        decision = decide(match, self.commands, self.actions, modes, self.timing, self.game)
        if self.combine_word:
            joined = self._joined(core, match, strict=open_mic and not addressed)
            if joined is not None:
                decision = joined
        if decision.kind == EXECUTE and not confirmed and self.needs_confirm(decision):
            # Open Mic too: a risky command heard by accident is exactly what this is for.
            self._phrase_required(decision, transcript, recognized_ms, quiet=quiet)
            return decision
        if decision.kind == EXECUTE:
            if addressed:
                self._sleep()
            if open_mic:
                self.on_state(PROCESSING)
            self.last_transcript = transcript
            try:
                self._submit(Job(decision, t_release, transcript, recognized_ms))
                self.last_decision = decision
                # Acknowledge as soon as it's recognized, not after the keys are sent.
                self._acknowledge(decision)
            except queue.Full:
                busy = "dropped: still busy with the previous command"
                if not quiet:
                    self._log(decision, None, busy, kind="dropped", **info)
                if not open_mic:
                    self.feedback.play(REPEAT)
                self.on_state(IDLE)
        elif open_mic and not addressed:
            if not quiet and transcript.text:
                self.last_transcript = transcript
                self._log(decision, None, f"Open Mic: {decision.note or decision.kind}", **info)
        else:
            self.last_transcript = transcript
            clip = UNAVAILABLE if decision.kind == NOT_AVAILABLE else REPEAT
            self.feedback.play(clip)
            outcome = decision.note or decision.kind
            if not transcript.text:
                outcome += _clip_details(transcript)
            self._log(decision, None, outcome, **info)
            self.on_state(IDLE)
            if addressed:
                self._wake_missed()
        return decision

    # -- Open Mic wake phrase --
    def _after_wake(self, transcript, t_release: float) -> str | None:
        """What to match, or None to ignore this utterance (it wasn't for us)."""
        from dudecmd.matching.wake import split_wake_any

        now = time.monotonic()
        heard, rest = split_wake_any(transcript.text, self.wake_phrases, self.matcher.fillers)
        waiting = self.pending is not None and now < self.pending[1]
        if heard:
            self._wake_misses = 0
            if not rest:  # just the wake phrase: listen for the command on its own
                self._wake(now)
                self.feedback.prompt()
                self.last_transcript = transcript
                if self.open_mic_history:
                    self._log_wake(transcript, "heard the wake phrase, listening")
                return None
            return rest
        if now < self._awake_until or waiting:
            return transcript.text
        if self.open_mic_history and transcript.text.strip():
            self.last_transcript = transcript
            self._log_wake(transcript, "no wake phrase, ignored")
        return None

    def wake_now(self) -> bool:
        """The skip-the-wake-phrase key: listen for a command as if the wake phrase had
        just been said. False when there's no wake phrase to skip."""
        if not self.wake_phrases:
            return False
        self._wake_misses = 0
        self._wake(time.monotonic())
        self.feedback.prompt()
        return True

    def _wake(self, now: float) -> None:
        self._awake_until = now + self.wake_grace_s
        self.on_state(LISTENING)
        if self._wake_timer is not None:
            self._wake_timer.cancel()
        self._wake_timer = threading.Timer(self.wake_grace_s + 0.05, self._wake_expired)
        self._wake_timer.daemon = True
        self._wake_timer.start()

    @property
    def awake(self) -> bool:
        """The wake phrase was said (or skipped): waiting for a command."""
        return time.monotonic() < self._awake_until

    def _wake_expired(self) -> None:
        if self._awake_until and time.monotonic() >= self._awake_until:
            self._sleep()
            self.on_state(IDLE)

    def _sleep(self) -> None:
        self._awake_until = 0.0
        self._wake_misses = 0
        if self._wake_timer is not None:
            self._wake_timer.cancel()
            self._wake_timer = None

    def _wake_missed(self) -> None:
        """A command after the wake phrase didn't work: let them say it again, a few times."""
        self._wake_misses += 1
        if self._wake_misses >= WAKE_TRIES:
            self._sleep()
        else:
            self._wake(time.monotonic())

    def _log_wake(self, transcript, outcome: str) -> None:
        match = MatchResult(transcript.text, "", False, reason=outcome)
        self._log(Decision(REJECT, match), None, f"Open Mic: {outcome}", transcript=transcript)

    def _split_confirm(self, text: str) -> tuple[str, bool]:
        """ "Eject, confirm" -> ("eject", True): what comes before the confirmation phrase
        is matched on its own, so saying the phrase never costs the match. A risky command
        needs it, in the same breath; any other command just runs. Near misses of the
        phrase count ("confirmed", "conform"), and so does a joining word before it
        ("eject and confirm"). Without the phrase at the end, the text is left as it is."""
        if not self.confirm_phrase.strip():
            return text, False
        from dudecmd.matching.normalize import normalize

        words = normalize(text, ()).split()
        tail = normalize(self.confirm_phrase, ()).split()
        n = len(tail)
        if not tail or len(words) <= n:
            return text, False
        if not all(_sounds_like(a, b) for a, b in zip(words[-n:], tail, strict=True)):
            return text, False
        core = words[:-n]
        while len(core) > 1 and core[-1] in ("and", "then", "please", "now"):
            core = core[:-1]
        return " ".join(core), True

    def _phrase_required(self, d: Decision, transcript, recognized_ms, *, quiet=False) -> None:
        """A risky command said without the confirmation phrase: it doesn't run."""
        self.last_transcript = transcript
        self.feedback.play(REPEAT)
        if not quiet:
            self._log(
                d,
                None,
                f"confirmation phrase required: say “{self.confirm_phrase}” after it",
                kind="confirm",
                transcript=transcript,
                recognized_ms=recognized_ms,
            )
        self.on_state(IDLE)

    def _ask_confirm(self, job: Job) -> None:
        """Hold a risky command until "confirm" (or drop it on anything else / time out)."""
        d = job.decision
        self.pending = (job, time.monotonic() + CONFIRM_S)
        self.last_transcript = job.transcript
        self.feedback.prompt()
        self.on_prompt(f"Say “{self.confirm_phrase}” to run {d.label}")
        self._log(
            d,
            None,
            f"waiting for “{self.confirm_phrase}”",
            kind="confirm",
            transcript=job.transcript,
            recognized_ms=job.recognized_ms,
        )

    def _acknowledge(self, decision: Decision) -> None:
        self.feedback.answered(asked_for(decision))
        reply = reply_for(decision)
        if reply is None and is_undock(decision) and self.feedback.acknowledge_undock():
            return
        self.feedback.acknowledge(reply)

    def _app(
        self, match, pending, t_release, transcript, recognized_ms, confirmed=False
    ) -> Decision:
        """One of the built-in phrases that works on NOVA itself."""
        app_id = match.command_id
        info = {"transcript": transcript, "recognized_ms": recognized_ms}
        layout = app_id.removeprefix(f"{APP}layout:") if app_id.startswith(f"{APP}layout:") else ""
        what = f"Use the {layout} overlay layout" if layout else APP_LABELS.get(app_id, app_id)
        label = f"NOVA: {what}"
        self.last_transcript = transcript
        d = Decision(EXECUTE, match)
        if app_id == "app:confirm":
            if pending is None or time.monotonic() > pending[1]:
                self.feedback.play(REPEAT)
                self._log_app(match, label, "nothing is waiting to be confirmed", **info)
            else:
                job = pending[0]
                try:
                    self._submit(job)
                    self.last_decision = job.decision
                    self._acknowledge(job.decision)
                    self._log_app(match, label, f"confirmed {job.decision.label}", **info)
                except queue.Full:
                    self.feedback.play(REPEAT)
                    self._log_app(match, label, "still busy; not run", **info)
            self.on_state(IDLE)
            return d
        if pending is not None:
            self._log_app(match, pending[0].decision.label, "canceled: not confirmed", **info)
        if app_id == "app:abort":
            # Same as the Abort key, which plays its own "aborted" line.
            if self.abort():
                self._log_app(match, label, "stopped what was running", **info)
            elif pending is not None:  # it called off a command waiting for "confirm"
                self.feedback.play(ABORTED)
            else:
                self.feedback.play(REPEAT)
                self._log_app(match, label, "nothing was running", ok=False, **info)
            self.on_state(IDLE)
            return d
        ok, outcome = True, "done"
        if app_id == "app:release":
            ok = self.release_held()
            outcome = "let go of held keys" if ok else "no keys were being held"
        elif app_id == "app:repeat":
            last = self.last_decision
            if last is None:
                ok, outcome = False, "nothing to repeat yet"
            elif self.needs_confirm(last) and not confirmed:  # "Repeat that, confirm"
                self._phrase_required(last, transcript, recognized_ms)
                return d
            else:
                try:
                    self._submit(Job(last, t_release, transcript, recognized_ms))
                    self.feedback.answered(asked_for(last))
                    outcome = f"repeating {last.label}"
                except queue.Full:
                    ok, outcome = False, "still busy with the last command"
        else:
            self.on_app(app_id[len(APP) :])
        if not ok:
            self.feedback.play(REPEAT)
        elif app_id != "app:status" or not self.feedback.has("statusgood"):
            self.feedback.acknowledge(None)  # a spoken report is its own answer
        self._log_app(match, label, outcome, ok=ok, **info)
        if not (app_id == "app:repeat" and ok):
            self.on_state(IDLE)
        return d

    # -- dictation into notes --
    def _dictation(self, text: str, match, into_note: bool) -> str | None:
        """The words to put in a note, or None if this is a command as usual."""
        if not text.strip():
            return None
        exact = match.accepted and match.score >= EXACT_SCORE
        if into_note:
            # Only a NOVA phrase said on its own ("edit notes") still runs.
            if exact and (match.command_id or "").startswith(APP):
                return None
            return text.strip()
        words = strip_dictate_phrase(text, self.dictate_phrases)
        if words is None or (exact and not (match.command_id or "").startswith(APP)):
            return None  # one of the player's own commands, said in full, wins
        return words

    def _dictate(self, words, into_note, match, transcript, recognized_ms) -> Decision:
        self.last_transcript = transcript
        self.on_dictate(words, into_note)
        self.feedback.acknowledge(None)
        where = "at the cursor" if into_note else "as a new line"
        self._log_app(
            match,
            "NOVA: Write in a note",
            f"added {where}",
            transcript=transcript,
            recognized_ms=recognized_ms,
        )
        self.on_state(IDLE)
        return Decision(EXECUTE, match, note="dictation")

    # -- price lookups --
    def _price_words(self, text: str, match) -> str | None:
        """What to look up, for "price check quantainium"; None if it's a command."""
        if not self.prices_on or not text.strip():
            return None
        words = strip_dictate_phrase(text, self.price_phrases)
        exact = match.accepted and match.score >= EXACT_SCORE
        if words is None or (exact and not (match.command_id or "").startswith(APP)):
            return None  # one of the player's own commands, said in full, wins
        words = words.rstrip(" .?!")
        first, _, rest = words.partition(" ")
        if rest and first.lower() in ("a", "an", "the", "some"):  # "price of a P8-SC"
            words = rest
        return words

    def _price(self, words, match, transcript, recognized_ms) -> Decision:
        self.last_transcript = transcript
        self.on_price(words)
        self.feedback.acknowledge(None)
        self._log_app(
            match,
            "NOVA: Price check",
            f"looked up {words}",
            transcript=transcript,
            recognized_ms=recognized_ms,
        )
        self.on_state(IDLE)
        return Decision(EXECUTE, match, note="price check")

    def _log_app(self, match, label: str, outcome: str, *, ok: bool = True, **info) -> None:
        t = info.get("transcript")
        self.activity.add(
            LogEntry(
                time.strftime("%H:%M:%S"),
                match.transcript,
                label,
                match.score,
                "-",
                None,
                outcome,
                kind="app",
                clip_s=getattr(t, "duration_s", None),
                decode_ms=getattr(t, "decode_ms", None),
                recognized_ms=info.get("recognized_ms"),
                ok=ok,
                accepted=True,
            )
        )

    def _joined(self, text: str, whole: MatchResult, *, strict: bool) -> Decision | None:
        """Two or three commands said with the joining word between them, each matched on
        its own. Only when every part is a clear match that can run, none waits for
        "confirm", and the whole phrase isn't a better match on its own (so a phrase like
        "decoys and flares" still runs the one command it belongs to)."""
        parts = split_joined(text, self.combine_word)
        if not 2 <= len(parts) <= MAX_JOINED:
            return None
        matches = [self.matcher.match(p) for p in parts]
        floor = OPEN_MIC_MIN_SCORE if strict else 0.0
        for m in matches:
            if not m.accepted or m.score < floor or (m.command_id or "").startswith(APP):
                return None
        if whole.accepted and whole.score >= min(m.score for m in matches):
            return None
        modes = self.index.activation_modes
        decisions = [
            decide(m, self.commands, self.actions, modes, self.timing, self.game) for m in matches
        ]
        if any(d.kind != EXECUTE or self.needs_confirm(d) for d in decisions):
            return None
        first, *rest = decisions
        first.then = rest
        return first

    def _executor_loop(self) -> None:
        from dudecmd.system import raise_current_thread_priority

        raise_current_thread_priority()
        while not self._stop.is_set():
            job = self._exec_q.get()
            if job is None:
                return
            if self.concurrent:
                # Claimed now, so _submit counts it while its thread starts.
                owner = self._claim(job)
                threading.Thread(
                    target=self.run_job, args=(job, owner), name="run", daemon=True
                ).start()
            else:
                self.run_job(job)

    def _claim(self, job: Job) -> int:
        with self._run_lock:
            self._next_owner += 1
            owner = self._next_owner
            self._running[owner] = (job, threading.Event())
        return owner

    def run_job(self, job: Job, owner: int | None = None) -> None:
        """Run a command, or each of a joined command's parts in turn. If one doesn't run
        (aborted, game lost focus), the rest are dropped."""
        if owner is None:
            owner = self._claim(job)
        abort = self._running[owner][1]
        try:
            for d in [job.decision, *job.decision.then]:
                if not self._run_decision(job, d, owner, abort):
                    break
        except Exception as exc:  # say so, so it doesn't look like it's still working
            log.exception("Running a command failed")
            self._log(
                d,
                None,
                f"skipped: {exc}",
                transcript=job.transcript,
                recognized_ms=job.recognized_ms,
                ok=False,
            )
        finally:
            with self._run_lock:
                self._running.pop(owner, None)
                idle = not self._running
            self.arbiter.give_back_all(owner)
        if idle:
            self.on_state(IDLE)

    def _run_decision(self, job: Job, d: Decision, owner: int, abort: threading.Event) -> bool:
        dry = self.dry_run or getattr(self.sender, "dry", False)
        sender = NullSender() if self.dry_run else self.sender
        guard = None if self.dry_run else self.guard
        stamping = _StampingSender(sender, job.t_release)
        keys = ArbitratedSender(stamping, self.arbiter, owner, abort)
        if self.timer_ctx is not None:
            with self.timer_ctx():
                result = self._press(d, keys, guard, abort, owner, dry)
        else:
            result = self._press(d, keys, guard, abort, owner, dry)
        latency = (stamping.first - job.t_release) * 1000 if stamping.first else None
        if latency is not None:
            self.last_latency_ms = latency
        verb = "would have sent" if dry else "sent"
        if result.ok:
            if not dry and job.counts:
                (d.sequence.sequence if d.sequence is not None else d.command).uses += 1
                self.commands_dirty = True
            if d.sequence is not None:
                outcome = f"{verb} sequence: {result.summary()}"
            elif result.via:
                outcome = f"{verb} {result.via}"
            else:
                outcome = f"{verb} {d.plan.family} ({d.plan.mode})"
            if d.note:
                outcome += f"; {d.note}"
        elif result.status == "aborted":
            outcome = f"aborted: {result.reason}"
            if d.sequence is not None and result.pressed:
                outcome += f" ({len(result.pressed)} action(s) already sent)"
        else:
            outcome = f"skipped: {result.reason}"
        if result.skipped_held:
            outcome += f"; not touched (held by you): {', '.join(result.skipped_held)}"
        self._log(
            d,
            latency,
            outcome,
            transcript=job.transcript,
            recognized_ms=job.recognized_ms,
            trace=stamping.trace,
            dry=dry,
            ok=result.ok,
        )
        return result.ok

    def queue_sequence(self, seq, source: str = "(Test button)", reply: bool = True) -> str | None:
        """Run a sequence through the executor, like a voice command: the editor's Test
        button, or a Stream Deck button (no reply: the button press is its own answer).
        Returns why it can't run, or None once it's queued."""
        from dudecmd.sequences.runner import plan_sequence

        sp = plan_sequence(seq, self.actions, self.index.activation_modes, self.timing, self.game)
        if sp.too_long:
            from dudecmd.store.commands import RUNTIME_LIMIT, duration_text

            return f"It takes {duration_text(sp.total_ms)}; the limit is {RUNTIME_LIMIT}."
        if sp.runnable_actions == 0:
            return "No step can be pressed (no keyboard or mouse binds)."
        match = MatchResult(source, "", True, seq.id, None, 100.0)
        job = Job(Decision(EXECUTE, match, sequence=sp), time.perf_counter(), counts=False)
        try:
            self._submit(job)
        except queue.Full:
            return BUSY
        if reply:
            self.feedback.acknowledge(seq.reply)
        return None

    def queue_action(
        self, action_id: str, command: Command | None = None, source: str = "(Stream Deck)"
    ) -> str | None:
        """Press one game action, the way its voice command would (same key and hold time
        when there is one). Returns why it can't, or None once it's queued."""
        action = self.actions.get(action_id)
        if action is None:
            return "That keybind isn't in the game's keybinds any more."
        bind = choose_bind(
            action, command.bind_choice if command else None, self.timing.prefer_device
        )
        plan = None
        hold_ms = command.hold_ms if command else None
        if bind is None:
            sticky = command is not None and command.sticky
            if self.game is None or not self.game.call(action_id, None, hold_ms, sticky):
                return "It has no keyboard or mouse bind in the game."
        else:
            try:
                plan = build_plan(bind, self.index.activation_modes, self.timing, hold_ms=hold_ms)
            except UnsupportedBind as exc:
                return str(exc)
        match = MatchResult(source, "", True, command.id if command else action_id, None, 100.0)
        note = "; ".join(plan.warnings) if plan else ""
        d = Decision(EXECUTE, match, command, action, plan, note=note)
        try:
            self._submit(Job(d, time.perf_counter(), counts=False))
        except queue.Full:
            return BUSY
        return None

    def _ask_game(
        self, action_id: str, plan, hold_ms, kept: bool, sender, guard, abort, dry: bool
    ) -> PlayResult | None:
        """Have the game do it, if it can. None: press the key."""
        from dudecmd.input.game_action import NO_WAY

        call = self.game.call(action_id, plan, hold_ms, kept) if self.game is not None else None
        result = None
        if call is not None:
            if dry:
                return PlayResult("ok", via=f"game action {call.name}")
            result = self.game.perform(call, guard, abort, has_key=plan is not None)
            if result is not None and result.ok:
                sender.inner.note(result.via)
        if result is None and plan is None:
            return PlayResult("refused", NO_WAY)
        return result

    def _press(self, d: Decision, sender: InputSender, guard, abort, owner: int, dry: bool = False):
        if d.sequence is not None:
            from dudecmd.sequences.runner import run_sequence

            name = d.sequence.sequence.name
            return run_sequence(
                d.sequence,
                sender,
                guard=guard,
                abort=abort,
                on_message=lambda step: self.on_message(step, name),
                finder=self.text_finder,
                game=lambda step, plan: self._ask_game(
                    step.action_id, plan, step.hold_ms, bool(step.held), sender, guard, abort, dry
                ),
            )
        cmd = d.command
        result = self._ask_game(
            d.action.id,
            d.plan,
            cmd.hold_ms if cmd else None,
            bool(cmd and cmd.sticky),
            sender,
            guard,
            abort,
            dry,
        )
        if result is not None:
            return result
        if d.command is not None and d.command.sticky and d.plan.family in ("hold", "continuous"):
            from dudecmd.input.player import press_and_keep

            result, keys = press_and_keep(d.plan, sender, guard=guard, abort=abort)
            if keys and not self.dry_run:  # let go later, through the real sender
                with self._held_lock:
                    self.held.extend(keys)
                self.arbiter.hand_over(owner, STICKY, [k.token for k in keys])
            return result
        return play(d.plan, sender, guard=guard, abort=abort)

    def command_label(self, command_id: str) -> str:
        seq = self.commands.sequence(command_id)
        if seq is not None:
            return f"Sequence: {seq.name}"
        cmd = self.commands.get(command_id)
        if cmd is None:
            return command_id
        action = self.actions.get(cmd.action_id)
        return action.label if action else cmd.action_id

    def _log(
        self,
        d: Decision,
        latency: float | None,
        outcome: str,
        *,
        kind: str | None = None,
        transcript=None,
        recognized_ms: float | None = None,
        trace: list | None = None,
        dry: bool = False,
        ok: bool = False,
    ) -> None:
        m = d.match
        label = d.label
        if d.kind == REJECT:
            label = "no match"
            if m.command_id:
                label += f" (best: {self.command_label(m.command_id)})"
        runner = "-"
        if m.runner_up_id:
            runner = f"{self.command_label(m.runner_up_id)} ({m.runner_up_score:.0f}% match)"
        self.activity.add(
            LogEntry(
                time.strftime("%H:%M:%S"),
                m.transcript,
                label,
                m.score,
                runner,
                latency,
                outcome,
                kind=kind or d.kind,
                clip_s=getattr(transcript, "duration_s", None),
                decode_ms=getattr(transcript, "decode_ms", None),
                recognized_ms=recognized_ms,
                trace=list(trace or []),
                dry=dry,
                ok=ok,
                command_id=m.command_id,
                runner_up_id=m.runner_up_id,
                runner_up_score=m.runner_up_score,
                accepted=m.accepted,
            )
        )
