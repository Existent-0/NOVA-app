"""When to keep StarStrings up to date (see dudecmd/starstrings.py for what it does).

No polling. It watches the game folder for build_manifest.id changing (the launcher
rewrites it when a patch lands) and checks straight away when the build number changed.
Otherwise one timer is set for the next check: 30 minutes while StarStrings is behind the
game, 6 hours when it matches. A download that came while the game was running goes in
when it closes.
"""

from __future__ import annotations

import logging
from pathlib import Path
from urllib.error import URLError

from PySide6.QtCore import QObject, QTimer, Signal

from dudecmd import starstrings, system
from dudecmd.store.files import data_root, read_json, write_json
from dudecmd.ui.widgets.common import run_in_thread

log = logging.getLogger(__name__)
FIRST_MS = 20 * 1000  # after start: let the window settle first
SETTLE_MS = 5 * 1000  # build_manifest.id changed: let the launcher finish writing
WAITING_MS = 15 * 1000  # a download is waiting for the game to close


def state_path() -> Path:
    return data_root() / "starstrings.json"


class StarStringsWatch(QObject):
    message = Signal(str)  # for the status bar
    changed = Signal()  # something was installed or checked: Settings may show it
    _manifest_changed = Signal()  # from the file watcher's thread

    def __init__(self, service, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        self.busy = False
        self._observer = None
        self._watching: Path | None = None
        self.next_timer = QTimer(self)  # the next check GitHub is due
        self.next_timer.setSingleShot(True)
        self.next_timer.timeout.connect(self.tick)
        self.settle_timer = QTimer(self)
        self.settle_timer.setSingleShot(True)
        self.settle_timer.timeout.connect(self.tick)
        self._manifest_changed.connect(lambda: self.settle_timer.start(SETTLE_MS))
        self.waiting_timer = QTimer(self)
        self.waiting_timer.timeout.connect(self._install_waiting)
        if starstrings.staged_path(data_root()).exists():
            self.waiting_timer.start(WAITING_MS)
        QTimer.singleShot(FIRST_MS, self.restart)

    @property
    def enabled(self) -> bool:
        return bool((self.service.config.get("starstrings") or {}).get("enabled"))

    def channel(self) -> Path | None:
        ch = self.service.config.get("active_channel")
        return Path(ch) if ch else None

    def _usable(self) -> Path | None:
        channel = self.channel()
        if not self.enabled or channel is None or not starstrings.is_live(channel):
            return None
        return channel

    # -- watching and scheduling --

    def restart(self) -> None:
        """Settings changed or the app started: watch the right folder, and check if due."""
        channel = self._usable()
        self._watch(channel)
        if channel is None:
            self.next_timer.stop()
            return
        self.tick()

    def _watch(self, channel: Path | None) -> None:
        if channel == self._watching:
            return
        self.stop()
        if channel is None or not channel.is_dir():
            return
        try:
            from watchdog.events import FileSystemEventHandler
            from watchdog.observers import Observer
        except ImportError:  # the timer still checks; a patch is just noticed later
            return
        relay = self._manifest_changed

        class Handler(FileSystemEventHandler):
            def on_any_event(self, event):
                for p in (event.src_path, getattr(event, "dest_path", "")):
                    if p and Path(str(p)).name.lower() == starstrings.MANIFEST:
                        relay.emit()
                        return

        try:
            self._observer = Observer()
            self._observer.schedule(Handler(), str(channel), recursive=False)
            self._observer.daemon = True
            self._observer.start()
            self._watching = channel
        except OSError as e:
            log.warning("Can't watch %s for patches: %s", channel, e)
            self._observer = None

    def stop(self) -> None:
        if self._observer is not None:
            self._observer.stop()
            self._observer = None
        self._watching = None

    def _schedule(self, channel: Path, state: dict) -> None:
        wait = starstrings.next_check_in(state, channel)
        self.next_timer.start(max(1000, int(wait * 1000)))

    # -- checking --

    def tick(self, *, force: bool = False) -> None:
        channel = self._usable()
        if self.busy or channel is None:
            return
        if starstrings.staged_path(data_root()).exists() and not self.waiting_timer.isActive():
            self.waiting_timer.start(WAITING_MS)  # an install that failed: try it again
        state = read_json(state_path()) or {}
        if not force and not starstrings.due(state, channel):
            self._schedule(channel, state)
            return
        self.busy = True
        self.next_timer.stop()
        running = system.game_running()

        def work():
            try:
                return starstrings.run_check(channel, state, data_root(), game_running=running)
            finally:
                write_json(state_path(), state)  # last_check, even if it failed

        run_in_thread(work, lambda res, err: self._done(channel, state, res, err))

    def check_now(self) -> None:
        self.tick(force=True)

    def _done(self, channel: Path, state: dict, res, err) -> None:
        self.busy = False
        self._schedule(channel, state)
        if err is not None:
            if isinstance(err, starstrings.StarStringsError):
                self.message.emit(str(err))
            elif isinstance(err, OSError) and not isinstance(err, URLError):
                log.warning("StarStrings install failed: %s", err)
                self.message.emit("StarStrings couldn't be updated. It tries again later.")
            else:  # offline, or GitHub didn't answer: quietly try again later
                log.warning("StarStrings check failed: %s", err)
            self.changed.emit()
            return
        if res.waiting:
            self.waiting_timer.start(WAITING_MS)
        if res.message:
            self.message.emit(res.message)
        self.changed.emit()

    def _install_waiting(self) -> None:
        channel = self.channel()
        if channel is None or not self.enabled:
            self.waiting_timer.stop()
            return
        if system.game_running():
            return
        self.waiting_timer.stop()
        try:
            res = starstrings.install_waiting(channel, data_root())
        except starstrings.StarStringsError as e:
            self.message.emit(str(e))
            return
        except OSError as e:
            log.warning("StarStrings install failed: %s", e)
            self.message.emit("StarStrings couldn't be updated. It tries again later.")
            return
        if res.message:
            self.message.emit(res.message)
        self.changed.emit()
