"""Merge default profile + user rebinds + labels into the action index."""

from __future__ import annotations

from dataclasses import replace

from dudecmd.importer.actionmaps import UserActionMaps
from dudecmd.importer.localization import Labels, humanize
from dudecmd.importer.model import (
    STATUS_JOYSTICK_ONLY,
    STATUS_READY,
    STATUS_UNBOUND,
    Action,
    Bind,
)
from dudecmd.importer.profile import Profile


def _status(binds: list[Bind]) -> str:
    if any(b.is_voice_usable for b in binds):
        return STATUS_READY
    if binds:
        return STATUS_JOYSTICK_ONLY
    return STATUS_UNBOUND


def merge(
    profile: Profile,
    user: UserActionMaps | None,
    labels: Labels,
    *,
    include_hidden: bool = False,
    previous_ids: set[str] | None = None,
) -> list[Action]:
    """Build the action list.

    Rules:
    * Start from each action's default binds.
    * Any user rebind for a device slot (keyboard, mouse, joystick, gamepad) replaces
      all default binds in that slot. A rebind with an empty input ("kb1_ ") clears it.
    * A bind's activation mode is the rebind's own, else the default slot's, else the
      action's.
    * Action maps or actions with no UI label are hidden from the game's menu and are
      left out unless include_hidden is set.
    """
    actions: list[Action] = []
    rebinds = user.rebinds if user else {}
    for amap in profile.action_maps:
        map_label = labels.get(amap.label_key)
        if not include_hidden and not map_label:
            continue
        category = map_label or humanize(amap.name)
        group = labels.get(amap.category_key, category)
        for pa in amap.actions:
            label = labels.get(pa.label_key)
            if not include_hidden and not label:
                continue
            action_id = f"{amap.name}/{pa.name}"

            def resolved(b: Bind, pa=pa) -> Bind:
                mode = b.activation_mode or pa.device_modes.get(b.slot) or pa.activation_mode
                return replace(b, activation_mode=mode, modifiers=list(b.modifiers))

            binds = [resolved(b) for b in pa.binds]
            user_rebinds = rebinds.get((amap.name, pa.name), [])
            if user_rebinds:
                slots = {r.device for r in user_rebinds}
                binds = [b for b in binds if b.slot not in slots]
                for r in user_rebinds:
                    if r.bind is not None:
                        binds.append(resolved(r.bind))
            text = f"{pa.name} {label}".lower()
            actions.append(
                Action(
                    id=action_id,
                    action_map=amap.name,
                    name=pa.name,
                    category=category,
                    category_group=group,
                    label=label or humanize(pa.name),
                    label_key=pa.label_key,
                    description=labels.get(pa.description_key),
                    activation_mode=pa.activation_mode,
                    binds=binds,
                    status=_status(binds),
                    is_toggle="toggle" in text,
                    is_new=previous_ids is not None and action_id not in previous_ids,
                    option_group=pa.option_group,
                )
            )
    return actions
