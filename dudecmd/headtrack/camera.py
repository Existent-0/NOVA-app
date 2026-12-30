"""Opens the webcam and keeps the newest picture ready.

Cameras are slow and unreliable to start: in the game test one took 30 seconds to open
and hung in a mode it claimed to support. So every step here has a time limit, and when
a mode doesn't deliver pictures the next one is tried, ending with the plainest request
there is. The player never picks a mode.

A thread does the opening and the reading, so a camera that hangs can't hang the
tracker: the tracker sees `state` and carries on.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from dudecmd import system

STARTING, RUNNING, FAILED, STOPPED = "starting", "running", "failed", "stopped"


@dataclass(frozen=True)
class Mode:
    width: int = 640
    height: int = 480
    fps: int = 0  # 0: don't ask, take what the camera gives
    fourcc: str = ""  # "MJPG" lets most webcams reach their full frame rate

    def __str__(self) -> str:
        if not self.width:
            return "the camera's own mode"
        fps = f" at {self.fps} fps" if self.fps else ""
        return f"{self.width}x{self.height}{fps}{' ' + self.fourcc if self.fourcc else ''}"


# Tried in order. The tracker works on a 640x480 picture; more only costs time.
MODES = (Mode(fps=60, fourcc="MJPG"), Mode(fps=30), Mode(width=0, height=0))

NO_CAMERA = (
    "NOVA couldn't start that camera. Another app may be using it (turn FOIP off in Star "
    "Citizen), or it may need unplugging and plugging back in."
)


def find(index: int, name: str = "", device: str = "") -> int:
    """Where the player's camera is now. Its number changes when another camera is plugged
    in or taken out, so its ID is looked for first, then its name."""
    if not (name or device):
        return index
    cameras = system.list_cameras()
    if not cameras:
        return index  # this system can't say
    for i, (_name, d) in enumerate(cameras):
        if device and d == device:
            return i
    same = [i for i, (n, _d) in enumerate(cameras) if n == name]
    if same:
        return index if index in same else same[0]
    raise system.SystemProblem(
        f"{name or 'Your camera'} isn't connected. Plug it in, or pick another camera."
    )


def _open_capture(index: int):
    try:
        import cv2
    except ImportError as e:
        from dudecmd.headtrack.models import NEEDS

        raise system.SystemProblem(NEEDS) from e
    api = getattr(cv2, system.CAMERA_API, cv2.CAP_ANY)
    return cv2.VideoCapture(index, api)


def _apply(capture, mode: Mode) -> None:
    import cv2

    if mode.fourcc:
        capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*mode.fourcc))
    if mode.width:
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, mode.width)
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, mode.height)
    if mode.fps:
        capture.set(cv2.CAP_PROP_FPS, mode.fps)
    capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)


class Camera:
    """start(), then newest() for each picture, then stop().

    state is "starting" until pictures arrive steadily, then "running". "failed" means
    no mode worked; `problem` says what to tell the player.
    """

    def __init__(
        self,
        index: int = 0,
        modes=MODES,
        open_capture=_open_capture,
        apply_mode=_apply,
        open_limit: float = 45.0,  # the slowest camera seen took 30 s
        first_picture_limit: float = 6.0,
        steady_pictures: int = 8,
        steady_limit: float = 4.0,
        stall_limit: float = 3.0,
        clock=time.perf_counter,
    ):
        self.index, self.modes = index, tuple(modes)
        self._open_capture, self._apply_mode = open_capture, apply_mode
        self.open_limit, self.first_picture_limit = open_limit, first_picture_limit
        self.steady_pictures, self.steady_limit = steady_pictures, steady_limit
        self.stall_limit, self._clock = stall_limit, clock
        self.state, self.problem = STOPPED, ""
        self.mode: Mode | None = None
        self.notes: list[str] = []  # what happened while starting, for the log
        self._lock = threading.Lock()
        self._new = threading.Condition(self._lock)
        self._frame, self._frame_t, self._count, self._taken = None, 0.0, 0, 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -- for the tracker --

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self.state, self.problem = STARTING, ""
        self._thread = threading.Thread(target=self._run, name="headtrack-camera", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        with self._new:
            self._new.notify_all()
        if self._thread is not None:
            self._thread.join(timeout=2.0)  # a hung camera is left behind, not waited for
            self._thread = None
        self.state = STOPPED

    def newest(self, wait: float = 0.5):
        """(picture, its time) for a picture not handed out before, or None if none
        came within `wait` seconds. Older pictures are dropped, never queued."""
        with self._new:
            if self._count == self._taken and not self._stop.is_set():
                self._new.wait(wait)
            if self._count == self._taken or self._frame is None:
                return None
            self._taken = self._count
            return self._frame, self._frame_t

    # -- the thread --

    def _note(self, text: str) -> None:
        self.notes.append(text)

    def _open(self):
        """Open the camera, giving up after open_limit. The open call itself can't be
        interrupted, so it runs in a thread of its own that is left behind if it hangs."""
        box: dict = {}

        def work():
            try:
                box["capture"] = self._open_capture(self.index)
            except Exception as e:  # noqa: BLE001 (whatever the driver throws)
                box["error"] = e

        t = threading.Thread(target=work, name="headtrack-camera-open", daemon=True)
        started = self._clock()
        t.start()
        while t.is_alive() and self._clock() - started < self.open_limit:
            if self._stop.wait(0.05):
                return None
        if t.is_alive():
            self._note(f"The camera didn't open within {self.open_limit:.0f} s.")
            return None
        if isinstance(box.get("error"), system.SystemProblem):
            self.problem = str(box["error"])
            return None
        capture = box.get("capture")
        if capture is None or not capture.isOpened():
            self._note("The camera wouldn't open.")
            return None
        self._note(f"The camera opened in {self._clock() - started:.1f} s.")
        return capture

    def _publish(self, frame) -> None:
        with self._new:
            self._frame, self._frame_t = frame, self._clock()
            self._count += 1
            self._new.notify_all()

    def _try_mode(self, capture, mode: Mode) -> bool:
        """Pictures have to start within first_picture_limit and then keep coming."""
        self._apply_mode(capture, mode)
        started, got, first = self._clock(), 0, None
        while not self._stop.is_set():
            now = self._clock()
            if first is None and now - started > self.first_picture_limit:
                self._note(f"No picture in {mode} within {self.first_picture_limit:.0f} s.")
                return False
            if first is not None and now - first > self.steady_limit:
                self._note(f"Pictures in {mode} came too slowly.")
                return False
            ok, frame = capture.read()
            if not ok or frame is None:
                self._stop.wait(0.01)
                continue
            got += 1
            first = first if first is not None else self._clock()
            if got >= self.steady_pictures:
                self._publish(frame)
                return True
        return False

    def _run(self) -> None:
        while not self._stop.is_set():
            capture = self._open()
            if capture is None:
                break
            try:
                for mode in self.modes:
                    if self._stop.is_set():
                        return
                    if self._try_mode(capture, mode):
                        self.mode, self.state = mode, RUNNING
                        self._note(f"Using {mode}.")
                        break
                else:
                    break
                if not self._read_until_stalled(capture):
                    return
                # Pictures stopped coming. Start again from the top.
                self._note(f"The camera went quiet for {self.stall_limit:.0f} s. Restarting it.")
                self.state = STARTING
            finally:
                try:
                    capture.release()
                except Exception:  # noqa: BLE001, S110
                    pass
        if not self._stop.is_set():
            self.state, self.problem = FAILED, self.problem or NO_CAMERA

    def _read_until_stalled(self, capture) -> bool:
        """True when pictures stopped coming; False when asked to stop."""
        last = self._clock()
        while not self._stop.is_set():
            ok, frame = capture.read()
            if ok and frame is not None:
                last = self._clock()
                self._publish(frame)
            else:
                if self._clock() - last > self.stall_limit:
                    return True
                self._stop.wait(0.01)
        return False
