"""The tracker's loop, and the process it runs in.

    run()           camera -> models -> tracker -> the game. Runs until told to stop.
    HeadTracking    starts that loop in a process of its own while Star Citizen is
                    running, and stops it when the game closes, so the camera is only
                    ever on while it's being used.

The loop reports what it's doing a few times a second as a plain dict, which is what
the page will show. Pictures never leave the loop.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field

import numpy as np

from dudecmd import system
from dudecmd.headtrack import camera as cam
from dudecmd.headtrack import gate, shape, tracker

log = logging.getLogger(__name__)

STARTING_CAMERA = "Starting camera"
FINDING_CENTER = "Finding center"
TRACKING = "Tracking"
FACE_LOST = "Face lost"
HOLDING = "Holding"  # something is over part of the face
PAUSED = "Paused"  # the player switched head tracking off in the game
CAMERA_PROBLEM = "Camera problem"
STOPPED = "Stopped"

WORK_WIDTH = 640  # bigger pictures are shrunk to this before the models see them


@dataclass
class Settings:
    camera: int = 0
    camera_name: str = ""  # which camera that was, in case its number changes
    camera_id: str = ""
    profile: dict = field(default_factory=dict)  # shape.Profile fields that differ
    far_turns: bool = True
    boost: str = "auto"  # auto, on, off
    record: str = ""  # a file to write the trace to (angles only)
    preview: bool = False  # send small pictures and the face's points with each report
    paused: bool = False  # start with the view centered and the models resting
    learn: bool = True  # adjust the profile a little during play (gate.Learner)


@dataclass
class Parts:
    """The pieces the loop uses. Tests hand in stand-ins; play builds the real ones."""

    camera: object = None
    mesh: object = None
    far: object = None
    output: object = None
    boost: object = None
    show: object = None  # (picture, face or None, held) -> key pressed or "", for a preview
    bridges: bool = False  # start the Linux bridge; set when the real output is built


PICTURE_THREADS = 2


def _spare_the_cores() -> None:
    """OpenCV starts a thread for every core and keeps them awake between pictures. With
    32 of them that was most of what head tracking used, to save 3 ms a picture."""
    import cv2

    cv2.setNumThreads(PICTURE_THREADS)


def _build(settings: Settings, parts: Parts) -> Parts:
    from dudecmd.headtrack import models, output

    if parts.mesh is None and not models.installed(far_turns=False):
        raise system.SystemProblem(
            "The head tracking models aren't downloaded yet: python -m dudecmd.headtrack fetch"
        )
    index = settings.camera
    if parts.camera is None:  # before the models load: this can say no
        _spare_the_cores()
        index = cam.find(settings.camera, settings.camera_name, settings.camera_id)
    built = Parts(**{k: getattr(parts, k) for k in parts.__dataclass_fields__})
    built.mesh = built.mesh or models.FaceMesh()
    if built.far is None and settings.far_turns and models.installed():
        built.far = models.FarTurn()
    built.boost = built.boost or models.Boost(settings.boost)
    built.camera = built.camera or cam.Camera(index)
    if built.output is None:
        built.output, built.bridges = output.PoseOutput(), True
    return built


SEARCH_AFTER = 3.0  # seconds with no face before looking less often
SEARCH_EVERY = 0.2


def _gray(frame):
    """The green channel: close enough to brightness, and it costs nothing to take."""
    return frame[..., 1] if frame.ndim == 3 else frame


def _thumb(gray):
    """A tiny copy of the picture (about 40 by 30), for noticing that something moved."""
    h, w = gray.shape[:2]
    by, bx = h // 30, w // 40
    if by < 1 or bx < 1:
        return gray
    part = gray[: 30 * by, : 40 * bx]
    return part.reshape(30, by, 40, bx).mean(axis=(1, 3), dtype=np.float32)


PREVIEW_EVERY = 1 / 15  # seconds between pictures for the page
PREVIEW_WIDTH = 480


def _picture(frame, face) -> tuple[bytes, bytes]:
    """A small JPEG of what the tracker sees, and the face's points (x, y pairs from 0
    to 1, as float32 bytes) for drawing the mask. Sent to NOVA's own window only."""
    import cv2
    import numpy as np

    h, w = frame.shape[:2]
    small = cv2.resize(frame, (PREVIEW_WIDTH, round(h * PREVIEW_WIDTH / w)))
    ok, jpeg = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 70])
    points = b""
    if face is not None and face.points is not None:
        points = np.array([(p.x, p.y) for p in face.points], np.float32).tobytes()
    return (jpeg.tobytes() if ok else b""), points


