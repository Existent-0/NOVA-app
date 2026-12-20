"""commands.json: voice commands (phrase -> action) and sequences (phrase -> steps).

Commands reference action ids ("spaceship_general/v_toggle_landing_system"), never keys,
so a shared set works with each player's own binds.
"""

from __future__ import annotations

import itertools
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from dudecmd.store.files import data_root, read_json, user_files_root, write_json


@dataclass
class Command:
    id: str
    action_id: str
    phrases: list[str]
    enabled: bool = True
    bind_choice: str | None = None  # "keyboard:lalt+n"; default: first usable bind
    hold_ms: int | None = None
    toggle_override: bool | None = None  # no longer set; kept so older files still load
    uses: int = 0  # recognitions so far; most-used phrases go first in the prompt
    reply: str | None = None  # None: the voice pack's line; "silent"; or a .wav file path
    # Hold actions only: keep the key down until you say "release".
    sticky: bool = False
    # Per-phrase matching: {"phrase": "strict" | "relaxed"}; anything else is normal.
    phrase_modes: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_json(cls, d) -> Command | None:
        """One command from a file, or None if it's damaged. Wrong types (hand-edited or
        broken files) fall back to the defaults instead of failing to load the set."""
        if not isinstance(d, dict) or not d.get("id") or not d.get("action_id"):
            return None
        raw = d.get("phrases")
        if isinstance(raw, str):  # one phrase written on its own
            raw = [raw]
        phrases = (
            [p for p in raw if isinstance(p, str) and p.strip()] if isinstance(raw, list) else []
        )
        hold = d.get("hold_ms")
        choice = d.get("bind_choice")
        reply = d.get("reply")
        override = d.get("toggle_override")
        return cls(
            str(d["id"]),
            str(d["action_id"]),
            phrases,
            bool(d.get("enabled", True)),
            choice if isinstance(choice, str) and choice else None,
            _ms(hold) if hold is not None else None,
            override if isinstance(override, bool) else None,
            _count(d.get("uses")),
            reply if isinstance(reply, str) and reply else None,
            bool(d.get("sticky", False)),
            _modes(d.get("phrase_modes")),
        )

    def to_json(self) -> dict:
        d = asdict(self)
        skip = {"uses": 0, "sticky": False, "phrase_modes": {}}
        return {k: v for k, v in d.items() if v is not None and not (k in skip and v == skip[k])}


# -- sequences ------------------------------------------------------------------------------
# A sequence is a short procedure ("attack mode": weapons, engines and shields to max).
# It runs exactly once per recognized phrase. There is deliberately no loop, repeat count,
# timer or "run another sequence" step, and the limits below are enforced on load.
# (Add Sequence in the editor copies another sequence's steps in; nothing links to it.)

ACTION_STEP = "action"
# An action step with this id presses its key as it is, with no Star Citizen keybind
# behind it (Enter in a menu, a number key). Its bind_choice holds the key.
GENERIC = "generic"
WAIT_STEP = "wait"
MESSAGE_STEP = "message"  # shows a line on the overlay; presses nothing
# Mouse steps go to fixed points on the screen, marked by the player when they make the
# step.
CLICK_STEP = "click"  # a left click at (x, y)
SLIDE_STEP = "slide"  # left button down at (x, y), along X then Y to (x2, y2), up
MOUSE_STEPS = (CLICK_STEP, SLIDE_STEP)
# Text steps read the game window (Optical Character Recognition, which the player turns
# on): one finds a piece of text and clicks it, the other waits until text shows up. Both
# look for up to wait_ms and stop the sequence if the text never shows.
CLICK_TEXT_STEP = "click_text"
WAIT_TEXT_STEP = "wait_text"
TEXT_STEPS = (CLICK_TEXT_STEP, WAIT_TEXT_STEP)
MAX_TEXT_LEN = 60
MAX_CAPTION_LEN = 40  # a mouse step's caption, like "Restock"
TEXT_WAIT_MS = 5_000  # how long a new text step looks
MAX_TEXT_WAIT_MS = 30_000
# Types its text into whatever has the keyboard (a text box clicked just before, say),
# one key after another. Needs no screen reading.
TYPE_STEP = "type_text"
MAX_TYPE_LEN = 120
# An action step can also press its key and keep it down while the next steps run, then a
# later step lets go: holding F to interact while clicking, say.
HOLD_DOWN, LET_GO = "down", "up"
MIN_MOUSE_GAP_MS = 150  # the shortest wait after a mouse step
SCREEN_LIMIT = 32_000  # pixels either way: room for any row of monitors
MAX_MESSAGE_LEN = 80
MAIN_OVERLAY, OWN_OVERLAY = "main", "own"
# The icons a message can carry: emoji, so they draw in color on any desktop.
MESSAGE_ICONS = {
    "": "No Icon",
    "⚠️": "Warning",
    "✅": "Done",
    "ℹ️": "Info",
    "🎯": "Target",
    "🚀": "Missile",
    "🛡️": "Shield",
    "⚡": "Power",
    "🔥": "Heat",
    "❄️": "Cooling",
    "⛽": "Fuel",
    "🔧": "Repair",
    "📦": "Cargo",
    "⏱️": "Timer",
}
MAX_STEPS = 50  # waits included
MAX_ACTIONS = 50  # action steps per sequence
MAX_RUNTIME_MS = 15 * 60_000  # a whole Sequence, waits included
MAX_HOLD_MS = 30_000  # one step can hold its key this long, e.g. moving forward
DEFAULT_DELAY_MS = 150


