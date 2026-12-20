"""Setup Check for sticks (spec B11): what's wrong with a Joystick Gremlin, vJoy and
HidHide setup, in plain words. Only reads: the sticks Star Citizen listed in
actionmaps.xml (what it saw when it last started), the sticks SDL sees now, and whether
Gremlin is running. No Qt; Diagnostics shows the result as tips.

Never says anything to a player without sticks.
"""

from __future__ import annotations

from dataclasses import dataclass

from dudecmd.binds.devices import GameStick, sdl_ids

VJOY_IDS = (0x1234, 0xBEAD)
DOUBLING_TIP = (
    "Want more from your sticks? With three free Windows tools, holding one button gives "
    "every other button a second job."
)


@dataclass(frozen=True)
class SeenStick:
    """A stick SDL sees now."""

    guid: str
    name: str
    axes: int = -1  # -1: unknown


@dataclass(frozen=True)
class Finding:
    key: str  # stable, for hiding it
    text: str


def is_vjoy(name: str, ids: tuple[int, int] | None = None) -> bool:
    return ids == VJOY_IDS or "vjoy" in name.lower()


def _names(sticks) -> str:
    names = sorted({s.name for s in sticks if s.name})
    if len(names) > 2:
        return f"{names[0]}, {names[1]} and {len(names) - 2} more"
    return " and ".join(names)


def check(game: list[GameStick], seen: list[SeenStick], gremlin: bool | None) -> list[Finding]:
    """Most important first. `gremlin` is None where it can't be told (not Windows)."""
    game_vjoy = [g for g in game if is_vjoy(g.name, g.ids)]
    game_real = [g for g in game if not is_vjoy(g.name, g.ids)]
    seen_vjoy = [s for s in seen if is_vjoy(s.name, sdl_ids(s.guid))]
    out: list[Finding] = []
    if game_vjoy and game_real:
        out.append(
            Finding(
                "sticks:twice",
                f"Star Citizen sees your vJoy devices and also {_names(game_real)}. If "
                "Joystick Gremlin sends those to vJoy, each press counts twice. Hide them "
                "with HidHide, then unplug them and plug them back in.",
            )
        )
    if (game_vjoy or seen_vjoy) and gremlin is False:
        out.append(
            Finding(
                "sticks:no_gremlin",
                "vJoy is set up, but Joystick Gremlin isn't running, so your vJoy sticks "
                "won't do anything. Start Gremlin with your profile on, then Star Citizen.",
            )
        )
    if gremlin and seen_vjoy and not game_vjoy:
        out.append(
            Finding(
                "sticks:not_seen",
                "Joystick Gremlin is running, but Star Citizen didn't see a vJoy device "
                "when it last started. Start Gremlin first: the game only looks for "
                "sticks as it starts.",
            )
        )
    if any(s.axes == 0 for s in seen_vjoy):
        out.append(
            Finding(
                "sticks:no_axes",
                "A vJoy device has no axes, so nothing can move your ship. Open Configure "
                "vJoy, turn on every axis for it, then restart Joystick Gremlin and the "
                "game.",
            )
        )
    return out