def _shrink(frame):
    h, w = frame.shape[:2]
    if w <= WORK_WIDTH * 1.25:
        return frame
    import cv2

    return cv2.resize(frame, (WORK_WIDTH, round(h * WORK_WIDTH / w)), interpolation=cv2.INTER_AREA)


def run(
    settings: Settings | None = None,
    report=None,
    commands=None,
    parts: Parts | None = None,
    report_every: float = 0.25,
    clock=time.perf_counter,
) -> int:
    """The loop. report(dict) is called a few times a second. commands() returns the
    next thing asked of it, or None: "recenter", "find center", "stop", ("profile", {...}),
    ("preview", on) or ("paused", on)."""
    settings = settings or Settings()
    report = report or (lambda status: None)
    commands = commands or (lambda: None)
    try:
        p = _build(settings, parts or Parts())
    except system.SystemProblem as e:
        report({"state": CAMERA_PROBLEM, "problem": str(e)})
        return 1

    from dudecmd.headtrack import install, models, trace

    profile = shape.Profile.saved(settings.profile)
    track = tracker.Tracker(profile, tracker.FarTurns() if p.far is not None else None)
    cover = gate.Cover()
    idle = gate.Idle()
    learner = gate.Learner(profile) if settings.learn else None
    face, seen_t, searched = None, 0.0, -10.0  # seen_t: the last reading from either model
    recorder = trace.Recorder(settings.record) if settings.record else None
    status = {"state": STARTING_CAMERA, "view": (0.0, 0.0, 0.0), "source": "", "said": []}
    preview = settings.preview
    pictures, work, last_report, notes_told, t0, box = 0, 0.0, clock(), 0, None, None
    rested, far_box = False, None
    came: deque[float] = deque()  # when the newest pictures came
    paused, usual = settings.paused, getattr(p.output, "smoothing", 0.0)

    def tell(now: float) -> None:
        nonlocal pictures, work, last_report, notes_told
        # Over the last second and a half. One report covers a picture or two while the
        # page is open, which would read as 15 one moment and 30 the next.
        while came and now - came[0] > 1.5:
            came.popleft()
        span = came[-1] - came[0] if came else 0.0
        status["fps"] = (len(came) - 1) / span if span > 0 else 0.0
        status["ms"] = work / pictures if pictures else 0.0
        status["camera"] = str(p.camera.mode) if getattr(p.camera, "mode", None) else ""
        notes = getattr(p.camera, "notes", [])
        status["said"] += notes[notes_told:]
        notes_told = len(notes)
        status["game_reading"] = p.output.game_reading()
        report(dict(status))
        status["said"] = []
        pictures, work, last_report = 0, 0.0, now

    def tune() -> None:
        """The Smoothing slider works on both the filter and the output."""
        p.output.smoothing = usual * profile.steadiness

    tune()
    p.camera.start()
    p.output.start()
    bridge, bridge_checked = None, -10.0  # Linux: carries the poses into the game's Wine
    try:
        while True:
            if p.bridges and (bridge is None or bridge.poll() is not None):
                if clock() - bridge_checked >= 3.0:
                    bridge_checked = clock()
                    bridge = system.start_head_pose_bridge(install.game_folder())

            asked = commands()
            while asked is not None:
                if asked == "stop":
                    return 0
                if asked == "recenter":
                    track.recenter()
                elif isinstance(asked, tuple) and asked[0] == "profile":
                    for name, value in asked[1].items():
                        setattr(profile, name, value)
                    tune()
                    if track.shaper is not None:
                        track.shaper.retune()
                elif isinstance(asked, tuple) and asked[0] == "preview":
                    preview = bool(asked[1])
                elif isinstance(asked, tuple) and asked[0] == "paused":
                    paused = bool(asked[1])
                elif asked == "find center":
                    track.find_center()
                asked = commands()

            if p.camera.state == cam.FAILED:
                status.update(state=CAMERA_PROBLEM, problem=p.camera.problem)
                tell(clock())
                return 1
            got = p.camera.newest(report_every)
            now = clock()
            if got is None:
                if p.camera.state != cam.RUNNING:
                    status["state"] = STARTING_CAMERA
                if now - last_report >= report_every:
                    tell(now)
                continue

            frame, taken = got
            came.append(now)
            if paused and not preview:
                # Off in the game: the view is centered and nothing looks at the picture.
                # The camera stays ready, so switching back on is instant.
                p.output.set(0.0, 0.0, 0.0, track.frame_seconds)
                face, box, cover.retake = None, None, True
                status.update(
                    state=PAUSED, view=(0.0, 0.0, 0.0), lean=0.0, source="", resting=False
                )
                status.pop("picture", None)
                pictures += 1
                if now - last_report >= report_every:
                    tell(now)
                continue
            t0 = taken if t0 is None else t0
            t = taken - t0
            frame = _shrink(frame)
            light = models.brightness(frame)
            boosted = p.boost.wanted(light)
            if boosted:
                frame = p.boost.apply(frame)
            gray = _gray(frame)
            thumb = _thumb(gray)
            covered = False
            if face is not None and box is not None and track.shaper is not None:
                cover.lower, cover.upper = profile.cover_lower, profile.cover_upper
                cut = gate.bands(gray, box)
                covered = cut is not None and cover.check(t, cut)
            if covered:
                pass  # something is over the face: the models would only be fooled
            elif face is not None and idle.skip(t, thumb):
                pass  # the head is still and so is the picture: keep the last reading
            elif face is None and t - seen_t > SEARCH_AFTER and t - searched < SEARCH_EVERY:
                pass  # nobody there for a while: look for a face a few times a second
            else:
                searched = t
                face = p.mesh.find(frame, t)
                rested = False
            far_box = face.box if face is not None else far_box
            read_far = None
            if p.far is not None and far_box is not None and not rested:
                read_far = lambda f=frame, b=far_box: p.far.read(f, b)  # noqa: E731
            r = track.frame(
                t,
                face.rotation if face is not None else None,
                read_far,
                covered,
                face.distance if face is not None else None,
            )

            if r.source != tracker.NONE:
                seen_t = t
            if face is not None and not rested and (cover.retake or box is None):
                # Where the face is, for the next pictures' cover check. It stays put
                # while the head does, so the same patch of picture is compared.
                box, cover.retake = face.box, False
            if r.state != tracker.FINDING_CENTER:
                view = (0.0, 0.0, 0.0) if paused else (r.yaw, r.pitch, r.roll)
                p.output.set(*view, track.frame_seconds, 0.0 if paused else r.lean)
            if r.said:
                status["said"].append(r.said)
            fresh = not rested
            rested = True  # until the models run again
            if fresh:
                tracked = r.state == shape.TRACKING and r.source == tracker.MESH
                away = (face.distance or 0.0) if profile.lean > 0 and face is not None else 0.0
                idle.pose(t, r.raw if tracked else None, profile.noise, away)
                if learner is not None and tracked:
                    note = learner.add(t, r.raw)
                    if note:
                        status["said"].append(note)
                        status["adjusted"] = note
                        track.shaper.retune()
                    status["learned"] = dict(learner.learned)
            status.update(
                state=FINDING_CENTER
                if r.state == tracker.FINDING_CENTER
                else HOLDING
                if r.covered
                else FACE_LOST
                if r.state == shape.HOLDING
                else TRACKING,
                resting=idle.resting and not covered,
                cover=cover.changed,
                view=(r.yaw, r.pitch, r.roll),
                lean=r.lean,
                source=r.source,
                raw=r.raw,
                noise=profile.noise,
                light=light,
                boost=boosted,
            )
            status.pop("picture", None)
            due = now - last_report >= (PREVIEW_EVERY if preview else report_every)
            if preview and due:
                # Made for the report that takes it. On a clock of its own, a picture could
                # always fall between two reports, and the page never showed one.
                status["picture"], status["points"] = _picture(frame, face)
            ms = (clock() - now) * 1000
            pictures, work = pictures + 1, work + ms
            if recorder and r.state != tracker.FINDING_CENTER:
                recorder.add(t, r, light, ms)
            if p.show is not None:
                key = p.show(frame, face, r.state == shape.HOLDING)
                if key == "q":
                    return 0
                if key == "c":
                    track.recenter()
            if due:
                tell(now)
    finally:
        p.camera.stop()
        p.output.stop()  # the bridge ends by itself two seconds after this
        if recorder:
            recorder.close()
        for part in (p.mesh, p.far):
            close = getattr(part, "close", None)
            if close is not None:
                close()  # before Python shuts down, or the model complains on the way out
        report({"state": STOPPED, "learned": learner.finish() if learner else {}})