def duration_text(ms: float) -> str:
    """How long something takes, for people: "12.5 s", "4 min 10 s", "15 minutes"."""
    s = ms / 1000
    if s < 60:
        return f"{s:.1f} s"
    whole = round(s)
    minutes, secs = divmod(whole, 60)
    if secs == 0:
        return f"{minutes} minute{'' if minutes == 1 else 's'}"
    return f"{minutes} min {secs} s"


RUNTIME_LIMIT = duration_text(MAX_RUNTIME_MS)  # "15 minutes"


def _ms(v, default: int = 0) -> int:
    try:
        return max(0, min(MAX_RUNTIME_MS, int(v)))
    except (TypeError, ValueError):
        return default


def _count(v) -> int:
    try:
        return max(0, int(v))
    except (TypeError, ValueError):
        return 0


def _px(v) -> int:
    try:
        return max(-SCREEN_LIMIT, min(SCREEN_LIMIT, int(v)))
    except (TypeError, ValueError):
        return 0


def clean_caption(text) -> str:
    """A mouse step's caption: one line, trimmed to MAX_CAPTION_LEN."""
    return " ".join(str(text or "").split())[:MAX_CAPTION_LEN]


@dataclass
class SequenceStep:
    # action | wait | message | click | slide | click_text | wait_text | type_text
    type: str = ACTION_STEP
    action_id: str | None = None
    bind_choice: str | None = None
    # None: the game's own timing. Set: hold the key this long (up to MAX_HOLD_MS); a hold
    # action is never held shorter than the game needs.
    hold_ms: int | None = None
    delay_after_ms: int = DEFAULT_DELAY_MS
    wait_ms: int = 0
    enabled: bool = True
    # Message steps: the text, an icon from MESSAGE_ICONS, a color ("" = the overlay's
    # own) and which overlay shows it.
    message: str = ""
    icon: str = ""
    color: str = ""
    overlay: str = MAIN_OVERLAY
    # Action steps: "" presses and lets go; HOLD_DOWN keeps the key down for the steps
    # after it; LET_GO lets go of a key an earlier HOLD_DOWN step kept down.
    held: str = ""
    # Mouse steps: screen pixels. A click uses (x, y); a slide goes from (x, y) to (x2, y2).
    x: int = 0
    y: int = 0
    x2: int = 0
    y2: int = 0
    # Text steps: the text to look for (how long to look is wait_ms). Type Text: the text
    # to type.
    text: str = ""
    # Mouse steps: a short name for what's there, like "Restock". Only shown in the editor,
    # never used to find the spot. Filled in from the text under a click when recorded.
    caption: str = ""

    @property
    def uses_mouse(self) -> bool:
        """It clicks (shown in the editor's count of mouse steps)."""
        return self.type in (*MOUSE_STEPS, CLICK_TEXT_STEP)

    def to_json(self) -> dict:
        if self.type == WAIT_STEP:
            d = {"type": WAIT_STEP, "wait_ms": self.wait_ms}
        elif self.type in MOUSE_STEPS:
            d = {"type": self.type, "x": self.x, "y": self.y}
            if self.type == SLIDE_STEP:
                d.update(x2=self.x2, y2=self.y2)
            if self.caption:
                d["caption"] = self.caption
            d["delay_after_ms"] = self.delay_after_ms
        elif self.type in TEXT_STEPS:
            d = {"type": self.type, "text": self.text, "wait_ms": self.wait_ms}
            d["delay_after_ms"] = self.delay_after_ms
        elif self.type == TYPE_STEP:
            d = {"type": TYPE_STEP, "text": self.text, "delay_after_ms": self.delay_after_ms}
        elif self.type == MESSAGE_STEP:
            d = {"type": MESSAGE_STEP, "message": self.message}
            if self.icon:
                d["icon"] = self.icon
            if self.color:
                d["color"] = self.color
            if self.overlay != MAIN_OVERLAY:
                d["overlay"] = self.overlay
        else:
            d = {"type": ACTION_STEP, "action_id": self.action_id}
            if self.bind_choice:
                d["bind_choice"] = self.bind_choice
            if self.hold_ms is not None:
                d["hold_ms"] = self.hold_ms
            if self.held:
                d["held"] = self.held
            d["delay_after_ms"] = self.delay_after_ms
        if not self.enabled:
            d["enabled"] = False
        return d

    @classmethod
    def from_json(cls, d) -> SequenceStep | None:
        """None for anything that isn't a plain action or wait step."""
        if not isinstance(d, dict):
            return None
        enabled = bool(d.get("enabled", True))
        if d.get("type") == WAIT_STEP:
            return cls(WAIT_STEP, wait_ms=_ms(d.get("wait_ms")), enabled=enabled)
        if d.get("type") in MOUSE_STEPS:
            kind = d["type"]
            return cls(
                kind,
                delay_after_ms=max(
                    MIN_MOUSE_GAP_MS,
                    _ms(d.get("delay_after_ms", DEFAULT_DELAY_MS), DEFAULT_DELAY_MS),
                ),
                enabled=enabled,
                x=_px(d.get("x")),
                y=_px(d.get("y")),
                x2=_px(d.get("x2")) if kind == SLIDE_STEP else 0,
                y2=_px(d.get("y2")) if kind == SLIDE_STEP else 0,
                caption=clean_caption(d.get("caption")),
            )
        if d.get("type") in TEXT_STEPS:
            wait = _ms(d.get("wait_ms", TEXT_WAIT_MS), TEXT_WAIT_MS)
            return cls(
                d["type"],
                wait_ms=max(500, min(MAX_TEXT_WAIT_MS, wait)),
                delay_after_ms=_ms(d.get("delay_after_ms", DEFAULT_DELAY_MS), DEFAULT_DELAY_MS),
                enabled=enabled,
                text=" ".join(str(d.get("text") or "").split())[:MAX_TEXT_LEN],
            )
        if d.get("type") == TYPE_STEP:
            return cls(
                TYPE_STEP,
                delay_after_ms=_ms(d.get("delay_after_ms", DEFAULT_DELAY_MS), DEFAULT_DELAY_MS),
                enabled=enabled,
                text=" ".join(str(d.get("text") or "").splitlines())[:MAX_TYPE_LEN],
            )
        if d.get("type") == MESSAGE_STEP:
            color = str(d.get("color") or "")
            return cls(
                MESSAGE_STEP,
                enabled=enabled,
                message=str(d.get("message") or "")[:MAX_MESSAGE_LEN],
                icon=d.get("icon") if d.get("icon") in MESSAGE_ICONS else "",
                color=color if re.fullmatch(r"#[0-9A-Fa-f]{6}", color) else "",
                overlay=OWN_OVERLAY if d.get("overlay") == OWN_OVERLAY else MAIN_OVERLAY,
            )
        if d.get("type") == ACTION_STEP and d.get("action_id"):
            hold = d.get("hold_ms")
            return cls(
                ACTION_STEP,
                str(d["action_id"]),
                d.get("bind_choice") or None,
                min(_ms(hold), MAX_HOLD_MS) if hold is not None else None,
                _ms(d.get("delay_after_ms", DEFAULT_DELAY_MS), DEFAULT_DELAY_MS),
                enabled=enabled,
                held=d.get("held") if d.get("held") in (HOLD_DOWN, LET_GO) else "",
            )
        return None


