"""Plays sounds on a thread of their own.

A USB or wireless headset that stops answering can hang each try for a minute inside
Windows. Callouts are said from the window's thread, so that froze all of NOVA. Here a
hung device costs the sound and nothing else.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

log = logging.getLogger(__name__)

LATE_S = 2.0  # waited longer than this for the device: old news, leave it out


class Output:
    """One sound at a time. A new one replaces the one playing, and any still waiting."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._next: tuple | None = None  # (asked at, samples, rate, device, name)
        self._busy = False
        self._thread: threading.Thread | None = None

    def play(
        self, samples, rate: int, name: str, device: Callable[[], int | None] | None = None
    ) -> None:
        """Never waits. device: looks the output device up, on the sound thread."""
        with self._cond:
            self._next = (time.monotonic(), samples, rate, device, name)
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="sound", daemon=True)
                self._thread.start()
            self._cond.notify_all()

    def wait(self, timeout: float = 5.0) -> bool:
        """Until everything asked for has been handed to the device (tests)."""
        with self._cond:
            return self._cond.wait_for(lambda: self._next is None and not self._busy, timeout)

    def _run(self) -> None:
        while True:
            with self._cond:
                self._busy = False
                self._cond.notify_all()
                self._cond.wait_for(lambda: self._next is not None)
                asked, samples, rate, device, name = self._next
                self._next, self._busy = None, True
            if time.monotonic() - asked > LATE_S:
                log.info("Left out %s: the sound device was busy", name)
                continue
            try:
                import sounddevice as sd

                sd.play(samples, rate, device=device() if device is not None else None)
            except Exception as exc:  # a missing device must never break commands
                log.warning("Couldn't play %s: %s", name, exc)


OUTPUT = Output()  # shared: sounddevice plays one sound at a time for the whole program