# -- in a process of its own --


def _child(conn, settings: dict) -> None:
    """The other end of HeadTracking: runs the loop, talking over a pipe."""

    def commands():
        try:
            return conn.recv() if conn.poll() else None
        except (EOFError, OSError):
            return "stop"  # NOVA went away: stop, so the camera doesn't stay on

    def report(status):
        try:
            conn.send(status)
        except (BrokenPipeError, OSError):
            pass

    try:
        run(Settings(**settings), report, commands)
    except Exception as e:  # noqa: BLE001 (tell NOVA, whatever it was)
        report({"state": CAMERA_PROBLEM, "problem": f"Head tracking stopped: {e}"})
    finally:
        conn.close()


_starting = threading.Lock()


def _start_quietly(process) -> None:
    """Start it without a console. Run from source, NOVA is python.exe, and a second
    python.exe opens a command window or fills NOVA's with the camera library's messages.
    pythonw.exe is the same Python without one. The installed app has no console."""
    from multiprocessing import spawn

    base = getattr(sys, "_base_executable", None) or sys.executable
    quiet = os.path.join(os.path.dirname(base), "pythonw.exe")
    if os.path.basename(base).lower() != "python.exe" or not os.path.isfile(quiet):
        process.start()
        return
    with _starting:
        before = spawn.get_executable()
        try:
            sys._base_executable = quiet  # what a virtual environment starts
            if sys.prefix == sys.base_prefix:
                spawn.set_executable(quiet)
            process.start()
        finally:
            sys._base_executable = base
            spawn.set_executable(before)


