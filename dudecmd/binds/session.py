"""Suggest a Keybind for the app: the engine, fed from the game folder and the settings.

Built once per import (it reads the game data again with hidden actions, because their
keys are still taken in game), then asked per action. No Qt here.
"""

from __future__ import annotations

import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from dudecmd.binds.backups import Backups
from dudecmd.binds.before import BEFORE_NAME
from dudecmd.binds.combo import Combo
from dudecmd.binds.contexts import Contexts, default_contexts
from dudecmd.binds.occupancy import Occupancy
from dudecmd.binds.queue import PendingQueue, ready_to_apply
from dudecmd.binds.reserved import Reserved
from dudecmd.binds.suggest import HANDS, Suggester, Suggestion, find_partner
from dudecmd.binds.writer import Change, Result, WriteError, restore, save_layout, write_changes
from dudecmd.importer.model import STATUS_READY, Action

MAPPINGS_REL = Path("user/client/0/Controls/Mappings")
DIRECT = "direct"  # change actionmaps.xml
LAYOUT = "layout"  # save a layout file to import in the game


def own_hotkeys(config: dict) -> list[str]:
    """NOVA's own keys: push-to-talk, Abort, and Mute."""
    b = config.get("behavior", config)
    keys = list((config.get("push_to_talk") or {}).get("triggers") or [])
    for k in ("abort_hotkeys", "mute_hotkeys"):
        keys += list(b.get(k) or config.get(k) or [])
    return [k for k in keys if isinstance(k, str)]


def reuse_across_situations(config: dict) -> bool:
    """Ship, vehicle, and on-foot keybinds may share a combo (on by default)."""
    return bool((config.get("binds") or {}).get("reuse_across_situations", True))


def _game_actions(
    channel: Path, cache_root: Path | None = None
) -> tuple[list[Action], list[Action]]:
    """(the player's actions with hidden ones, the game's defaults with hidden ones)."""
    from dudecmd.importer.actionmaps import parse_actionmaps
    from dudecmd.importer.channel import (
        ACTIONMAPS_REL,
        default_cache_root,
        extract_game_data,
    )
    from dudecmd.importer.localization import Labels, parse_global_ini, read_language
    from dudecmd.importer.merge import merge
    from dudecmd.importer.profile import parse_profile

    language = read_language(channel)
    data = extract_game_data(channel, language, (cache_root or default_cache_root()) / channel.name)
    labels = Labels(parse_global_ini(data.global_ini) if data.global_ini else {})
    user = None
    am = channel / ACTIONMAPS_REL
    if am.is_file():
        try:
            user = parse_actionmaps(ET.fromstring(am.read_bytes()))
        except ET.ParseError:
            user = None
    mine = merge(parse_profile(ET.fromstring(data.profile_xml)), user, labels, include_hidden=True)
    base = merge(parse_profile(ET.fromstring(data.profile_xml)), None, labels, include_hidden=True)
    return mine, base


# The player's keybinds from before NOVA first changed them, kept as a layout in
# the game's own list, so going back never depends on NOVA.


@dataclass
class Outcome:
    how: str  # DIRECT, LAYOUT, or "queued"
    result: Result | None = None
    layout: Path | None = None
    before: Path | None = None  # made just now: the keybinds from before, as a layout


