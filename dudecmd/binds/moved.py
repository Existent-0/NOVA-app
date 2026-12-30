"""When a game update moves keybinds: find where each went, and put things back.

Star Citizen names an action "<group>/<name>". An update can move one to another group (5.0
moved every door and lock action from the ship and vehicle groups to the seat group). The
game then forgets the player's key for it, and commands made for the old one can't run.

find() works out a Fix: which commands move where, and which keys go back. apply_commands()
moves the commands. The keys go through BindSession.apply(), like any other keybind NOVA
adds, so they're backed up, checked, and wait for the game to close. No Qt here.

An action counts as moved only when its name turns up in one other place. Anything less
certain is left as it is.

Where a lost key is found, best first:
1. actionmaps.xml still has it under the old name (the game hasn't run since its update).
2. The last import before the update (importer.channel keeps it: BEFORE_FILE).
3. For actions with commands: NOVA's keybind backups, then layouts saved in the game that
   are clearly this player's own (most keys the same as now).
"""

from __future__ import annotations

import copy
import json
import logging
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from dudecmd.binds.combo import Combo
from dudecmd.binds.contexts import default_contexts
from dudecmd.binds.writer import Change
from dudecmd.importer.actionmaps import Rebind, UserActionMaps, clean_product, parse_actionmaps
from dudecmd.importer.model import Action, Bind, Device
from dudecmd.store.commands import ACTION_STEP, GENERIC, CommandSet

log = logging.getLogger(__name__)

SAME_KEYS = 0.8  # a layout with this share of the player's keys is their own
SAME_AT_LEAST = 3  # of at least this many


class Finder:
    """Where a missing action went."""

    def __init__(self, ids: Iterable[str]) -> None:
        self.ids = set(ids)
        self._by_name: dict[str, list[str]] = {}
        for i in sorted(self.ids):
            self._by_name.setdefault(i.rpartition("/")[2], []).append(i)

    def __call__(self, old: str) -> str | None:
        if not self.ids or old in self.ids or "/" not in old:
            return None
        group, _, name = old.rpartition("/")
        found = self._by_name.get(name, [])
        if len(found) > 1:  # stay with the ship's, the vehicle's, or the player's
            kind = group.split("_")[0]
            found = [i for i in found if i.split("/")[0].split("_")[0] == kind]
        return found[0] if len(found) == 1 else None


# -- where the old keys are ----------------------------------------------------------------


@dataclass
class Source:
    """The player's keys at some point in the past."""

    keys: dict[str, list[Rebind]]  # action id -> what they set, by device
    devices: list[Device] = field(default_factory=list)


def _from_maps(maps: UserActionMaps) -> Source:
    return Source({f"{m}/{a}": list(r) for (m, a), r in maps.rebinds.items()}, maps.devices)


def read_file(path: Path) -> Source | None:
    try:
        return _from_maps(parse_actionmaps(ET.fromstring(Path(path).read_bytes())))
    except (OSError, ET.ParseError):
        return None


def read_before(path: Path) -> Source | None:
    """The last import before an update (an actions.json)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        keys: dict[str, list[Rebind]] = {}
        for a in data["actions"]:
            for b in a.get("binds") or []:
                bind = Bind(**b)
                if bind.source != "user":
                    continue
                if bind.activation_mode == a.get("activation_mode"):
                    bind.activation_mode = None  # the action's own: nothing the player set
                keys.setdefault(a["id"], []).append(Rebind(bind.slot, bind.instance, bind))
        devices = [
            Device(d["device"], d["instance"], clean_product(d["product"]))
            for d in data.get("devices") or []
        ]
        return Source(keys, devices)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _press(r: Rebind) -> tuple | None:
    """What's pressed, to compare: device, stick number, modifiers, key."""
    return _bind_press(r.bind) if r.bind is not None else None


def _bind_press(b: Bind) -> tuple:
    return (b.device, b.instance, frozenset(m.lower() for m in b.modifiers), b.input.lower())


def same_player(source: Source, now: Source) -> bool:
    """Is this layout the player's own? One downloaded from someone else has other keys."""
    shared = same = 0
    for aid, mine in now.keys.items():
        theirs = {_press(r) for r in source.keys.get(aid, []) if r.bind}
        for r in mine:
            if r.bind and theirs:
                shared += 1
                same += _press(r) in theirs
    return same >= SAME_AT_LEAST and same / shared >= SAME_KEYS


def _stick(r: Rebind, source: Source, now: list[Device]) -> int | None:
    """The number this device has today: sticks can change places. None: it isn't here."""
    if r.device in ("keyboard", "mouse"):
        return r.instance

    def product(devices, n):
        return next((d.product for d in devices if d.device == r.device and d.instance == n), "")

    was = product(source.devices, r.instance)
    if not was or product(now, r.instance) in ("", was):
        return r.instance
    return next((d.instance for d in now if d.device == r.device and d.product == was), None)


# -- the fix -------------------------------------------------------------------------------


@dataclass
class Key:
    """One key in a Fix, for the list the player can read."""

    label: str
    keys: str
    note: str = ""


