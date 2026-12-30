"""Push-to-talk triggers: hold-to-talk on any number of keys and buttons.

All triggers behave the same: recording runs while any assigned trigger is held and
stops when the last held trigger is released. A second trigger pressed while one is
held does nothing extra.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field

from dudecmd.input.keymap import KIND_KEY, KIND_MOUSE_BUTTON, lookup
from dudecmd.triggers.joystick import JoyButton, is_joystick_text


@dataclass(frozen=True)
class Trigger:
    device: str  # keyboard | mouse | joystick
    input: str  # key token, "mouse4" or "button12"
    modifiers: tuple[str, ...] = ()
    joy: JoyButton | None = None

    @classmethod
    def parse(cls, text: str) -> Trigger:
        """ "lalt+v", "f10", "mouse4", "joy:<guid>:<n>:<button>:<name>" -> Trigger."""
        if is_joystick_text(text):
            j = JoyButton.parse(text)
            return cls("joystick", f"button{j.button}", (), j)
        *mods, key = [p.strip().lower() for p in text.split("+") if p.strip()]
        info = lookup(key)
        if info is None:
            raise ValueError(f"Unknown key or button '{key}'.")
        for m in mods:
            mi = lookup(m)
            if mi is None or mi.kind != KIND_KEY:
                raise ValueError(f"Unknown modifier '{m}'.")
        device = "mouse" if info.kind == KIND_MOUSE_BUTTON else "keyboard"
        if info.kind not in (KIND_KEY, KIND_MOUSE_BUTTON):
            raise ValueError("The mouse wheel can't be held; pick a key or button.")
        return cls(device, info.token, tuple(lookup(m).token for m in mods))

    def label(self) -> str:
        if self.joy is not None:
            return self.joy.label()
        return "+".join([*self.modifiers, self.input])

    @property
    def key_id(self) -> tuple:
        return self.joy.key_id if self.joy is not None else _key_id(self.input)


def _key_id(token: str) -> tuple:
    info = lookup(token)
    if info.kind == KIND_MOUSE_BUTTON:
        return ("mouse", info.button)
    return ("key", info.scan, info.extended)


@dataclass
class PushToTalkState:
    """Pure hold-to-talk logic, fed with physical input events."""

    triggers: list[Trigger]
    on_start: Callable[[], None]
    on_stop: Callable[[], None]
    held: set[tuple] = field(default_factory=set)  # physical keys/buttons down
    active: set[Trigger] = field(default_factory=set)

    def __post_init__(self) -> None:
        self._main = {}
        for t in self.triggers:
            self._main.setdefault(t.key_id, []).append(t)

    def event(self, key_id: tuple, down: bool) -> None:
        if down:
            already = key_id in self.held
            self.held.add(key_id)
            if already:
                return  # auto-repeat
            for t in self._main.get(key_id, []):
                if all(_key_id(m) in self.held for m in t.modifiers):
                    was_idle = not self.active
                    self.active.add(t)
                    if was_idle:
                        self.on_start()
        else:
            self.held.discard(key_id)
            ended = [t for t in self.active if t.key_id == key_id]
            if ended:
                for t in ended:
                    self.active.discard(t)
                if not self.active:
                    self.on_stop()

    @property
    def talking(self) -> bool:
        return bool(self.active)


class HotkeyState(PushToTalkState):
    """A hotkey: ``on_press`` runs once when any of its triggers goes down."""

    def __init__(self, triggers: list[Trigger], on_press: Callable[[], None]) -> None:
        super().__init__(triggers, on_press, lambda: None)


class TriggerRouter:
    """One input source feeding several states (push-to-talk, abort, mute).

    Sources call ``event``; the list of states can be swapped at any time.
    """

    def __init__(self, states: list | None = None) -> None:
        self.states = list(states or [])

    def event(self, key_id: tuple, down: bool) -> None:
        for st in self.states:
            st.event(key_id, down)

    def uses(self, key_id: tuple) -> bool:
        """Is this the main key of a push-to-talk key or hotkey (not a modifier)?"""
        return any(key_id in getattr(st, "_main", {}) for st in self.states)

    @property
    def talking(self) -> bool:
        return any(getattr(st, "talking", False) for st in self.states[:1])


def parse_triggers(texts, warn: Callable[[str], None] | None = None) -> list[Trigger]:
    out = []
    for text in texts or []:
        try:
            out.append(Trigger.parse(text))
        except ValueError as exc:
            if warn:
                warn(f"Trigger {text!r} skipped: {exc}")
    return out


class TriggerSource(ABC):
    """A source of trigger events: HookTriggerSource (keyboard and mouse, through
    system.input_hooks) or the joystick source."""

    @abstractmethod
    def start(self) -> None: ...

    @abstractmethod
    def stop(self) -> None: ...


class HookTriggerSource:
    """Push-to-talk and hotkeys from keyboard keys and mouse buttons.

    Fed by the system's input listener (system.input_hooks). Our own key presses are
    ignored, so a voice command can never trigger recording, and nothing is held back:
    the game still gets the key.
    """

    def __init__(self, state) -> None:
        from dudecmd import system

        self.state: PushToTalkState = state
        self.hooks = system.input_hooks(self._on_event)
        # Set by the service: True while a note of ours is being typed in and our window is
        # in front. Then our own keys work but don't also type (or flip Caps Lock).
        self.hold_back: Callable[[], bool] = lambda: False
        # Told about every key and button, NOVA's own presses included. It only looks:
        # nothing it does holds a key back. (Head tracking watches the recenter key.)
        self.observer: Callable[[object], None] | None = None

    def _on_event(self, e) -> bool:
        """Returns True to hold the key back from everything else (Windows only)."""
        if self.observer is not None:
            self.observer(e)
        if e.ours:
            return False
        if e.kind == "key":
            key = ("key", e.scan, e.extended)
            self.state.event(key, e.down)
            uses = getattr(self.state, "uses", None)
            return bool(uses and uses(key) and self.hold_back())
        elif e.kind == "mouse":
            self.state.event(("mouse", e.button), e.down)
        return False

    def start(self) -> None:
        self.hooks.start()

    def stop(self) -> None:
        self.hooks.stop()
