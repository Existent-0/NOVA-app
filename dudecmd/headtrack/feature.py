"""Head tracking as a part of NOVA: what the service and the page talk to.

It reads the settings, points the game at the DLL, runs the tracker while Star Citizen is
running (or while the page shows the camera), watches the player's recenter button, and
reports one status dict that the page shows.

Everything slow (starting a process, looking for the game, the registry) happens on its
own thread, never on the window's.
"""

from __future__ import annotations

import importlib.util
import logging
import threading
import time

from dudecmd import system
from dudecmd.headtrack import install, models, recenter, worker

log = logging.getLogger(__name__)

DEFAULTS = {
    "enabled": False,
    "set_up": False,  # the wizard has been through once
    "camera": 0,
    "camera_name": "",
    "camera_id": "",
    "boost": "auto",  # auto, on, off
    "far_turns": True,
    "keep_settings": False,  # stop NOVA adjusting the profile during play
    "overlay_notes": True,  # say on the Command Overlay when tracking stops and resumes
    "follow_game_key": True,  # pause and resume with the game's own on/off key
    "profile": {},  # shape.Profile fields that differ from the defaults
}

NO_LIBRARY = "This copy of NOVA doesn't include the camera library head tracking needs."
NO_MODELS = "Head tracking needs two small model files. Download them to start."
OPENTRACK = "opentrack is running and uses the same connection to the game. Close it first."
LOST = "Head tracking can't see your face. The view is centered until it can."
BACK = "Head tracking is back."
PAUSED = "Head tracking is paused."
RESUMED = "Head tracking is on."
# Paused this long, the camera closes too. Until then switching back on is instant.
CAMERA_OFF_AFTER = 60.0
MARK_AFTER = 3.0  # seconds lost before the overlay says so: the same as easing to center
NOT_READING = (
    "Star Citizen isn't reading head tracking yet. Restart the game, then set Head "
    "Tracking Source to TrackIR in its options."
)


def library_installed() -> bool:
    return importlib.util.find_spec("mediapipe") is not None


def settings_from(cfg: dict) -> worker.Settings:
    return worker.Settings(
        camera=int(cfg.get("camera", 0)),
        camera_name=str(cfg.get("camera_name") or ""),
        camera_id=str(cfg.get("camera_id") or ""),
        profile=dict(cfg.get("profile") or {}),
        far_turns=bool(cfg.get("far_turns", True)),
        boost=str(cfg.get("boost", "auto")),
        learn=not cfg.get("keep_settings"),
    )