@dataclass
class Fix:
    moves: dict[str, str] = field(default_factory=dict)  # old action id -> new
    commands: int = 0  # commands and Sequence steps that move
    changes: list[Change] = field(default_factory=list)
    back: list[Key] = field(default_factory=list)  # keys put back
    fresh: list[Key] = field(default_factory=list)  # new keys, for commands with none left
    taken: list[Key] = field(default_factory=list)  # something else uses the key now
    gone: list[str] = field(default_factory=list)  # commands' actions with nowhere to go

    def __bool__(self) -> bool:
        return bool(self.commands or self.changes)


def used_ids(commands: CommandSet) -> list[str]:
    """Every action the command set uses, commands first."""
    ids = [c.action_id for c in commands.commands]
    for s in commands.sequences:
        ids += [
            st.action_id
            for st in s.steps
            if st.type == ACTION_STEP and st.action_id and st.action_id != GENERIC
        ]
    return list(dict.fromkeys(ids))


def worth_a_look(commands: CommandSet, ids: Iterable[str], before: Path, actionmaps: Path) -> bool:
    """A quick check, before the slower find()."""
    ids = set(ids)
    if not ids:
        return False
    find_new = Finder(ids)
    if before.is_file() or any(find_new(i) for i in used_ids(commands)):
        return True
    now = read_file(actionmaps)
    return now is not None and any(find_new(i) for i in now.keys)


def find(session, visible: Iterable[str], commands: CommandSet, before: Path) -> Fix:
    """session: a BindSession of the game as it is now. visible: the ids in the app's list
    (the session also has the game's hidden ones)."""
    from dudecmd.binds.queue import PendingQueue

    fix = Fix()
    visible = set(visible)
    find_new = Finder(visible)
    used = used_ids(commands)
    for old in used:
        if old in session.by_id:
            continue
        new = find_new(old)
        if new:
            fix.moves[old] = new
        else:
            fix.gone.append(old)
    fix.commands = sum(c.action_id in fix.moves for c in commands.commands) + sum(
        st.action_id in fix.moves for s in commands.sequences for st in s.steps
    )

    now = read_file(session.actionmaps)
    if now is None:
        return fix  # no keybind file to put keys in
    waiting = PendingQueue.from_config(session.config).changes
    # Slots the player (or the queue) has set since: theirs, so never touched.
    set_now = {(aid, r.device) for aid, rs in now.keys.items() for r in rs}
    set_now |= {(f"{c.action_map}/{c.action}", c.device) for c in waiting if type(c) is Change}
    done: set[tuple[str, str, int]] = set()
    filled: set[str] = set()  # targets that got keys from a better source

    def restore(source: Source | None, olds: Iterable[str]) -> None:
        if source is None:
            return
        got: set[str] = set()
        # The ship's key first, when a ship and a vehicle action became one.
        for old in sorted(olds, key=lambda i: (i.startswith("vehicle"), i)):
            new = None if old in session.by_id else find_new(old)
            if new is None or new in filled:
                continue
            for r in source.keys.get(old, []):
                n = _stick(r, source, now.devices)
                slot = (new, r.device, n)
                if r.bind is None or n is None or slot in done or (new, r.device) in set_now:
                    continue
                target = session.by_id[new]
                b = copy.copy(r.bind)
                b.instance = n
                if any(_bind_press(x) == _bind_press(b) for x in target.binds):
                    continue  # the game's own key for it is the same
                done.add(slot)
                got.add(new)
                key = Key(target.label, bind_text(b, now.devices))
                other = _in_the_way(b, target, old, source, session.actions)
                if other is not None:
                    key.note = other.label
                    fix.taken.append(key)
                    continue
                mode = b.activation_mode or ("double_tap" if b.multi_tap == 2 else None)
                fix.changes.append(
                    Change(target.action_map, target.name, _combo(b), r.device, n, mode)
                )
                fix.back.append(key)
        filled.update(got)

    restore(now, [i for i in now.keys if i not in session.by_id])
    was = read_before(before) if before.is_file() else None
    if was is not None:
        restore(was, was.keys)
    missing = list(fix.moves)
    if missing:
        backups = session.backups()
        trusted = [backups.path(b) for b in backups.list()]
        kept = (session.config.get("binds") or {}).get("before_layout") or {}
        if kept.get(session.channel.name):
            trusted.append(Path(kept[session.channel.name]))
        for p in trusted:
            restore(read_file(p), missing)
        layouts = [p for p in _layouts(session.mappings) if p not in trusted]
        for p in layouts:
            source = read_file(p)
            if source is not None and same_player(source, now):
                restore(source, missing)
    _new_keys(session, commands, fix)
    return fix