class _Process:
    def __init__(self, settings: Settings):
        import multiprocessing as mp

        ctx = mp.get_context("spawn")
        self._conn, theirs = ctx.Pipe()
        self._lock = threading.Lock()  # the page, hotkeys and stick buttons all send
        self._process = ctx.Process(
            target=_child, args=(theirs, asdict(settings)), name="nova-headtrack", daemon=True
        )
        _start_quietly(self._process)
        theirs.close()

    def send(self, command) -> None:
        try:
            with self._lock:
                self._conn.send(command)
        except (BrokenPipeError, OSError):
            pass

    def statuses(self) -> list[dict]:
        out = []
        try:
            while self._conn.poll():
                out.append(self._conn.recv())
        except (EOFError, OSError):
            pass
        return out

    def alive(self) -> bool:
        return self._process.is_alive()

    def stop(self, wait: float = 3.0) -> None:
        self.send("stop")
        self._process.join(wait)
        if self._process.is_alive():
            self._process.terminate()  # a hung camera driver: don't leave the camera on
        self.last = self.statuses()  # its parting words: what it learned this session
        try:
            with self._lock:
                self._conn.close()
        except OSError:  # seen once in testing: Windows said it was closed already
            log.warning("the head tracking process's connection was already closed")


def _check_child(conn) -> None:
    try:
        from mediapipe.tasks.python import vision

        from dudecmd.headtrack import models

        _spare_the_cores()
        picture = np.zeros((480, 640, 3), np.uint8)
        models.Boost("on").apply(picture)
        said = f"camera library loaded ({vision.FaceLandmarker.__name__})"
        if models.installed(far_turns=False):  # downloaded by the setup, not in the build
            mesh = models.FaceMesh()
            mesh.find(picture, 0.0)
            mesh.close()
            said += ", face model ran"
        conn.send((True, said))
    except BaseException as e:  # noqa: BLE001 (say what's missing from the build)
        conn.send((False, repr(e)))
    finally:
        conn.close()


