"""The slim banner at the top of the main window that offers, downloads and applies updates.

Nothing downloads without a click. The banner lives inside the window, so it is never in
the way while Star Citizen is in front; it's just there next time the window is opened.
"""

from __future__ import annotations

import logging
import webbrowser

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton

from dudecmd import __version__, system
from dudecmd.ui.widgets.common import QtCall, run_in_thread
from dudecmd.update import REPO

log = logging.getLogger(__name__)
FIRST_CHECK_S = 3  # after launch
RETRY_AFTER_S = (60, 300)  # when a check fails: no network yet, GitHub busy
RECHECK_S = 12 * 3600  # while the app stays open


# The banner's main button, as Settings shows it: the first of these on the banner.
STEPS = {
    "restart": "Restart Now",
    "update": "Update",
    "installer": "Get the Installer" if system.IN_PLACE_UPDATES else "Get the New Version",
    "cancel": "Cancel",
}


class UpdateBanner(QFrame):
    changed = Signal()  # the words or buttons: Settings shows the same

    def __init__(self, window) -> None:
        super().__init__()
        self.window = window
        self.service = window.service
        self.setObjectName("updateBanner")
        self.offer = None
        self.staged = None
        self.pending_on_exit = None  # pending.json to apply when the app closes
        self.appimage = None  # Linux: the AppImage, once the new one is swapped in
        self._cancel = False
        self._downloading = False
        self._on: tuple[str, ...] = ()  # buttons that apply now, even with the banner hidden
        self._qt = QtCall()
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 6, 10, 6)
        h.setSpacing(8)
        self.text = QLabel()
        self.text.setObjectName("updateText")
        h.addWidget(self.text, 1)
        self.bar = QProgressBar()
        self.bar.setFixedWidth(180)
        self.bar.setTextVisible(False)
        h.addWidget(self.bar)
        self.buttons: dict[str, QPushButton] = {}
        for key, text, slot in (
            ("notes", "What's new", self._notes),
            ("update", "Update", self._download),
            (
                "installer",
                "Get the installer" if system.IN_PLACE_UPDATES else "Get the new version",
                self._notes,
            ),
            ("restart", "Restart now", self._restart),
            ("on_exit", "Install when I close", self._on_exit),
            ("skip", "Skip this version", self._skip),
            ("cancel", "Cancel", self._cancel_download),
            ("close", "✕", self.hide),
        ):
            b = QPushButton(text)
            b.setObjectName("primary" if key in ("update", "restart") else "bannerButton")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(slot)
            h.addWidget(b)
            self.buttons[key] = b
        self.buttons["close"].setToolTip("Hide until next start")
        self.hide()

    def _show(self, text: str, buttons: tuple[str, ...], progress: bool = False) -> None:
        self.text.setText(text)
        for k, b in self.buttons.items():
            b.setVisible(k in buttons)
        self.bar.setVisible(progress)
        self._on = buttons
        self.show()
        self.changed.emit()

    def step(self) -> tuple[str, str]:
        """What to do next, as (button, its words). ("", "") when there's no update."""
        for key, text in STEPS.items():
            if key in self._on:
                again = key == "update" and self.buttons["update"].text() == "Try again"
                return key, "Try Again" if again else text
        return "", ""

    # -- checking --
    def start_checking(self) -> None:
        """At launch, then every few hours while the app stays open. If a check fails (no
        network yet, right after logging in), it tries again a little later."""
        from PySide6.QtCore import QTimer

        self._failures = 0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(lambda: self.check(after=self._schedule_next))
        self._timer.start(FIRST_CHECK_S * 1000)

    def _schedule_next(self, ok: bool) -> None:
        if ok or self._failures >= len(RETRY_AFTER_S):
            self._failures = 0
            delay = RECHECK_S
        else:
            delay = RETRY_AFTER_S[self._failures]
            self._failures += 1
        self._timer.start(delay * 1000)

    def _notify(self, version: str) -> None:
        """The window may be hidden in the tray: say so there too."""
        tray = getattr(self.window, "tray", None)
        if tray is None or self.window.isVisible() and not self.window.isMinimized():
            return
        try:
            tray.showMessage(
                "NOVA",
                f"Version {version} is available. Open NOVA to update.",
            )
        except Exception:  # no tray on this desktop
            pass

    def check(self, silent: bool = True, report=None, after=None) -> None:
        """Ask GitHub in the background. silent: say nothing unless there's an update.
        after(ok) is called when the check is done."""
        from dudecmd.update import client

        def done(offer, err):
            if after is not None:
                after(err is None)
            if err is not None:
                log.info("Update check failed: %s", err)
                if report:
                    report(f"Couldn't check for updates: {err}")
                return
            log.info("Checked for updates: %s", offer.version if offer else "up to date")
            skipped = self.service.config.get("updates", {}).get("skipped")
            if offer is None:
                if report:
                    report(f"You have the latest version ({__version__}).")
                return
            if silent and offer.version == skipped:
                return
            if self._downloading or "restart" in self._on:  # already on its way
                if report:
                    report(self.text.text())
                return
            new = self.offer is None or self.offer.version != offer.version
            self.offer = offer
            self.buttons["update"].setText("Update")
            if report:
                report(f"Version {offer.version} is available.")
            elif new:
                self._notify(offer.version)
            if offer.appimage is not None:  # Linux: the AppImage replaces itself
                self._show(
                    f"Version {offer.version} is available ({offer.size_text()}).",
                    ("notes", "update", "skip", "close"),
                )
            elif not system.IN_PLACE_UPDATES:  # Linux, not run as an AppImage
                self._show(
                    f"Version {offer.version} is available.",
                    ("notes", "installer", "skip", "close"),
                )
            elif offer.full_install_only:
                self._show(
                    f"Version {offer.version} is available. This update needs the full installer.",
                    ("notes", "installer", "close"),
                )
            else:
                self._show(
                    f"Version {offer.version} is available ({offer.size_text()}).",
                    ("notes", "update", "skip", "close"),
                )

        run_in_thread(client.check, done)

    # -- actions --
    def _notes(self) -> None:
        url = (self.offer.notes_url if self.offer else "") or f"https://github.com/{REPO}/releases"
        webbrowser.open(url)

    def _skip(self) -> None:
        if self.offer is not None:
            self.service.config.setdefault("updates", {})["skipped"] = self.offer.version
            from dudecmd.store.config import save_config

            save_config(self.service.config)
        self._on = ()
        self.hide()
        self.changed.emit()

    def _download(self) -> None:
        from dudecmd.update import client

        offer = self.offer
        if offer is None:
            return
        self._cancel = False
        self._downloading = True
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)
        self._show(f"Downloading version {offer.version}…", ("cancel",), progress=True)

        def progress(done: int, total: int) -> None:
            pct = int(done * 1000 / total) if total else 1000
            self._qt.call(lambda: self._progress(pct))

        linux = offer.appimage is not None

        def work():
            fetch = client.update_appimage if linux else client.download
            return fetch(offer, progress, cancelled=lambda: self._cancel)

        def done(result, err):
            self._downloading = False
            if err is not None:
                self.buttons["update"].setText("Try again")
                self._show(
                    f"The update didn't download: {err}",
                    ("update", "installer", "close"),
                )
                return
            if linux:
                self.appimage = result
                self._show(
                    f"Version {offer.version} is installed. Restart to start using it.",
                    ("restart", "close"),
                )
                return
            self.staged = result
            self._show(
                f"Version {offer.version} is ready. Restarting takes a few seconds.",
                ("restart", "on_exit", "close"),
            )

        run_in_thread(work, done)

    def _progress(self, value: int) -> None:
        self.bar.setValue(value)
        self.changed.emit()

    def _cancel_download(self) -> None:
        self._cancel = True

    def _prepare(self, restart: bool):
        from dudecmd.update import client

        root = client.install_root()
        if root is None or self.offer is None or self.staged is None:
            self._show("Updates only work in the installed app.", ("close",))
            return None
        try:
            return client.prepare(self.offer, self.staged, root, restart=restart), root
        except Exception as exc:  # disk full, permissions
            self._show(f"Couldn't get the update ready: {exc}", ("close",))
            return None

    def _restart(self) -> None:
        from dudecmd.update import client

        if self.appimage is not None:
            try:
                client.restart_appimage(self.appimage)
            except Exception as exc:
                self._show(f"Couldn't restart: {exc}. Close and reopen NOVA.", ("close",))
                return
            self.window.quit_app()
            return
        prepared = self._prepare(restart=True)
        if prepared is None:
            return
        pending, root = prepared
        try:
            client.launch_updater(pending, root)
        except Exception as exc:
            self._show(f"Couldn't start the updater: {exc}", ("close",))
            return
        self.window.quit_app()

    def _on_exit(self) -> None:
        prepared = self._prepare(restart=False)
        if prepared is None:
            return
        self.pending_on_exit = prepared
        self._show(
            f"Version {self.offer.version} installs when you close NOVA.",
            ("restart", "close"),
        )
        self.buttons["restart"].setText("Restart now instead")

    def apply_on_exit(self) -> None:
        """Called as the app quits: start the updater if the user chose that."""
        if self.pending_on_exit is None:
            return
        from dudecmd.update import client

        pending, root = self.pending_on_exit
        try:
            client.launch_updater(pending, root)
        except Exception as exc:
            log.warning("Couldn't start the updater at exit: %s", exc)