class Feature:
    def __init__(self, service, spawn=None, game_running=None, tick_seconds: float = 0.25):
        self.service = service
        self._game_running = game_running or system.game_up
        self._tick_seconds = tick_seconds
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.enabled = False
        self.preview = False
        self.status: dict = {"state": worker.STOPPED, "enabled": False}
        self.tracker = worker.HeadTracking(
            game_running=self._game_running, **({"spawn": spawn} if spawn else {})
        )
        self.watch = recenter.RecenterWatch(self.recenter)
        self.watch.stick_number = self._stick_number
        self.on_off = recenter.RecenterWatch(self._game_key, recenter.ON_OFF)
        self.on_off.stick_number = self._stick_number
        self._listening_sticks = False
        self.paused = False  # switched off with the game's own key
        self._paused_at = 0.0
        self._pause_said = ""  # a line for the overlay, on the next tick
        self._download: str = ""
        self._setup: str = ""
        self._game = False
        self._game_checked = -10.0
        self._tracking_since: float | None = None
        self._last_machine = None
        self._lost_since: float | None = None
        self._marked = False

    # -- from the service --

    def config(self) -> dict:
        return {**DEFAULTS, **(self.service.config.get("head_tracking") or {})}

    def apply(self) -> None:
        """The settings changed, or NOVA just started."""
        cfg = self.config()
        with self._lock:
            self.enabled = bool(cfg["enabled"])
            new = settings_from(cfg)
            old = self.tracker.settings
            new.paused = self.paused
            camera = (new.camera, new.camera_name, new.camera_id)
            machine = (camera, new.far_turns, new.boost, new.learn)
            if self._last_machine is not None and machine != self._last_machine:
                self.tracker.settings = new
                self.tracker.restart()  # these are read when the process starts
            elif new.profile != old.profile:
                self.tracker.set_profile(**_changes(old.profile, new.profile))
            self.tracker.settings = new
            self._last_machine = machine
        self.refresh_binds()
        if self.enabled or self.preview:
            self._start_thread()
        self._wake.set()

    def refresh_binds(self, index=None) -> None:
        """Read the player's recenter binding from the game's binds."""
        index = index if index is not None else getattr(self.service, "index", None)
        keys, sticks = recenter.binds_for(index)
        self.watch.set_binds(keys, sticks)
        if self.config()["follow_game_key"]:
            self.on_off.set_binds(*recenter.binds_for(index, recenter.ON_OFF))
        else:
            self.on_off.set_binds([], [])
        listening = self.enabled or self.preview  # setup asks for a press before it's on
        source = getattr(self.service, "source", None)
        if source is not None:
            source.observer = self._key_event if listening and (keys or self.on_off.keys) else None
        want_sticks = listening and bool(sticks or self.on_off.sticks)
        if want_sticks != self._listening_sticks:
            from dudecmd.triggers.joystick import JoystickHub

            hub = JoystickHub.shared()
            if want_sticks:
                hub.add_input_listener(self._stick_event)
            else:
                hub.remove_input_listener(self._stick_event)
            self._listening_sticks = want_sticks

    def _key_event(self, e) -> None:
        self.watch.key_event(e)
        self.on_off.key_event(e)

    def _stick_event(self, stick: tuple, token: str, down: bool) -> None:
        self.watch.stick_event(stick, token, down)
        self.on_off.stick_event(stick, token, down)

    def _game_key(self) -> None:
        """The game's on/off key. The game can't say whether head tracking is on, so NOVA
        follows the presses the game sees: the ones made while it's in front."""
        if self.enabled and self._game and system.game_focused() is not False:
            self.set_paused(not self.paused)

    def set_paused(self, on: bool) -> None:
        """Paused: the view is centered and the models rest. The camera closes later."""
        with self._lock:
            if on == self.paused:
                return
            self.paused, self._paused_at = on, time.monotonic()
            self._pause_said = PAUSED if on else RESUMED
            self.tracker.set_paused(on)
        self._wake.set()

    def on_off_binds(self) -> list[str]:
        return self.on_off.describe(getattr(self.service, "index", None))

    def recenter_binds(self) -> list[str]:
        return self.watch.describe(getattr(self.service, "index", None))

    def shutdown(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        with self._lock:
            self.tracker.stop()
            self._keep_learned(0.0, force=True)

    # -- from the page --

    def set_preview(self, on: bool) -> None:
        """Show the camera on the page, whether or not the game is running."""
        self.preview = on
        with self._lock:
            self.tracker.set_preview(on)
        self.refresh_binds()
        if on:
            self._start_thread()
        self._wake.set()

    def recenter(self) -> None:
        with self._lock:
            self.tracker.recenter()

    def find_center(self) -> None:
        with self._lock:
            self.tracker.find_center()

    def set_profile(self, **changes) -> None:
        """Try a profile change live, without saving it (the sliders, the wizard)."""
        with self._lock:
            self.tracker.set_profile(**changes)

    def download(self) -> None:
        """Fetch the model files, then start."""
        if self._download:
            return
        self._download = "Starting the download."

        def work():
            try:
                models.fetch(say=lambda text: setattr(self, "_download", text))
                self._download = ""
                with self._lock:
                    self.tracker.restart()
            except (system.SystemProblem, OSError) as e:
                self._download = ""
                self._setup = (
                    str(e)
                    if isinstance(e, system.SystemProblem)
                    else ("The download didn't finish. Check your connection and try again.")
                )
            self._wake.set()

        threading.Thread(target=work, name="headtrack-download", daemon=True).start()
        self._start_thread()

    def remove(self) -> str | None:
        """Put the game's TrackIR setting back the way it was before NOVA."""
        try:
            return install.remove()
        except system.SystemProblem as e:
            self._setup = str(e)
            return None

    # -- the thread --

    def _start_thread(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="headtrack", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # noqa: BLE001 (a bad tick must not end head tracking)
                log.exception("head tracking tick failed")
            if not (self.enabled or self.preview or self.tracker.running):
                break  # nothing to do until apply() or the page starts it again
            fast = self.preview and self.tracker.running
            # Nothing to follow while no camera runs: the game is only looked for every 2 s.
            rest = self._tick_seconds if self.tracker.running else self._tick_seconds * 4
            self._wake.wait(1 / 20 if fast else rest)
            self._wake.clear()

    def tick(self, now: float | None = None) -> dict:
        """One look at everything. The thread calls this; tests call it directly."""
        now = time.monotonic() if now is None else now
        if now - self._game_checked >= 2.0:
            self._game_checked = now
            self._game = bool(self._game_running())
            self._slow_checks()
        missing = self._missing()
        with self._lock:
            if self.paused and not self._game:
                self.paused = False  # the next game starts with head tracking on
                self._pause_said = ""
                self.tracker.set_paused(False)
            idle = self.paused and time.monotonic() - self._paused_at >= CAMERA_OFF_AFTER
            play = self.enabled and self._game and not idle
            wanted = play or self.preview
            if missing or not wanted:
                if self.tracker.running:
                    self.tracker.stop()
                    self._keep_learned(now, force=True)
                tracked = {"state": worker.STOPPED}
            else:
                tracked = self.tracker.tick(game=play)
        tracking = tracked.get("state") in (worker.TRACKING, worker.FACE_LOST, worker.HOLDING)
        self._keep_learned(now)
        if not tracking or tracked.get("game_reading") or not self._game:
            self._tracking_since = None
        elif self._tracking_since is None:
            self._tracking_since = now
        not_reading = self._tracking_since is not None and now - self._tracking_since > 15.0
        marker = self._marker(now, tracked)
        status = {
            **tracked,
            "enabled": self.enabled,
            "game": self._game,
            "missing": missing,
            "download": self._download,
            "setup": self._setup,
            "installed": self._installed,
            "opentrack": self._opentrack,
            "not_reading": not_reading,
            "marker": marker,
            "paused": self.paused,
            "note": self._note(missing, not_reading, tracked),
        }
        self.status = status
        emit = getattr(self.service, "_emit", None)
        if emit is not None:
            emit(self.service.on_headtrack, status)
        return status

    _installed = False
    _opentrack = False
    _learned_saved = 0.0

    def _keep_learned(self, now: float, force: bool = False) -> None:
        """Save what the tracker has adjusted during play, now and then."""
        learned = self.tracker.learned
        if not learned or (not force and now - self._learned_saved < 60.0):
            return
        self._learned_saved = now
        section = self.service.config.get("head_tracking")
        if not isinstance(section, dict) or section.get("keep_settings"):
            return
        profile = dict(section.get("profile") or {})
        if all(profile.get(k) == v for k, v in learned.items()):
            return
        profile.update(learned)
        section["profile"] = profile
        self.tracker.settings.profile.update(learned)  # already in the tracker
        try:
            from dudecmd.store.config import save_config

            save_config(self.service.config)
        except OSError:
            log.exception("couldn't save what head tracking learned")

    def _slow_checks(self) -> None:
        """Every couple of seconds: is the game pointed at NOVA's DLL, is opentrack up."""
        try:
            self._opentrack = bool(system.opentrack_running())
        except OSError:
            self._opentrack = False
        if not self.enabled:
            return
        try:
            self._installed = install.installed()
            if not self._installed:
                install.install()
                self._installed = True
            self._setup = ""
        except system.SystemProblem as e:
            self._installed, self._setup = False, str(e)

    def _marker(self, now: float, tracked: dict) -> str:
        """A line for the Command Overlay, on the tick where something changed while the
        game is running: the face has been gone a while, the camera failed, or tracking
        is back. A sip or a glance away says nothing."""
        if not (self.enabled and self._game and self.config()["overlay_notes"]):
            self._lost_since, self._marked = None, False
            self._pause_said = ""
            return ""
        if self._pause_said:
            said, self._pause_said = self._pause_said, ""
            self._lost_since, self._marked = None, False
            return said
        state = tracked.get("state")
        if state in (worker.FACE_LOST, worker.CAMERA_PROBLEM):
            if self._lost_since is None:
                self._lost_since = now
            wait = 0.0 if state == worker.CAMERA_PROBLEM else MARK_AFTER
            if not self._marked and now - self._lost_since >= wait:
                self._marked = True
                return tracked.get("problem") or LOST
        elif state == worker.TRACKING:
            self._lost_since = None
            if self._marked:
                self._marked = False
                return BACK
        return ""

    def _missing(self) -> str:
        if not library_installed():
            return "library"
        if not models.installed(far_turns=False):
            return "models"
        return ""

    def _note(self, missing: str, not_reading: bool, tracked: dict) -> str:
        """The one thing most worth telling the player right now."""
        if missing == "library":
            return NO_LIBRARY
        if self._download:
            return self._download
        if missing == "models":
            return NO_MODELS
        if tracked.get("problem"):
            return tracked["problem"]
        if self._opentrack:
            return OPENTRACK
        if self.enabled and self._setup:
            return self._setup
        if not_reading:
            return NOT_READING
        return ""

    def _stick_number(self, stick: tuple) -> int | None:
        """Which of the game's sticks (js1, js2...) a physical stick is."""
        from pathlib import Path

        from dudecmd.binds import devices
        from dudecmd.importer.channel import ACTIONMAPS_REL
        from dudecmd.triggers.joystick import JoystickHub

        channel = self.service.config.get("active_channel")
        if not channel:
            return None
        try:
            game = devices.game_sticks(Path(channel) / ACTIONMAPS_REL)
            connected = [devices.SdlStick(*c) for c in JoystickHub.shared().table.connected()]
            match = devices.game_stick_for(devices.SdlStick(*stick), connected, game)
        except Exception:  # noqa: BLE001 (a stick we can't place just doesn't match)
            return None
        return match.stick.instance if match else None


def _changes(old: dict, new: dict) -> dict:
    """What to send the tracker so its profile goes from old to new: changed values, and
    the default for anything that was taken out."""
    from dudecmd.headtrack import shape

    defaults = shape.Profile()
    out = {k: v for k, v in new.items() if old.get(k) != v}
    for k in old:
        if k not in new:
            out[k] = getattr(defaults, k)
    return out
