"""Follow Game.log as the game writes it.

Each poll opens the file, reads what's new, and closes it again. Holding it open could stop
the game moving the old log to logbackups/ at launch, so we never keep a handle. A file
that shrank, or is a different file than last time, is a new session: start from the top.
Only whole lines are handed on; a half-written last line waits for the next poll.

The caller decides when to poll (a 250 ms timer, nudged by a watchdog event).
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

POLL_MS = 250
MAX_READ = 4 * 1024 * 1024  # a poll reads at most this much; the rest waits


class Tailer:
    def __init__(
        self,
        path: Path,
        on_lines: Callable[[list[str]], None],
        on_new_session: Callable[[], None] | None = None,
        from_start: bool = True,
    ) -> None:
        self.path = Path(path)
        self.on_lines = on_lines
        self.on_new_session = on_new_session
        self._offset = 0
        self._identity: tuple | None = None
        self._partial = b""
        if not from_start:
            st = self._stat()
            if st is not None:
                self._offset, self._identity = st.st_size, self._ident(st)

    def _stat(self) -> os.stat_result | None:
        try:
            return self.path.stat()
        except OSError:
            return None

    @staticmethod
    def _ident(st: os.stat_result) -> tuple:
        # st_ino is the file index on Windows too; creation time covers file systems without it
        return (st.st_ino, getattr(st, "st_birthtime", None))

    def poll(self) -> int:
        """Read new whole lines and hand them on. Returns how many."""
        st = self._stat()
        if st is None:
            return 0  # no log yet (game not started) or it's being moved: try again later
        ident = self._ident(st)
        if self._identity is not None and (ident != self._identity or st.st_size < self._offset):
            self._offset, self._partial = 0, b""
            if self.on_new_session:
                self.on_new_session()
        self._identity = ident
        if st.st_size <= self._offset:
            return 0
        try:
            with open(self.path, "rb") as f:  # Python opens with shared read/write on Windows
                f.seek(self._offset)
                data = f.read(min(st.st_size - self._offset, MAX_READ))
        except OSError:
            return 0
        self._offset += len(data)
        data = self._partial + data
        cut = data.rfind(b"\n") + 1
        self._partial = data[cut:]
        if not cut:
            return 0
        lines = data[:cut].decode("utf-8", errors="replace").splitlines()
        if lines:
            self.on_lines(lines)
        return len(lines)