def _layouts(folder: Path) -> list[Path]:
    """Newest first."""
    try:
        return sorted(folder.glob("*.xml"), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return []


def _combo(b: Bind) -> Combo:
    return Combo(frozenset(m.lower() for m in b.modifiers), b.input)


def bind_text(b: Bind, devices: list[Device]) -> str:
    from dudecmd.importer.display import key_name

    keys = " + ".join(key_name(t) for t in [*b.modifiers, b.input])
    if b.device in ("keyboard", "mouse"):
        return keys
    return f"Stick {b.instance} {keys}" if b.device == "joystick" else keys


def _in_the_way(b: Bind, target: Action, old: str, source: Source, actions) -> Action | None:
    """An action that uses this key now, in the same moments of play, and didn't before."""
    press = _bind_press(b)
    contexts = default_contexts()
    for a in actions:
        if a.id in (target.id, old) or not contexts.can_clash(target.action_map, a.action_map):
            continue
        if not any(_bind_press(x) == press for x in a.binds):
            continue
        if any(
            _press(r) == _press(Rebind(b.device, b.instance, b)) for r in source.keys.get(a.id, [])
        ):
            continue  # they always shared it
        return a
    return None


def _new_keys(session, commands: CommandSet, fix: Fix) -> None:
    """A free key for each moved command that has none NOVA can press."""
    from dudecmd.binds.suggest import VOICE

    pressable = {
        f"{c.action_map}/{c.action}" for c in fix.changes if c.device in ("keyboard", "mouse")
    }
    want = []
    for old, new in fix.moves.items():
        a = session.by_id[new]
        if new in pressable or a in want or any(b.is_voice_usable for b in a.binds):
            continue
        cmd = commands.for_action(old)
        if cmd is None or cmd.phrases:  # a Sequence step, or a command with something to say
            want.append(a)
    want = [a for a in want if not _slot_waiting(session, a)]
    if not want:
        return
    keyboard = [c for c in fix.changes if c.device == "keyboard" and c.combo is not None]
    for c in keyboard:  # the keys going back are taken too
        session.occupancy.add(c.combo, session.by_id[f"{c.action_map}/{c.action}"])
    try:
        picks = session.plan(want, VOICE)
    finally:
        for c in keyboard:
            session.occupancy.remove(c.combo, session.by_id[f"{c.action_map}/{c.action}"])
    for a, s in zip(want, picks, strict=True):
        if s is not None:
            fix.changes.append(session.change(a, s.combo))
            fix.fresh.append(Key(a.label, s.combo.label()))


def _slot_waiting(session, a: Action) -> bool:
    from dudecmd.binds.queue import PendingQueue

    return any(
        f"{getattr(c, 'action_map', '')}/{c.action}" == a.id
        for c in PendingQueue.from_config(session.config).changes
    )


# -- moving the commands -------------------------------------------------------------------


def apply_commands(commands: CommandSet, moves: dict[str, str]) -> None:
    """Point commands and Sequence steps at the new actions. Two commands that end up on one
    action become one, with both sets of phrases."""
    out = []
    by_action = {c.action_id: c for c in commands.commands if c.action_id not in moves}
    for c in commands.commands:
        new = moves.get(c.action_id)
        if new is None:
            out.append(c)
            continue
        same = by_action.get(new)
        if same is None:
            c.action_id = new
            by_action[new] = c
            out.append(c)
            continue
        have = {p.casefold() for p in same.phrases}
        same.phrases += [p for p in c.phrases if p.casefold() not in have]
        same.phrase_modes = {**c.phrase_modes, **same.phrase_modes}
        same.enabled = same.enabled or c.enabled
        same.uses += c.uses
        for name in ("bind_choice", "hold_ms", "reply"):
            if getattr(same, name) is None:
                setattr(same, name, getattr(c, name))
        same.sticky = same.sticky or c.sticky
    commands.commands = out
    for s in commands.sequences:
        for st in s.steps:
            st.action_id = moves.get(st.action_id, st.action_id)


# Moved in 5.0, for players who updated before NOVA kept the last import: their Macro Pad
# buttons and risky commands still have the old ids.
KNOWN = tuple(
    f"{group}/{name}"
    for group in ("spaceship_general", "vehicle_general")
    for name in (
        "v_toggle_all_doors",
        "v_open_all_doors",
        "v_close_all_doors",
        "v_toggle_all_doorlocks",
        "v_lock_all_doors",
        "v_unlock_all_doors",
        "v_toggle_all_portlocks",
        "v_lock_all_ports",
        "v_unlock_all_ports",
    )
)


def remember(config: dict, ids: Iterable[str], before: Path) -> bool:
    """After an import: note where everything that moved is now, so Macro Pad buttons keep
    working, and risky commands still ask. True when the settings changed."""
    ids = set(ids)
    if not ids:
        return False
    binds = config.setdefault("binds", {})
    old = {*KNOWN, *(binds.get("moved") or {})}
    try:
        old |= {a["id"] for a in json.loads(before.read_text(encoding="utf-8"))["actions"]}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    find_new = Finder(ids)
    now = {i: new for i in sorted(old) if (new := find_new(i))}
    access = config.get("access") or {}
    risky = access.get("confirm_actions") or []
    followed = list(dict.fromkeys(find_new(i) or i for i in risky))
    if now == binds.get("moved") and followed == risky:
        return False
    binds["moved"] = now
    if risky:
        access["confirm_actions"] = followed
    return True


def current(config: dict, action_id: str) -> str:
    """Where an action is now, if it moved."""
    return ((config.get("binds") or {}).get("moved") or {}).get(action_id, action_id)
