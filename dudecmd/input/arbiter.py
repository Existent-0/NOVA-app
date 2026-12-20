"""Sharing the keyboard between commands and Sequences that run at the same time.

Two runs can get in each other's way: one taps a key the other is holding, or one holds
Alt while the other presses G (which the game then reads as Alt+G). Before a run presses a
key, it waits for a gap: until no other run holds that key, no other run holds a modifier
that would change it, and (for a modifier) no other run holds a key it would change.

It waits at most MAX_WAIT_S, then presses anyway. That keeps two runs that each wait on
the other from stalling, and is why Settings warns that overlapping runs may not do what
you meant.
"""

from __future__ import annotations

import threading
import time

from dudecmd.input.base import InputSender
from dudecmd.input.keymap import KeyInfo

MODIFIERS = frozenset({"lalt", "ralt", "lctrl", "rctrl", "lshift", "rshift", "lwin", "rwin"})
MAX_WAIT_S = 3.0
STICKY = -1  # owner of keys kept down after their command ended (sticky holds)


class KeyArbiter:
    def __init__(self, max_wait_s: float = MAX_WAIT_S) -> None:
        self.max_wait_s = max_wait_s
        self._cond = threading.Condition()
        self._held: dict[str, set[int]] = {}  # token -> owners holding it
        self.waited_s = 0.0  # total time spent waiting (Diagnostics, tests)

    def _others(self, owner: int) -> set[str]:
        return {t for t, owners in self._held.items() if owners - {owner}}

    def conflicts(self, owner: int, token: str) -> bool:
        others = self._others(owner)
        if not others:
            return False
        if token in others:
            return True  # tapping a key another run is holding
        if token in MODIFIERS:
            return any(t not in MODIFIERS for t in others)  # would change their key
        return any(t in MODIFIERS for t in others)  # their modifier would change ours

    def wait_clear(self, owner: int, token: str, abort: threading.Event | None = None) -> bool:
        """Wait until the key can go down without clashing. False if it timed out (the
        caller presses anyway) or was aborted."""
        start = time.perf_counter()
        deadline = start + self.max_wait_s
        with self._cond:
            while self.conflicts(owner, token):
                if abort is not None and abort.is_set():
                    return False
                left = deadline - time.perf_counter()
                if left <= 0:
                    self.waited_s += time.perf_counter() - start
                    return False
                self._cond.wait(min(left, 0.02))
        self.waited_s += time.perf_counter() - start
        return True

    def held_by_other(self, owner: int, token: str) -> bool:
        with self._cond:
            return bool(self._held.get(token, set()) - {owner})

    def take(self, owner: int, token: str) -> None:
        with self._cond:
            self._held.setdefault(token, set()).add(owner)

    def give_back(self, owner: int, token: str) -> None:
        with self._cond:
            owners = self._held.get(token)
            if owners is not None:
                owners.discard(owner)
                if not owners:
                    del self._held[token]
            self._cond.notify_all()

    def give_back_all(self, owner: int) -> None:
        with self._cond:
            for token in [t for t, o in self._held.items() if owner in o]:
                self._held[token].discard(owner)
                if not self._held[token]:
                    del self._held[token]
            self._cond.notify_all()

    def hand_over(self, owner: int, new_owner: int, tokens: list[str]) -> None:
        """Keys a command keeps down after it ends (sticky holds) move to another owner."""
        with self._cond:
            for t in tokens:
                owners = self._held.setdefault(t, set())
                owners.discard(owner)
                owners.add(new_owner)


class ArbitratedSender(InputSender):
    """One run's view of the keyboard: waits for a gap before each key goes down."""

    def __init__(
        self,
        inner: InputSender,
        arbiter: KeyArbiter,
        owner: int,
        abort: threading.Event | None = None,
    ) -> None:
        self.inner = inner
        self.arbiter = arbiter
        self.owner = owner
        self.abort = abort
        self.dry = getattr(inner, "dry", False)

    def is_physically_down(self, key: KeyInfo) -> bool:
        # The player asks this right before pressing, so this is where a run waits.
        self.arbiter.wait_clear(self.owner, key.token, self.abort)
        if self.arbiter.held_by_other(self.owner, key.token):
            return False  # down because another run holds it, not you: press it anyway
        return self.inner.is_physically_down(key)

    def press(self, key: KeyInfo) -> None:
        self.arbiter.take(self.owner, key.token)
        self.inner.press(key)

    def release(self, key: KeyInfo) -> None:
        self.inner.release(key)
        self.arbiter.give_back(self.owner, key.token)

    def wheel(self, key: KeyInfo) -> None:
        self.arbiter.wait_clear(self.owner, key.token, self.abort)
        self.inner.wheel(key)

    def move_mouse(self, x: int, y: int) -> None:
        # Don't pull the pointer out from under another run's slide.
        self.arbiter.wait_clear(self.owner, "mouse1", self.abort)
        self.inner.move_mouse(x, y)
