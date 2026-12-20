"""What a keyboard/mouse listener reports, the same on every system.

Windows hooks and Linux input devices both turn what they see into HookEvents, so
push-to-talk, hotkeys and "press a key to set it" share one code path.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class HookEvent:
    kind: str  # key | mouse | wheel
    down: bool
    t: float  # time.perf_counter() when it was seen
    scan: int = 0  # PC set 1 scan code, like keymap.py uses
    extended: bool = False
    vk: int = 0  # Windows virtual-key code (0 on Linux)
    button: int = 0  # mouse button 1-5
    wheel: int = 0  # +1 / -1 notches
    injected: bool = False
    ours: bool = False  # sent by NOVA itself
    # Mouse buttons: where the pointer was, in screen pixels (None if the system can't say).
    x: int | None = None
    y: int | None = None


class SystemProblem(Exception):
    """Something the user has to fix on their system (permissions, a missing library).
    The message is shown to them as-is, so it says what to do."""