class BindSession:
    def __init__(
        self,
        channel: Path,
        actions: list[Action],
        defaults: list[Action],
        config: dict,
        altgr: bool = False,
    ) -> None:
        self.channel = Path(channel)
        self.config = config
        self.actions = actions
        self.by_id = {a.id: a for a in actions}
        self.defaults = {a.id: a for a in defaults}
        self.occupancy = Occupancy.build(actions)
        self.reserved = Reserved.load(
            default_keys=Occupancy.build(defaults).keys_in_any_form(),
            own_hotkeys=own_hotkeys(config),
            altgr=altgr,
            interact_keys=interact_keys(actions),
        )
        self.contexts: Contexts | None = (
            default_contexts() if reuse_across_situations(config) else None
        )
        self.suggester = Suggester(actions, self.occupancy, self.reserved, self.contexts)

    @classmethod
    def build(cls, channel: Path, config: dict, cache_root: Path | None = None) -> BindSession:
        from dudecmd import system

        mine, base = _game_actions(Path(channel), cache_root)
        try:
            altgr = system.keyboard_has_altgr()
        except Exception:  # a probe that fails means no AltGr worth avoiding
            altgr = False
        return cls(Path(channel), mine, base, config, altgr)

    # -- paths --
    @property
    def actionmaps(self) -> Path:
        from dudecmd.importer.channel import ACTIONMAPS_REL

        return self.channel / ACTIONMAPS_REL

    @property
    def mappings(self) -> Path:
        return self.channel / MAPPINGS_REL

    def backups(self) -> Backups:
        from dudecmd.store.files import data_root

        return Backups(data_root() / "bind-backups" / self.channel.name)

    # -- asking --
    def action(self, action_id: str) -> Action | None:
        return self.by_id.get(action_id)

    def default(self, action_id: str) -> Action | None:
        """The action as the game ships it."""
        return self.defaults.get(action_id)

    def suggest(self, action: Action, purpose: str = HANDS, limit: int = 5) -> list[Suggestion]:
        return self.suggester.suggest(self.by_id.get(action.id, action), purpose, limit)

    def plan(self, actions: list[Action], purpose: str = HANDS) -> list[Suggestion | None]:
        """A free key for each action, none of them the same, pairs side by side. None
        where nothing fits. Leaves the session as it was."""
        actions = [self.by_id.get(a.id, a) for a in actions]
        picks = self.suggester.suggest_many(actions, purpose)
        for aid, s in picks.items():  # suggest_many counts its picks as taken
            self.occupancy.remove(s.combo, self.by_id.get(aid))
        return [picks.get(a.id) for a in actions]

    def unbound_partner(self, action: Action) -> Action | None:
        """The other half of a pair (Increase / Decrease) when it has no keyboard bind too."""
        p = find_partner(self.by_id.get(action.id, action), self.actions)
        if p is None or any(Combo.from_bind(b) for b in p.binds):
            return None
        return p

    def problem(self, combo: Combo, action: Action) -> str | None:
        """Why a key can't be used for this action, in the player's words, or None."""
        why = self.reserved.why(combo)
        if why:
            return why
        users = self.occupancy.clashes(combo, action.action_map, self.contexts, ignore=action.id)
        if not users:
            return None
        names = sorted({u.label for u in users})
        more = f" and {len(names) - 1} more" if len(names) > 1 else ""
        return f"Already used by {names[0]}{more}"

    @staticmethod
    def change(action: Action, combo: Combo) -> Change:
        return Change(action.action_map, action.name, combo)

    # -- doing --
    def apply(self, changes: list[Change], how: str, summary: str, *, layout_name: str = "",
              game_running: bool | None = None) -> Outcome:  # fmt: skip
        """Make the changes the way the player picked. Direct changes wait while the game
        runs (it would write its own copy over them); a layout file never has to."""
        if how == LAYOUT:
            path = save_layout(self.actionmaps, changes, layout_name or "nova", self.mappings)
            return Outcome(LAYOUT, layout=path)
        if game_running is None:
            from dudecmd import system

            game_running = system.game_running()
        if game_running:
            q = PendingQueue.from_config(self.config)
            q.add(changes, summary)
            q.to_config(self.config)
            return Outcome("queued")
        before = self.keep_before()
        result = write_changes(self.actionmaps, changes, self.backups(), summary)
        for c in changes:  # taken from now on, so the next suggestion doesn't reuse it
            if not isinstance(c, Change):
                continue
            a = self.by_id.get(f"{c.action_map}/{c.action}")
            if a is not None and c.combo is not None:
                self.occupancy.add(c.combo, a)
        return Outcome(DIRECT, result=result, before=before)

    def keep_before(self) -> Path | None:
        """Once per game folder, before NOVA first changes the keybinds there:
        save them as they are as a layout in the game's list ("Before NOVA"), to
        load from Star Citizen's keybinding options at any time. Never replaced. Returns
        the file when it was made just now."""
        kept = self.config.setdefault("binds", {}).setdefault("before_layout", {})
        if kept.get(self.channel.name) or not self.actionmaps.is_file():
            return None
        try:
            path = save_layout(self.actionmaps, [], BEFORE_NAME, self.mappings)
        except (WriteError, OSError):
            return None  # the usual backup still comes first; this is the extra copy
        kept[self.channel.name] = str(path)
        return path

    def undo(self, outcome: Outcome, changes: list[Change], *, game_running: bool) -> bool:
        """Take back what apply() just did. A waiting change leaves the queue; a direct one
        puts the backup back. A layout file is the player's to keep. False: nothing to undo."""
        if outcome.how == "queued":
            q = PendingQueue.from_config(self.config)
            drop = {_slot(c) for c in changes}
            q.changes = [c for c in q.changes if _slot(c) not in drop]
            if not q.changes:
                q.clear()
            q.to_config(self.config)
            return True
        if outcome.how != DIRECT or outcome.result is None or outcome.result.backup is None:
            return False
        if game_running:
            raise WriteError("Close Star Citizen first, so it doesn't write over them.")
        if not outcome.result.backup.exists():
            raise WriteError("Its backup is gone. Restore one in Settings › General.")
        restore(self.actionmaps, outcome.result.backup, self.backups())
        for c in changes:
            if not isinstance(c, Change):
                continue
            a = self.by_id.get(f"{c.action_map}/{c.action}")
            if a is not None and c.combo is not None:
                self.occupancy.remove(c.combo, a)
        return True

    def apply_pending(self, *, game_running: bool, now: float | None = None) -> Result | None:
        """Write the queued changes once the game has closed and the file is quiet."""
        q = PendingQueue.from_config(self.config)
        if not q.changes:
            return None
        try:
            mtime = self.actionmaps.stat().st_mtime
        except OSError:
            mtime = None
        if not ready_to_apply(game_running, mtime, now if now is not None else time.time()):
            return None
        self.keep_before()
        result = write_changes(self.actionmaps, q.changes, self.backups(), q.summary)
        q.clear()
        q.to_config(self.config)
        return result


def interact_keys(actions: list[Action]) -> set[str]:
    """The keys the player interacts with (the game's F unless they moved it)."""
    from dudecmd.binds.reserved import INTERACT_ACTIONS

    out = set()
    for a in actions:
        if a.id in INTERACT_ACTIONS:
            for b in a.binds:
                combo = Combo.from_bind(b)
                if combo is not None:
                    out.add(combo.key)
    return out


def _slot(c) -> tuple:
    from dudecmd.binds.writer import slot

    return slot(c)


def bound(action: Action) -> bool:
    return action.status == STATUS_READY