@dataclass
class Sequence:
    id: str
    name: str
    phrases: list[str] = field(default_factory=list)
    steps: list[SequenceStep] = field(default_factory=list)
    enabled: bool = True
    uses: int = 0
    reply: str | None = None  # as Command.reply
    phrase_modes: dict[str, str] = field(default_factory=dict)  # as Command.phrase_modes
    group: str = ""  # the group it's sorted into on the Sequences page ("": none)

    @property
    def action_count(self) -> int:
        return sum(1 for s in self.steps if s.type == ACTION_STEP)

    @property
    def mouse_count(self) -> int:
        return sum(1 for s in self.steps if s.uses_mouse)

    def to_json(self) -> dict:
        d = {
            "id": self.id,
            "name": self.name,
            "phrases": list(self.phrases),
            "steps": [s.to_json() for s in self.steps],
            "enabled": self.enabled,
        }
        if self.uses:
            d["uses"] = self.uses
        if self.reply:
            d["reply"] = self.reply
        if self.phrase_modes:
            d["phrase_modes"] = dict(self.phrase_modes)
        if self.group:
            d["group"] = self.group
        return d

    @classmethod
    def from_json(cls, d) -> Sequence | None:
        if not isinstance(d, dict) or not d.get("id"):
            return None
        steps, actions = [], 0
        raw = d.get("steps")
        for st in map(SequenceStep.from_json, raw if isinstance(raw, list) else []):
            if st is None:
                continue
            if st.type == ACTION_STEP:
                if actions >= MAX_ACTIONS:
                    continue
                actions += 1
            steps.append(st)
        return cls(
            str(d["id"]),
            str(d.get("name") or "Sequence"),
            [str(p) for p in d.get("phrases") or [] if isinstance(p, str) and p.strip()]
            if isinstance(d.get("phrases"), list)
            else [],
            steps[:MAX_STEPS],
            bool(d.get("enabled", True)),
            _count(d.get("uses")),
            str(d["reply"]) if d.get("reply") else None,
            _modes(d.get("phrase_modes")),
            group_name(d.get("group")),
        )


