"""Keybind Builder (spec Epic B): the answers, and the keybinds they make. No Qt here.

The pages only gather answers (kept in config["builder"], so a closed builder reopens where
it left off). `plan()` turns them into the list the review page shows, and only the review
page's Apply writes anything, through the bind session.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field

from dudecmd.binds.combo import MOD_ORDER, Combo
from dudecmd.binds.session import BindSession
from dudecmd.binds.situations import Choice, Situation, Situations
from dudecmd.binds.suggest import CANDIDATE_KEYS, HANDS, VOICE, all_layers
from dudecmd.binds.writer import Change
from dudecmd.importer.display import key_name
from dudecmd.importer.model import KEYBOARD, MOUSE, Action, Bind

# What are you building?
FRESH = "fresh"  # start from the game's defaults
TOTAL = "total"  # the game's defaults, and every other way the game offers (choices)
IMPROVE = "improve"  # keep what you have, fill the gaps
VOICE_SET = "voice"  # a set only voice and the Macro Pad press
GROUP = "group"  # a whole group (emotes) on one layer
IMPORT = "import"  # take situations from a layout file
BASE = "base"  # your keybinds (as they are, or a layout file's), then add to them
BLANK = "blank"  # nothing bound: press a key for whatever you want

KBM = "kbm"
STICK_SETUPS = ("hotas", "hosas", "hosam", "hotam")
# The sticks each setup asks the player to press a button on: (role, what to do).
STICK_ROLES = {
    "hotas": (
        ("stick", "Press any button on your stick."),
        ("throttle", "Press any button on your throttle."),
    ),
    "hosas": (
        ("left", "Squeeze the trigger on your left stick."),
        ("right", "Squeeze the trigger on your right stick."),
    ),
    "hosam": (("stick", "Press any button on your stick."),),
    "hotam": (("throttle", "Press any button on your throttle."),),
}
ROLE_NAMES = {
    "stick": "Stick",
    "throttle": "Throttle",
    "left": "Left stick",
    "right": "Right stick",
}

# Keyboard and sticks are kept apart: a run changes only its own kind of bind.
KBM_DEVICES = ("keyboard", "mouse")
STICK_DEVICES = ("joystick",)
# The game ships one stick's defaults (its stick 1): they go on your main stick.
MAIN_ROLES = ("stick", "right", "throttle", "left")

# Each essential
KEEP = "keep"
DEFAULT = "default"
SUGGESTED = "suggested"
OWN = "own"
PRESSED = "stick"  # a stick button or hat the player pressed

# Toggle or separate on and off (or a hold)
TOGGLE = "toggle"
SEPARATE = "separate"
BOTH = "both"
HOLD = "hold"
DEFAULTS = (FRESH, TOTAL)  # goals that start from the game's own keys
# The three ways to start: each goes through every action the game binds by default
# (the walk), with a toggle, separate keys, or both on every row that offers them.
WALKS = (TOTAL, BLANK, BASE)
LOADED = (BLANK, BASE)  # the pages work on a copy: emptied, or with a file loaded

# Everything else in a situation
SUGGEST_REST = "suggest"
LEAVE = "leave"


@dataclass
class Answers:
    goal: str | None = None
    setup: str | None = None
    situations: list[str] = field(default_factory=list)
    picks: dict[str, dict] = field(default_factory=dict)  # action id -> {"how", "combo"}
    choices: dict[str, str] = field(default_factory=dict)  # choice toggle id -> answer
    rest: dict[str, str] = field(default_factory=dict)  # situation id -> answer
    page: str = ""
    group: str | None = None  # GROUP: a group id
    layer: str | None = None  # GROUP: its modifiers, "rctrl+ralt"
    layout: str | None = None  # IMPORT: the file
    take: list[str] = field(default_factory=list)  # IMPORT: situation ids to take
    devices: dict[str, int] = field(default_factory=dict)  # IMPORT: file js -> mine, 0 skips
    sticks: dict[str, int] = field(default_factory=dict)  # role ("left") -> the game's js
    modifier: int = 0  # Gremlin's Modifier adds this to a button's number; 0: none

    @classmethod
    def from_config(cls, config: dict) -> Answers:
        d = config.get("builder") or {}
        return cls(
            d.get("goal"),
            d.get("setup"),
            [s for s in d.get("situations", []) if isinstance(s, str)],
            {k: v for k, v in (d.get("picks") or {}).items() if isinstance(v, dict)},
            dict(d.get("choices") or {}),
            dict(d.get("rest") or {}),
            d.get("page", ""),
            d.get("group"),
            d.get("layer"),
            d.get("layout"),
            [t for t in d.get("take", []) if isinstance(t, str)],
            {str(k): int(v) for k, v in (d.get("devices") or {}).items()},
            {str(k): int(v) for k, v in (d.get("sticks") or {}).items()},
            int(d.get("modifier") or 0),
        )

    def to_config(self, config: dict) -> None:
        config["builder"] = {
            "goal": self.goal,
            "setup": self.setup,
            "situations": list(self.situations),
            "picks": dict(self.picks),
            "choices": dict(self.choices),
            "rest": dict(self.rest),
            "page": self.page,
            "group": self.group,
            "layer": self.layer,
            "layout": self.layout,
            "take": list(self.take),
            "devices": dict(self.devices),
            "sticks": dict(self.sticks),
            "modifier": self.modifier,
        }

    def empty(self) -> bool:
        return self.goal is None

    def pick(self, aid: str) -> tuple[str | None, Combo | None]:
        p = self.picks.get(aid) or {}
        combo = p.get("combo")
        return p.get("how"), (Combo.parse(combo) if combo else None)

    def set_pick(self, aid: str, how: str, combo: Combo | None = None) -> None:
        p = self.picks.setdefault(aid, {})
        p.update(how=how, combo=combo.game_text() if combo else None)

    def set_press(self, aid: str, instance: int, token: str, *, default: bool = False) -> None:
        """A stick input for this action ("" clears that stick's slot). `default`: the
        game's own, put there by The Game's Defaults rather than pressed."""
        self.picks.setdefault(aid, {})
        self.picks[aid]["stick"] = {"instance": int(instance), "input": token}
        if default:
            self.picks[aid]["stick"]["default"] = True

    def set_axis(
        self, aid: str, instance: int, token: str, invert: bool, *, default: bool = False
    ) -> None:
        """An axis for this action, and whether the game should read it inverted."""
        self.picks.setdefault(aid, {})
        self.picks[aid]["axis"] = {"instance": int(instance), "input": token, "invert": invert}
        if default:
            self.picks[aid]["axis"]["default"] = True

    def forget_defaults(self) -> None:
        """Drop the stick inputs The Game's Defaults put in, keeping what was pressed."""
        for p in self.picks.values():
            for k in ("stick", "axis"):
                if (p.get(k) or {}).get("default"):
                    p.pop(k)

    def clear_axis(self, aid: str) -> None:
        (self.picks.get(aid) or {}).pop("axis", None)

    def axis(self, aid: str) -> tuple[int, str, bool] | None:
        p = (self.picks.get(aid) or {}).get("axis")
        return (int(p["instance"]), p["input"], bool(p["invert"])) if p else None

    def press(self, aid: str) -> tuple[int, str] | None:
        p = (self.picks.get(aid) or {}).get("stick")
        return (int(p["instance"]), p["input"]) if p else None

    @property
    def uses_sticks(self) -> bool:
        return self.setup in STICK_SETUPS


def clear(config: dict) -> None:
    config.pop("builder", None)


# -- showing binds --
MOUSE_NAMES = {
    "mouse1": "Left Mouse",
    "mouse2": "Right Mouse",
    "mouse3": "Middle Mouse",
    "mwheel_up": "Wheel Up",
    "mwheel_down": "Wheel Down",
    "maxis_x": "Mouse Left/Right",
    "maxis_y": "Mouse Up/Down",
    "maxis_z": "Mouse Wheel",
}


def bind_text(b: Bind) -> str:
    """ "Left Alt + K", "Left Mouse", "Wheel Up"."""
    names = [key_name(m) for m in b.modifiers]
    t = b.input.lower()
    if t in MOUSE_NAMES:
        names.append(MOUSE_NAMES[t])
    elif t.startswith("mouse") and t[5:].isdigit():
        names.append(f"Mouse {t[5:]}")
    else:
        names.append(key_name(t))
    return " + ".join(names)


def kbm_binds(a: Action | None) -> list[Bind]:
    if a is None:
        return []
    return [b for b in a.binds if b.device in (KEYBOARD, MOUSE) and b.input.strip()]


def kbm_text(a: Action | None) -> str:
    """Every keyboard and mouse bind, or "" when there's none."""
    return ", ".join(bind_text(b) for b in kbm_binds(a))


def key_combo(a: Action | None) -> Combo | None:
    """The first keyboard bind as a combo (the one the builder can change)."""
    for b in kbm_binds(a):
        c = Combo.from_bind(b)
        if c is not None:
            return c
    return None


def mouse_only(a: Action | None) -> bool:
    binds = kbm_binds(a)
    return bool(binds) and all(b.device == MOUSE for b in binds)


# -- essentials --
@dataclass
class Essential:
    action: Action
    now: str  # what it is now: "Left Alt + K", or ""
    default: str  # what the game ships: "N", or ""
    default_combo: Combo | None
    suggested: Combo | None  # a free key, for actions with none now

    @property
    def same_as_default(self) -> bool:
        return self.now == self.default

    @property
    def can_change(self) -> bool:
        """Mouse binds stay as they are: the builder only writes keyboard binds."""
        return not mouse_only(self.action)


def choice_of(sit: Situation, aid: str) -> Choice | None:
    """The choice an essential is the toggle of (landing gear), or None."""
    return next((c for c in sit.choices if c.toggle == aid), None)


def choice_ids(c: Choice, answer: str) -> tuple[str, ...]:
    """The actions a choice binds for this answer: the toggle, the pair, or both."""
    one = (c.toggle, *c.also)
    if c.is_hold:
        return {HOLD: (c.hold,), BOTH: (*one, c.hold)}.get(answer, one)
    if c.is_each:
        return {SEPARATE: c.each, BOTH: (*one, *c.each)}.get(answer, one)
    return {SEPARATE: (c.on, c.off), BOTH: (*one, c.on, c.off)}.get(answer, one)


def walk_ids(session: BindSession, sit: Situation) -> list[str]:
    """Total Binding: what matters most first, then every other action here that the
    game binds by default or offers another way to work, in the game's own order."""
    parts = {a for c in sit.choices for a in c.ids if a != c.toggle}
    out = list(sit.essentials)
    seen = set(out) | parts
    toggles = {c.toggle for c in sit.choices}
    for a in session.actions:
        if a.action_map not in sit.maps or a.id in seen or not a.label_key:
            continue
        if a.id in toggles or kbm_binds(session.default(a.id)):
            out.append(a.id)
            seen.add(a.id)
    return out


def base_ids(
    sit: Situation, answers: Answers | None = None, session: BindSession | None = None
) -> list[str]:
    """The rows before choices are answered: the essentials, or the whole walk."""
    if answers is not None and answers.goal in WALKS and session is not None:
        return walk_ids(session, sit)
    return list(sit.essentials)


def essential_ids(
    sit: Situation, answers: Answers | None = None, session: BindSession | None = None
) -> list[str]:
    """The situation's essentials, with each choice as the player answered it: landing
    gear is one row, Deploy and Retract, or all three."""
    out: list[str] = []
    for aid in base_ids(sit, answers, session):
        c = choice_of(sit, aid)
        ans = answers.choices.get(aid, TOGGLE) if answers is not None and c else TOGGLE
        out.extend(choice_ids(c, ans) if c else (aid,))
    return out


def button_ids(
    sit: Situation, answers: Answers | None = None, session: BindSession | None = None
) -> list[str]:
    """What a stick setup binds to buttons and hats here, choices answered."""
    return [a for a in essential_ids(sit, answers, session) if a not in sit.movement]


def every_id(
    sit: Situation, answers: Answers | None = None, session: BindSession | None = None
) -> list[str]:
    """Every row any answer could show: each choice as if Both were picked."""
    out: list[str] = []
    for aid in base_ids(sit, answers, session):
        c = choice_of(sit, aid)
        out.extend(choice_ids(c, BOTH) if c else (aid,))
    return out


def essentials(
    session: BindSession, sit: Situation, answers: Answers | None = None
) -> list[Essential]:
    """The rows as answered. Free keys are handed out over every row any answer could
    show, so switching Toggle, On & Off, and Both never moves a row's suggested key."""
    actions = [session.action(aid) for aid in essential_ids(sit, answers, session)]
    actions = [a for a in actions if a is not None]
    every = [session.action(aid) for aid in dict.fromkeys(every_id(sit, answers, session))]
    need = [a for a in every if a is not None and key_combo(a) is None and not mouse_only(a)]
    free = dict(zip([a.id for a in need], session.plan(need, HANDS), strict=True))
    out = []
    for a in actions:
        d = session.default(a.id)
        s = free.get(a.id)
        out.append(Essential(a, kbm_text(a), kbm_text(d), key_combo(d), s.combo if s else None))
    return out


def run_devices(answers: Answers) -> tuple[str, ...]:
    """What a run may change: stick binds with a stick setup, keys and mouse buttons
    otherwise. Making a stick layout never touches the keyboard, and the other way round."""
    return STICK_DEVICES if answers.uses_sticks else KBM_DEVICES


def offered(data: Situations, answers: Answers) -> list[str]:
    """The parts of the game a run can cover: every one, keyboard or sticks. On Foot on a
    stick is the player's call."""
    return [s.id for s in data.situations if s.essentials]


def first_parts(data: Situations, answers: Answers) -> list[str]:
    """The parts ticked to start: with sticks, the ones you fly, drive, or crew; every
    part otherwise. Any of the others is a tick away."""
    return [s.id for s in data.situations if s.essentials and (s.sticks or not answers.uses_sticks)]


def main_stick(answers: Answers) -> int | None:
    return next((answers.sticks[r] for r in MAIN_ROLES if r in answers.sticks), None)


def stick_default(
    session: BindSession, answers: Answers, aid: str, *, axis: bool = False
) -> tuple[int, str] | None:
    """The game's own stick button, hat (or with `axis`, axis) for this action, on your
    main stick: (instance, input). None when the game has none."""
    d = session.defaults.get(aid)
    inst = main_stick(answers)
    if d is None or inst is None:
        return None
    for b in d.binds:
        if b.slot == "joystick" and b.instance == 1 and b.input.strip():
            if (b.input in AXIS_WORDS) == axis:
                return inst, b.input
    return None


def moved_default(session: BindSession, answers: Answers, aid: str) -> Bind | None:
    """The Game's Defaults with the answer on another stick than Stick 1: the game's own
    Stick 1 button or hat for this action, which moves off Stick 1 rather than staying
    there as a copy. None when there's nothing to move."""
    press = answers.press(aid)
    if answers.goal not in DEFAULTS or press is None or press[0] == 1:
        return None
    d = session.defaults.get(aid)
    game = [b.input for b in (d.binds if d else []) if b.slot == "joystick" and b.instance == 1]
    return next((b for b in stick_binds(session.action(aid), 1) if b.input in game), None)


def kept_binds(session: BindSession, answers: Answers, a: Action, instance: int) -> list[Bind]:
    """The action's binds on that stick that stay: all of them, less a default that moves."""
    moved = moved_default(session, answers, a.id) if instance == 1 else None
    return [b for b in stick_binds(a, instance) if b is not moved]


def first_pick(goal: str | None, e: Essential) -> str:
    """What each essential starts on. Fresh: the game's default. Improve: what you have.
    Nothing bound: the suggestion."""
    if not e.can_change or goal in LOADED:  # a blank slate or yours: as it starts
        return KEEP
    if goal in DEFAULTS and e.default:
        return DEFAULT
    if not e.now:
        return SUGGESTED if e.suggested else KEEP
    return KEEP


# -- the plan --
@dataclass
class Planned:
    situation: str  # situation id
    action: Action
    old: str  # "N", or "" for nothing
    combo: Combo | None  # None clears the keyboard bind
    why: str  # "Default", "Suggested", "Your key", "Voice & Macro Pad", FROM_FILE
    device: str = "keyboard"  # the slot it writes: keyboard, mouse, joystick, gamepad
    instance: int = 1
    new_text: str = ""  # how to show a bind that isn't a keyboard combo
    invert: bool | None = None  # an axis: read inverted or not (its optionGroup)

    @property
    def new(self) -> str:
        if self.new_text:
            return self.new_text
        return self.combo.label() if self.combo and self.device == "keyboard" else ""

    def change(self) -> Change:
        return Change(
            self.action.action_map, self.action.name, self.combo, self.device, self.instance
        )

    def changes(self) -> list:
        """The bind, and an axis's invert where the game keeps it."""
        out = [self.change()]
        if self.invert is not None and self.action.option_group:
            from dudecmd.binds.writer import OptionChange

            out.append(OptionChange(self.device, self.instance, self.action.option_group,
                                    invert=self.invert, action=self.action.name))  # fmt: skip
        return out


FROM_FILE = "From the file"


def hold_moves(session: BindSession, sit: Situation, answers: Answers) -> dict[str, str]:
    """Hold actions answered on their rows that take the toggle's own binds: hold id ->
    what moves ("Right Mouse"). Their rows show that, and the plan moves them."""
    out = {}
    for c in sit.choices:
        if c.is_hold and answers.choices.get(c.toggle) == HOLD:
            t = session.action(c.toggle)
            text = kbm_text(t) or stick_now(t, (1, 2, 3, 4))
            if text:
                out[c.hold] = text
    return out


def choices_for(data: Situations, answers: Answers, *, essential: bool = False) -> list[Choice]:
    """The choices for the picked situations: every one for Total Binding, the everyday
    ones otherwise. The essentials' own choices are answered on their rows, so only the
    rest come here, unless `essential` asks for those."""
    out = []
    for sid in answers.situations:
        sit = data.get(sid)
        if sit is None:
            continue
        if answers.goal in WALKS:  # the walk has every choice on its own rows
            out.extend(sit.choices if essential else ())
            continue
        for c in sit.choices:
            if (c.toggle in sit.essentials) != essential:
                continue
            if c.everyday or essential:
                out.append(c)
    return out


def rest_answer(answers: Answers, sid: str) -> str:
    """Starting from the defaults, the rest get free combos for voice and the Macro Pad
    unless told not to. Your keybinds, a blank slate, and the others leave them."""
    return answers.rest.get(sid, SUGGEST_REST if answers.goal == TOTAL else LEAVE)


def rest_actions(session: BindSession, sit: Situation, taken: set[str]) -> list[Action]:
    """The situation's other actions with no keyboard or mouse bind, that the game's menu
    shows (hidden ones have no name to bind them by)."""
    return [
        a
        for a in session.actions
        if a.action_map in sit.maps and a.id not in taken and a.label_key and not kbm_binds(a)
    ]


@contextmanager
def holding(session: BindSession, planned: list[Planned]):
    """Count the planned keys as taken while more are suggested, then let them go."""
    held = [(p.combo, session.action(p.action.id)) for p in planned if p.combo is not None]
    for combo, a in held:
        session.occupancy.add(combo, a)
    try:
        yield
    finally:
        for combo, a in held:
            session.occupancy.remove(combo, a)


def loaded_session(origin: BindSession, loaded: list[Planned]) -> BindSession:
    """A copy of the player's session with `loaded` already made: a layout file brought
    in, or every bind cleared. The builder's pages show its keys as the ones you have;
    `loaded` is kept to write with the rest, and `origin` is the player's own."""
    import copy

    from dudecmd.binds.occupancy import Occupancy
    from dudecmd.binds.suggest import Suggester

    actions = copy.deepcopy(origin.actions)
    by_id = {a.id: a for a in actions}
    for p in loaded:
        a = by_id.get(p.action.id)
        if a is None:
            continue
        a.binds = [b for b in a.binds if not (b.slot == p.device and b.instance == p.instance)]
        if p.combo is not None:
            mods = sorted(p.combo.modifiers)
            a.binds.append(Bind(p.device, p.instance, p.combo.key, mods, source="user"))
    out = copy.copy(origin)
    out.actions = actions
    out.by_id = by_id
    out.occupancy = Occupancy.build(actions)
    out.suggester = Suggester(actions, out.occupancy, out.reserved, out.contexts)
    out.origin = origin
    out.loaded = loaded
    return out


CLEARED = "Cleared"


def blank_session(
    session: BindSession, data: Situations, devices: tuple[str, ...] = (KEYBOARD,)
) -> BindSession:
    """A Blank Slate: the keyboard, or the sticks, cleared in the parts of the game the
    builder covers (the plan keeps only the parts picked). The other kind stays as it is,
    and mouse buttons always do."""
    origin = getattr(session, "origin", None) or session
    clear = [d for d in devices if d != "mouse"]
    loaded: list[Planned] = []
    for a in origin.actions:
        sit = data.of_map(a.action_map)
        if sit is None:
            continue
        slots = {(b.slot, b.instance) for b in a.binds if b.slot in clear}
        for device, instance in sorted(slots):
            old = ", ".join(bind_text(b) for b in a.binds
                            if b.slot == device and b.instance == instance)  # fmt: skip
            loaded.append(Planned(sit.id, a, old, None, CLEARED, device, instance, "Unbound"))
    return loaded_session(origin, loaded)


def start_session(session: BindSession, data: Situations, answers: Answers) -> BindSession:
    """The copy the pages and the plan work on: emptied for a Blank Slate, or with the
    layout file loaded (your keybinds as they are when there's no file)."""
    if getattr(session, "loaded", None) is not None:
        return session
    if answers.goal == BLANK:
        return blank_session(session, data, run_devices(answers))
    from dudecmd.binds.layout_import import base_session

    return base_session(session, data, answers)


def plan_loaded(session: BindSession, data: Situations, answers: Answers) -> list[Planned]:
    """A Blank Slate or Your Keybinds: what starting there changes (every bind cleared, or
    the layout file brought in), then what the player picked on top. Where both change the
    same key, the pick wins."""
    on = start_session(session, data, answers)
    added = plan(on, data, answers, on_top=True)
    mine = {(p.action.id, p.device, p.instance) for p in added}
    devices = run_devices(answers)
    kept = [p for p in on.loaded
            if (p.action.id, p.device, p.instance) not in mine and p.device in devices]  # fmt: skip
    if answers.goal == BLANK:  # only the parts of the game you picked start empty
        kept = [p for p in kept if p.situation in answers.situations]
    return kept + added


def plan(
    session: BindSession, data: Situations, answers: Answers, *, on_top: bool = False
) -> list[Planned]:
    """Everything the answers change, in situation order. Suggestions never reuse a key
    another planned change already has."""
    if answers.goal == GROUP:
        return plan_group(session, data, answers)
    if answers.goal == IMPORT:
        from dudecmd.binds.layout_import import plan_import

        return plan_import(session, data, answers)
    if answers.goal in LOADED and not on_top:
        return plan_loaded(session, data, answers)
    out: list[Planned] = []
    sits = [s for s in (data.get(sid) for sid in answers.situations) if s is not None]
    voice_only = answers.goal == VOICE_SET

    # 1. Essentials, as picked.
    if not voice_only:
        for sit in sits:
            if answers.uses_sticks:
                continue  # the sticks do these; the keyboard stays as it is
            moves = hold_moves(session, sit, answers)
            for e in essentials(session, sit, answers):
                if e.action.id in moves:
                    continue  # the toggle's own binds move to it, below
                how, combo = answers.pick(e.action.id)
                how = how or first_pick(answers.goal, e)
                new: Combo | None
                if how == KEEP or not e.can_change:
                    continue
                if how == DEFAULT:
                    if e.same_as_default:
                        continue
                    new, why = e.default_combo, "Default"
                elif how == SUGGESTED:
                    new, why = combo or e.suggested, "Suggested"
                    if new is None:
                        continue
                else:
                    new, why = combo, "Your key"
                    if new is None:
                        continue
                if new == key_combo(e.action) and how != DEFAULT:
                    continue
                out.append(Planned(sit.id, e.action, e.now, new, why))

    # 1b. Stick buttons and hats, as pressed (any action: unbinding the others changes them).
    if answers.uses_sticks and not voice_only:
        out += planned_presses(session, data, answers)
        out += planned_axes(session, data, answers)

    # 2. Separate on and off actions, where asked for. Both: the pair goes on the Voice &
    # Macro Pad layer, so voice can say "gear down" without ever raising it.
    taken = {p.action.id for p in out}
    others = choices_for(data, answers)
    if voice_only:  # no rows to answer them on: every pair goes on the voice layer
        others += choices_for(data, answers, essential=True)
    else:  # a Hold answered on its row still moves the toggle's binds
        others += [
            c
            for c in choices_for(data, answers, essential=True)
            if c.is_hold and answers.choices.get(c.toggle) == HOLD
        ]
    for c in others:
        ans = answers.choices.get(c.toggle, TOGGLE)
        if voice_only:
            ans = BOTH
        if ans == TOGGLE:
            continue
        if c.is_hold:
            out += _planned_hold(session, answers, c, ans, out, taken)
            continue
        purpose = HANDS if ans == SEPARATE else VOICE
        pair = [session.action(c.on), session.action(c.off)]
        pair = [a for a in pair if a is not None and not kbm_binds(a) and a.id not in taken]
        with holding(session, out):
            picks = session.plan(pair, purpose)
        for a, s in zip(pair, picks, strict=True):
            if s is not None:
                why = "Suggested" if purpose == HANDS else "Voice & Macro Pad"
                out.append(Planned(c.situation, a, "", s.combo, why))
                taken.add(a.id)

    # 3. Everything else, on the Voice & Macro Pad layer.
    for sit in sits:
        ans = SUGGEST_REST if voice_only else rest_answer(answers, sit.id)
        if ans != SUGGEST_REST:
            continue
        rest = rest_actions(session, sit, taken)
        with holding(session, out):
            picks = session.plan(rest, VOICE)
        for a, s in zip(rest, picks, strict=True):
            if s is not None:
                out.append(Planned(sit.id, a, "", s.combo, "Voice & Macro Pad"))
                taken.add(a.id)
    devices = run_devices(answers)
    return [p for p in out if p.device in devices]


def _planned_hold(session: BindSession, answers: Answers, c: Choice, ans: str,
                  out: list[Planned], taken: set[str]) -> list[Planned]:  # fmt: skip
    """Hold: the toggle's keys, buttons and mouse buttons move to the hold action (right
    mouse holds Precision Targeting instead of switching it). Both: the toggle keeps its
    own, and the hold gets a free key."""
    t, h = session.action(c.toggle), session.action(c.hold)
    if t is None or h is None or h.id in taken or t.id in taken:
        return []
    moved: list[Planned] = []
    if ans == HOLD:
        for b in t.binds:
            if not b.input.strip() or b.device not in ("keyboard", "mouse", "joystick"):
                continue
            if b.device == "joystick" and answers.press(h.id):
                continue  # a button pressed for the hold on the stick page wins
            combo = Combo.from_bind(b) or Combo(frozenset(m.lower() for m in b.modifiers),
                                                b.input.lower())  # fmt: skip
            text = bind_text(b) if b.device != "joystick" else stick_text(b.instance, b.input)
            moved.append(Planned(c.situation, h, "", combo, "Hold instead", b.device,
                                 b.instance, text if b.device != "keyboard" else ""))  # fmt: skip
            moved.append(Planned(c.situation, t, text, None, "Hold instead", b.device,
                                 b.instance, "Unbound"))  # fmt: skip
    if not moved and not kbm_binds(h):
        with holding(session, out):
            pick = session.plan([h], HANDS)[0]
        if pick is not None:
            moved.append(Planned(c.situation, h, "", pick.combo, "Suggested"))
    taken.update(p.action.id for p in moved)
    return moved


def check(session: BindSession, planned: list[Planned]) -> dict[str, str]:
    """Action id -> why its key can't be used at all: a key the game or Windows keeps for
    itself. Sharing a key with another action is allowed (Fire Missiles and Fire Weapons
    on the same trigger): `shared` lists those, as a warning."""
    out = {}
    for p in planned:
        if p.combo is None or p.device != "keyboard" or p.why != "Your key":
            continue
        why = session.reserved.why(p.combo)
        if why:
            out[p.action.id] = why
    return out


def shared(
    session: BindSession,
    planned: list[Planned],
    answers: Answers | None = None,
    data: Situations | None = None,
) -> dict[str, list[str]]:
    """Action id -> every other action that will have the same key or stick button where
    both can be live. A warning, never a block: the player may want them together."""
    out: dict[str, list[str]] = {}
    moved = {p.action.id for p in planned}
    seen: dict[Combo, list[Planned]] = {}
    for p in planned:
        if p.combo is None or p.device != "keyboard" or p.why in (FROM_FILE, "Default"):
            continue  # the file's keys and the game's own defaults are theirs to share
        names = [
            q.action.label
            for q in seen.get(p.combo, [])
            if session.contexts is None
            or session.contexts.can_clash(p.action.action_map, q.action.action_map)
        ]
        users = session.occupancy.clashes(
            p.combo, p.action.action_map, session.contexts, ignore=p.action.id
        )
        names += [u.label for u in users if u.action_id not in moved]
        for q in seen.get(p.combo, []):  # and the other way round
            if q.action.label in names:
                out.setdefault(q.action.id, []).append(p.action.label)
        seen.setdefault(p.combo, []).append(p)
        if names:
            out.setdefault(p.action.id, []).extend(names)
    if answers is not None:
        for aid, names in press_shares(session, answers, data).items():
            out.setdefault(aid, []).extend(n for n in names if n not in out.get(aid, []))
    return out


def press_shares(
    session: BindSession, answers: Answers, data: Situations | None = None
) -> dict[str, list[str]]:
    """Action id -> the other actions on the same stick button, for the presses."""
    out = {}
    for aid in answers.picks:
        press = answers.press(aid)
        a = session.action(aid)
        if press is None or a is None or not press[1]:
            continue
        users = stick_users(session, answers, a, *press, data)
        if users:
            out[aid] = [u.label for u in users]
    return out


def shared_text(names: list[str]) -> str:
    """ "Shared with Fire Weapons", or "Shared with 3 other actions"."""
    if len(names) == 1:
        return f"Shared with {names[0]}"
    return f"Shared with {len(names)} other actions"


def check_presses(
    session: BindSession, answers: Answers, data: Situations | None = None
) -> dict[str, str]:
    """Action id -> why its stick input can't be used: something else has it there too."""
    out = {}
    for aid in answers.picks:
        press = answers.press(aid)
        a = session.action(aid)
        if press is None or a is None or not press[1]:
            continue
        users = stick_users(session, answers, a, *press, data)
        if users:
            if len(users) > 1:
                out[aid] = f"{users[0].label} and {len(users) - 1} more have it too"
            else:
                out[aid] = f"{users[0].label} has it too"
    return out


def stick_input(session: BindSession, answers: Answers, aid: str, instance: int) -> str:
    """What this action will have on that stick: the press, or the bind it has now."""
    press = answers.press(aid)
    if press is not None and press[0] == instance:
        return press[1]
    a = session.action(aid)
    now = kept_binds(session, answers, a, instance) if a is not None else []
    return now[0].input if now else ""


def unbind_others(
    session: BindSession,
    answers: Answers,
    aid: str,
    instance: int,
    token: str,
    data: Situations | None = None,
    only: str | None = None,
) -> None:
    """Give this action the stick input: every other action that had it is unbound from
    it, or with `only`, just that one."""
    a = session.action(aid)
    for other in stick_users(session, answers, a, instance, token, data):
        if only is None or other.id == only:
            answers.set_press(other.id, instance, "")
    answers.set_press(aid, instance, token)


# -- a whole group on one layer (B2) --
def layer_text(layer: frozenset[str]) -> str:
    return "+".join(m for m in MOD_ORDER if m in layer)


def layer_of(text: str | None) -> frozenset[str]:
    return frozenset(t for t in (text or "").split("+") if t)


def group_actions(session: BindSession, data: Situations, gid: str | None) -> list[Action]:
    """The group's actions with no keyboard or mouse bind, that the game's menu shows."""
    g = data.group(gid) if gid else None
    if g is None:
        return []
    return [
        a for a in session.actions if a.action_map in g.maps and a.label_key and not kbm_binds(a)
    ]


def free_on(session: BindSession, layer: frozenset[str], actions: list[Action]) -> list[Combo]:
    """Free keys on a layer for these actions, in the suggester's key order."""
    amap = actions[0].action_map if actions else "default"
    probe = actions[0] if actions else None
    out = []
    for key in CANDIDATE_KEYS:
        combo = Combo(layer, key)
        if not session.reserved.suggestable(combo):
            continue
        if session.occupancy.is_free(
            combo, amap, session.contexts, ignore=probe.id if probe else None
        ):
            out.append(combo)
    return out


@dataclass
class Layer:
    modifiers: frozenset[str]
    free: int
    used: int  # your keybinds already on it

    @property
    def text(self) -> str:
        return layer_text(self.modifiers)


def layers_for(session: BindSession, actions: list[Action], limit: int = 4) -> list[Layer]:
    """Layers to put a group on: two or more modifiers (nobody presses those by hand), with
    room for the whole group, emptiest first."""
    used = session.occupancy.layers()
    out = []
    for layer in all_layers():
        if len(layer) < 2:
            continue
        free = len(free_on(session, layer, actions))
        if free >= max(1, len(actions)):
            out.append(Layer(layer, free, used.get(layer, 0)))
    from dudecmd.binds.suggest import _base

    def rank(x: Layer):
        score, _ = _base(Combo(x.modifiers, "k"), VOICE)
        return (x.used, -score, -x.free, sorted(x.modifiers))

    out.sort(key=rank)
    return out[:limit]


def plan_group(session: BindSession, data: Situations, answers: Answers) -> list[Planned]:
    actions = group_actions(session, data, answers.group)
    layer = layer_of(answers.layer)
    if not actions or not layer:
        return []
    combos = free_on(session, layer, actions)
    sit = data.of_map(actions[0].action_map)
    sid = sit.id if sit else ""
    return [
        Planned(sid, a, "", c, "Voice & Macro Pad") for a, c in zip(actions, combos, strict=False)
    ]


# -- after: voice commands for the new keybinds (step 10) --
def voice_phrases(
    planned: list[Planned], others: dict[str, list[str]], fillers: tuple[str, ...] = ()
) -> dict[str, str]:
    """Action id -> a phrase to say, from the usual phrase suggestions. Skips a phrase
    that's the same as, or close to, one in `others` (command id -> phrases) or one picked
    earlier in this list. Short words are allowed, as in the editor ("wave")."""
    from dudecmd.matching.conflicts import DEFAULT_FILLERS, check_phrases
    from dudecmd.matching.suggest import suggest

    out: dict[str, str] = {}
    pool = {k: list(v) for k, v in others.items()}
    for p in planned:
        for s in suggest(p.action.name, p.action.label):
            if check_phrases("", [s], pool, fillers or DEFAULT_FILLERS):
                continue
            out[p.action.id] = s
            pool[f"new:{p.action.id}"] = [s]
            break
    return out


# -- sticks (B3) --
def stick_text(instance: int, token: str, modifier: int = 0, names=None) -> str:
    """ "Stick 2: Button 5", "Stick 1: Hat 1 Up". With Gremlin's Modifier offset (30), a
    button past it says which button and layer it is: "Button 41 (11 + Modifier)". With a
    device map (`names`), what the maker calls it: "Trigger (Button 1)"."""
    from dudecmd.importer.display import key_name

    n = button_number(token)
    if token.startswith("hat") and "_" in token:
        h, _, way = token[3:].partition("_")
        plain = f"Hat {h} {way.title()}"
    else:
        plain = key_name(token)
    named = names.input_name(token) if names is not None else None
    if named:
        return f"Stick {instance}: {named} ({plain})"
    if modifier and n is not None and n > modifier:
        return f"Stick {instance}: Button {n} ({n - modifier} + Modifier)"
    return f"Stick {instance}: {plain}"


def stick_maps(session: BindSession) -> dict:
    """The game's stick number -> its device map, for the sticks that have one. vJoy
    devices never do: Gremlin decides what their buttons are."""
    from dudecmd.binds import device_map as DM
    from dudecmd.binds.devices import game_sticks
    from dudecmd.binds.stick_check import is_vjoy

    maps = DM.load_all()
    out = {}
    for g in game_sticks(session.actionmaps):
        m = None if is_vjoy(g.name, g.ids) else DM.find(maps, g.name, g.ids)
        if m is not None:
            out[g.instance] = m
    return out


def button_number(token: str) -> int | None:
    if token.startswith("button") and token[6:].isdigit():
        return int(token[6:])
    return None


def modifier_offset(plain: str, held: str) -> int | None:
    """What Gremlin's Modifier adds, from the same button pressed without and with it."""
    a, b = button_number(plain), button_number(held)
    if a is None or b is None or b <= a:
        return None
    return b - a


def stick_binds(a: Action | None, instance: int) -> list[Bind]:
    if a is None:
        return []
    return [b for b in a.binds if b.slot == "joystick" and b.instance == instance and b.input]


def stick_now(a: Action | None, instances) -> str:
    return ", ".join(stick_text(b.instance, b.input) for i in instances for b in stick_binds(a, i))


def planned_presses(session: BindSession, data: Situations, answers: Answers) -> list[Planned]:
    out = []
    maps = stick_maps(session)
    for aid in answers.picks:
        press = answers.press(aid)
        a = session.action(aid)
        if press is None or a is None:
            continue
        inst, token = press
        now = stick_binds(a, inst)
        sit = data.of_map(a.action_map)
        moved = moved_default(session, answers, aid)
        if moved is not None:  # the game's Stick 1 default goes, not just gets a copy
            out.append(Planned(sit.id if sit else "", a, stick_text(1, moved.input), None,
                               "Moved off", "joystick", 1))  # fmt: skip
        if [b.input for b in now] == ([token] if token else []):
            continue
        out.append(
            Planned(
                sit.id if sit else "",
                a,
                ", ".join(stick_text(inst, b.input, answers.modifier, maps.get(inst)) for b in now),
                Combo(frozenset(), token) if token else None,
                "Pressed" if token else "Swapped off",
                "joystick",
                inst,
                stick_text(inst, token, answers.modifier, maps.get(inst)) if token else "",
            )
        )
    return out


AXIS_WORDS = {
    "x": "X axis", "y": "Y axis", "z": "Z axis", "rotx": "X rotation", "roty": "Y rotation",
    "rotz": "Z rotation (twist)", "slider1": "Slider 1", "slider2": "Slider 2",
}  # fmt: skip


def axis_text(instance: int, token: str, invert: bool | None = None) -> str:
    """ "Stick 2: Y axis, inverted"."""
    out = f"Stick {instance}: {AXIS_WORDS.get(token, token)}"
    return out + (", inverted" if invert else "")


def planned_axes(session: BindSession, data: Situations, answers: Answers) -> list[Planned]:
    """Axes the player moved, with the invert their move asked for. Always written with
    the invert, even when the bind is already there: the move is the answer."""
    out = []
    for aid in answers.picks:
        got = answers.axis(aid)
        a = session.action(aid)
        if got is None or a is None:
            continue
        inst, token, invert = got
        now = stick_binds(a, inst)
        sit = data.of_map(a.action_map)
        out.append(
            Planned(
                sit.id if sit else "",
                a,
                ", ".join(axis_text(inst, b.input) for b in now),
                Combo(frozenset(), token),
                "Moved",
                "joystick",
                inst,
                axis_text(inst, token, invert),
                invert,
            )
        )
        for other in sorted(set(answers.sticks.values()) - {inst}):  # one stick per axis
            old = [b for b in stick_binds(a, other) if b.input in AXIS_WORDS]
            if old:
                out.append(
                    Planned(
                        sit.id if sit else "",
                        a,
                        ", ".join(axis_text(other, b.input) for b in old),
                        None,
                        "Moved off",
                        "joystick",
                        other,
                    )  # fmt: skip
                )
    return out


def stick_users(
    session: BindSession,
    answers: Answers,
    action: Action,
    instance: int,
    token: str,
    data: Situations | None = None,
) -> list[Action]:
    """Other actions that would have this stick input too, where both could be live.

    With `data`, only actions in the same situation count: the game's own stick binds
    share buttons across modes all the time (mining, emotes, spectator), and taking a
    button from something the player never uses alongside would break what works."""
    mine = data.of_map(action.action_map) if data is not None else None
    out = []
    for other in session.actions:
        if other.id == action.id:
            continue
        press = answers.press(other.id)
        if press is not None and press[0] == instance:
            has = press[1] == token  # the press replaces what it had on this stick
        else:
            has = any(b.input == token for b in kept_binds(session, answers, other, instance))
        if not has:
            continue
        if data is not None and data.of_map(other.action_map) is not mine:
            continue
        if session.contexts is None or session.contexts.can_clash(
            action.action_map, other.action_map
        ):
            out.append(other)
    return out


def clear_stick_defaults(session: BindSession) -> list:
    """Changes that clear every stick bind, the game's and the player's own (spec B10's
    blank-slate layout file), so old binds never fight a Gremlin profile's buttons.
    Keyboard, mouse and gamepad stay as they are."""
    from dudecmd.binds.writer import Change

    out, seen = [], set()
    every = [*session.defaults.items(), *session.by_id.items()]
    for aid, a in every:
        for b in a.binds:
            if b.slot != "joystick" or not b.input:
                continue
            key = (aid, b.instance)
            if key in seen:
                continue
            seen.add(key)
            out.append(Change(a.action_map, a.name, None, device="joystick", instance=b.instance))
    return out