def check(wait: float = 60.0) -> tuple[bool, str]:
    """For --self-test: head tracking's own process starts, and its libraries load there.
    Opens no camera."""
    import multiprocessing as mp

    ctx = mp.get_context("spawn")
    conn, theirs = ctx.Pipe()
    process = ctx.Process(target=_check_child, args=(theirs,), daemon=True)
    _start_quietly(process)
    theirs.close()
    try:
        return conn.recv() if conn.poll(wait) else (False, "its process didn't answer")
    except (EOFError, OSError):
        return False, "its process ended early"
    finally:
        process.join(5)
        if process.is_alive():
            process.terminate()
        conn.close()


class HeadTracking:
    """Runs the tracker while Star Citizen is running, or while the page is showing the
    camera (preview). Call tick() regularly, from one thread.

    Off means off: with the game closed and no preview there is no process, no camera
    and no models loaded.
    """

    def __init__(self, settings: Settings | None = None, game_running=None, spawn=_Process):
        self.settings = settings or Settings()
        self._game_running = game_running or system.game_running
        self._spawn = spawn
        self._process = None
        self.status: dict = {"state": STOPPED}
        self.said: list[str] = []  # everything the tracker has had to say, newest last
        self.preview = False
        self._failed = False  # ended by itself: wait for a reason to try again
        self.learned: dict = {}  # profile fields the tracker has adjusted, newest values

    @property
    def running(self) -> bool:
        return self._process is not None

    def set_preview(self, on: bool) -> None:
        if on != self.preview:
            self.preview = on
            self._failed = False  # the player opened the page: try the camera again
            if self._process is not None:
                self._process.send(("preview", on))

    def set_paused(self, on: bool) -> None:
        self.settings.paused = on
        if self._process is not None:
            self._process.send(("paused", on))

    def tick(self, game: bool | None = None) -> dict:
        """game: whether Star Citizen is running, if the caller already knows."""
        game = self._game_running() if game is None else game
        wanted = game or self.preview
        if wanted and self._process is None and not self._failed:
            self.settings.preview = self.preview
            self._process = self._spawn(self.settings)
            self.status = {"state": STARTING_CAMERA}
        elif self._process is not None and not wanted:
            self.stop()
        if self._process is not None:
            for status in self._process.statuses():
                self.said += status.get("said", [])
                self.learned.update(status.get("learned") or {})
                if status.get("state") == STOPPED and self.status.get("problem"):
                    continue  # keep what went wrong on show
                self.status = status
            if not self._process.alive():
                # It ended by itself: a camera problem. Don't restart it in a loop; the
                # next game start, or the player, tries again.
                if self.status.get("state") != CAMERA_PROBLEM:
                    self.status = {"state": STOPPED}
                self._process.stop(0)
                self._process = None
                self._failed = True
        if not wanted:
            self._failed = False
        return self.status

    def recenter(self) -> None:
        if self._process is not None:
            self._process.send("recenter")

    def find_center(self) -> None:
        """Measure the resting pose and the noise again, as at the start."""
        if self._process is not None:
            self._process.send("find center")

    def restart(self) -> None:
        """Stop, so the next tick starts it again with the settings as they are now."""
        self.stop()
        self._failed = False

    def set_profile(self, **changes) -> None:
        self.settings.profile.update(changes)
        if self._process is not None:
            self._process.send(("profile", changes))

    def stop(self) -> None:
        if self._process is not None:
            self._process.stop()
            for status in getattr(self._process, "last", []):
                self.learned.update(status.get("learned") or {})
            self._process = None
        self.status = {"state": STOPPED}