MAX_GROUP_NAME = 40


def group_name(raw) -> str:
    """A group name as typed: trimmed, on one line, not too long. "" for none."""
    if not isinstance(raw, str):
        return ""
    return " ".join(raw.split())[:MAX_GROUP_NAME]


PHRASE_MODES = ("strict", "relaxed")


def _modes(raw) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    return {str(p): m for p, m in raw.items() if m in PHRASE_MODES}


def _title_name(name: str) -> str:
    """The old default set name was "My commands"; show it in Title Case."""
    return "My Commands" if name == "My commands" else name


SPECIFIC = "specific"  # start empty, add actions one by one
STANDARD = "standard"  # every action you have a bind for (the default)
TOTAL = "total"  # every action in the game, bound or not
MODES = (SPECIFIC, STANDARD, TOTAL)


@dataclass
class CommandSet:
    commands: list[Command] = field(default_factory=list)
    sequences: list[Sequence] = field(default_factory=list)
    name: str = "My Commands"
    mode: str = STANDARD
    # The groups (folders) on the Sequences page, in order. Each sequence names its own
    # (or none).
    sequence_groups: list[str] = field(default_factory=list)
    # The top level of the Sequences list, in order: folders ("g:" + name) and sequences in
    # no folder ("s:" + id), so a folder can sit anywhere among them. See top_level().
    sequence_layout: list[str] = field(default_factory=list)

    def for_action(self, action_id: str) -> Command | None:
        return next((c for c in self.commands if c.action_id == action_id), None)

    def add(self, action_id: str, phrases: list[str] | None = None) -> Command:
        cmd = self.for_action(action_id)
        if cmd is None:
            cmd = Command(self.new_id(), action_id, list(phrases or []))
            self.commands.append(cmd)
        return cmd

    def remove(self, command_id: str) -> None:
        self.commands = [c for c in self.commands if c.id != command_id]

    def get(self, command_id: str) -> Command | None:
        return next((c for c in self.commands if c.id == command_id), None)

    def sequence(self, sequence_id: str) -> Sequence | None:
        return next((s for s in self.sequences if s.id == sequence_id), None)

    def add_sequence(self, name: str = "New sequence") -> Sequence:
        used = {s.id for s in self.sequences}
        n = len(self.sequences) + 1
        while f"s_{n:02d}" in used:
            n += 1
        seq = Sequence(f"s_{n:02d}", name)
        self.sequences.append(seq)
        return seq

    def remove_sequence(self, sequence_id: str) -> None:
        self.sequences = [s for s in self.sequences if s.id != sequence_id]

    # -- sequence groups --
    def find_group(self, name: str) -> str | None:
        """The group called `name`, any capitals, as it's spelled in the list."""
        key = group_name(name).casefold()
        return next((g for g in self.sequence_groups if g.casefold() == key), None)

    def ensure_group(self, name: str) -> str:
        """The group called `name`, made at the bottom if there isn't one. "" stays ""."""
        name = group_name(name)
        if not name:
            return ""
        found = self.find_group(name)
        if found is None:
            self.sequence_groups.append(name)
            found = name
        return found

    def new_group(self, name: str = "New Folder") -> str:
        """A new, empty group at the bottom, with a name no other group has."""
        base, n = group_name(name) or "New Folder", 2
        name = base
        while self.find_group(name) is not None:
            name = f"{base} {n}"
            n += 1
        self.sequence_groups.append(name)
        return name

    def top_level(self) -> list[tuple[str, str]]:
        """The Sequences list's top level, in order: ("g", folder name) and ("s", id of a
        sequence in no folder). Anything sequence_layout doesn't place yet keeps its place
        among the others: a sequence goes just after the loose sequence before it in
        `sequences` (or first), a folder at the bottom. A file from before folders could
        sit anywhere has every loose sequence above the folders, as it always showed."""
        loose = [s.id for s in self.sequences if not s.group]
        known = {("g", g) for g in self.sequence_groups} | {("s", i) for i in loose}
        out: list[tuple[str, str]] = []
        for token in self.sequence_layout:
            kind, _, key = token.partition(":")
            entry = (kind, key)
            if entry in known and entry not in out:
                out.append(entry)
        placed = {key for kind, key in out if kind == "s"}
        before = -1  # where the loose sequence before this one is
        for sid in loose:
            if sid in placed:
                before = out.index(("s", sid))
                continue
            before += 1
            out.insert(before, ("s", sid))
        out += [("g", g) for g in self.sequence_groups if ("g", g) not in out]
        return out

    def set_layout(self, entries: list[tuple[str, str]]) -> None:
        """Keep the top-level order (see top_level), and the folders in that order."""
        self.sequence_layout = [f"{kind}:{key}" for kind, key in entries]
        order = [key for kind, key in entries if kind == "g" and key in self.sequence_groups]
        self.sequence_groups = order + [g for g in self.sequence_groups if g not in order]

    def rename_group(self, old: str, new: str) -> bool:
        """Rename a group and move its sequences with it. False if the new name is empty
        or another group already has it."""
        new = group_name(new)
        if old not in self.sequence_groups or not new:
            return False
        other = self.find_group(new)
        if other is not None and other != old:
            return False
        self.sequence_groups[self.sequence_groups.index(old)] = new
        self.sequence_layout = [f"g:{new}" if t == f"g:{old}" else t for t in self.sequence_layout]
        for s in self.sequences:
            if s.group == old:
                s.group = new
        return True

    def remove_group(self, name: str) -> None:
        """Delete a group. Its sequences are kept, no longer in any group, where the folder
        was."""
        entries = self.top_level()
        members = [("s", s.id) for s in self.sequences if s.group == name]
        if ("g", name) in entries:
            at = entries.index(("g", name))
            entries[at : at + 1] = members
        self.sequence_groups = [g for g in self.sequence_groups if g != name]
        for s in self.sequences:
            if s.group == name:
                s.group = ""
        self.set_layout(entries)

    def grouped_sequences(self) -> list[Sequence]:
        """The sequences in the order the list shows them: the top level in order (see
        top_level), each folder's sequences where the folder is."""
        by_id = {s.id: s for s in self.sequences}
        out: list[Sequence] = []
        for kind, key in self.top_level():
            if kind == "s":
                out.append(by_id[key])
            else:
                out += [s for s in self.sequences if s.group == key]
        return out

    def _voiced(self) -> list:
        return [*self.commands, *self.sequences]

    def phrases(self) -> dict[str, list[str]]:
        """Enabled commands' and sequences' phrases, keyed by id (what the matcher needs)."""
        return {c.id: list(c.phrases) for c in self._voiced() if c.enabled and c.phrases}

    def all_phrases(self) -> dict[str, list[str]]:
        """Every phrase, enabled or not, for the conflict check."""
        return {c.id: list(c.phrases) for c in self._voiced() if c.phrases}

    def phrase_modes(self) -> dict[str, dict[str, str]]:
        """Per-phrase strict/relaxed settings, keyed by id, for the matcher."""
        return {
            c.id: {p: m for p, m in c.phrase_modes.items() if p in c.phrases}
            for c in self._voiced()
            if c.enabled and c.phrase_modes
        }

    def phrases_by_use(self) -> list[str]:
        ranked = sorted((c for c in self._voiced() if c.enabled), key=lambda c: -c.uses)
        return list(itertools.chain.from_iterable(c.phrases for c in ranked))

    def new_id(self) -> str:
        used = {c.id for c in self.commands}
        n = len(self.commands) + 1
        while f"c_{n:02d}" in used:
            n += 1
        return f"c_{n:02d}"

    def to_json(self) -> dict:
        return {
            "schema": 1,
            "name": self.name,
            "mode": self.mode,
            "commands": [c.to_json() for c in self.commands],
            "sequences": [s.to_json() for s in self.sequences],
            **({"sequence_groups": list(self.sequence_groups)} if self.sequence_groups else {}),
            **(
                {"sequence_layout": [f"{k}:{v}" for k, v in self.top_level()]}
                if self.sequence_groups
                else {}
            ),
        }

    @classmethod
    def from_json(cls, data: dict | None) -> CommandSet:
        data = data if isinstance(data, dict) else {}

        def items(raw) -> list:
            return raw if isinstance(raw, list) else []

        commands, seen = [], set()
        for c in map(Command.from_json, items(data.get("commands"))):
            if c is not None and c.id not in seen:  # a repeated id would confuse matching
                seen.add(c.id)
                commands.append(c)
        mode = data.get("mode") if data.get("mode") in MODES else STANDARD
        # Older files called them "macros".
        raw = items(data.get("sequences", data.get("macros")))
        sequences = []
        for sq in map(Sequence.from_json, raw):
            if sq is not None and sq.id not in seen:
                seen.add(sq.id)
                sequences.append(sq)
        cs = cls(
            commands,
            sequences,
            _title_name(str(data.get("name") or "My Commands")),
            mode,
        )
        for g in items(data.get("sequence_groups")):
            cs.ensure_group(g)
        for s in sequences:  # a group only a sequence names is added at the bottom
            s.group = cs.ensure_group(s.group)
        cs.sequence_layout = [str(t) for t in items(data.get("sequence_layout"))]
        return cs


