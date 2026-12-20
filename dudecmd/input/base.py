"""Platform interface for sending input. Windows: SendInput. Linux (later): uinput."""

from __future__ import annotations

from abc import ABC, abstractmethod

from dudecmd.input.keymap import KeyInfo


class MouseUnavailable(Exception):
    """This system can't put the pointer on a point (the message says why)."""


class InputSender(ABC):
    @abstractmethod
    def press(self, key: KeyInfo) -> None:
        """Key or mouse button down."""

    @abstractmethod
    def release(self, key: KeyInfo) -> None:
        """Key or mouse button up."""

    @abstractmethod
    def wheel(self, key: KeyInfo) -> None:
        """One wheel notch (key.wheel is +1 or -1)."""

    @abstractmethod
    def is_physically_down(self, key: KeyInfo) -> bool:
        """True if the key/button is already held (by the user) before we touch it."""

    def move_mouse(self, x: int, y: int) -> None:
        """Put the pointer on screen pixel (x, y). Raises MouseUnavailable if it can't."""
        raise MouseUnavailable("This system can't move the mouse pointer.")


class RecordingSender(InputSender):
    """Test double: records calls with timestamps from the given clock."""

    def __init__(self, clock=None, held: set[str] | None = None) -> None:
        import time

        self.clock = clock or time.perf_counter
        self.held = held or set()
        self.events: list[tuple[str, str, float]] = []

    def press(self, key: KeyInfo) -> None:
        self.events.append(("down", key.token, self.clock()))

    def release(self, key: KeyInfo) -> None:
        self.events.append(("up", key.token, self.clock()))

    def wheel(self, key: KeyInfo) -> None:
        self.events.append(("wheel", key.token, self.clock()))

    def is_physically_down(self, key: KeyInfo) -> bool:
        return key.token in self.held

    def move_mouse(self, x: int, y: int) -> None:
        self.events.append(("move", f"{x},{y}", self.clock()))

    def sequence(self) -> list[str]:
        return [f"{op} {tok}" for op, tok, _ in self.events]