DEFAULT_SET_NAME = "My commands.json"


def commands_path() -> Path:
    """The default command set (used until the user saves or loads another)."""
    if os.environ.get("DUDECMD_HOME"):
        return data_root() / "commands.json"
    return user_files_root() / DEFAULT_SET_NAME


def migrate_user_files(config: dict) -> list[str]:
    """Copy command sets from the old place (%APPDATA%\\NOVA) into Documents.

    Copies, never moves: the old files stay as they were. Returns what was copied.
    """
    if os.environ.get("DUDECMD_HOME"):
        return []
    import shutil

    old_root = data_root()
    new_root = user_files_root()
    copied: list[str] = []
    moves: dict[Path, Path] = {}
    old_default = old_root / "commands.json"
    data = read_json(old_default) if old_default.is_file() else None
    if data and (data.get("commands") or data.get("sequences") or data.get("macros")):
        moves[old_default] = new_root / DEFAULT_SET_NAME
    old_sets = old_root / "sets"
    if old_sets.is_dir():
        for f in old_sets.glob("*.json"):
            name = f.name.replace(".dudecmd.json", ".json")
            moves[f] = new_root / name
    for src, dst in moves.items():
        if dst.exists():
            continue
        new_root.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied.append(dst.name)
    chosen = config.get("command_set")
    if chosen and Path(chosen) in moves:
        config["command_set"] = str(moves[Path(chosen)])
    return copied


def is_command_set(path: Path) -> bool:
    """The file holds a command set (or an empty one we wrote): a JSON object with commands
    or sequences in it. Anything else must not be opened, or saving would overwrite it."""
    data = read_json(Path(path))
    from dudecmd.store.share import OLD_FORMATS

    if not isinstance(data, dict) or data.get("format") in OLD_FORMATS:
        return False  # (a shared sequences file: that's Import, on the Sequences page)
    return any(k in data for k in ("commands", "sequences", "macros"))


def load_commands(path: Path | None = None) -> CommandSet:
    return CommandSet.from_json(read_json(path or commands_path()))


def save_commands(cs: CommandSet, path: Path | None = None) -> None:
    write_json(path or commands_path(), cs.to_json())


def active_set_path(config: dict) -> Path:
    """The command-set file the user has open (Save As / Open can switch it)."""
    chosen = config.get("command_set")
    return Path(chosen) if chosen else commands_path()
