"""Hands the view to the game through the shared memory opentrack's NPClient64.dll reads.

The game loads that DLL at startup (see install.py) and asks it for the head pose on its
own schedule. The DLL reads the pose from a small block of shared memory, and this module
keeps that block filled. A webcam gives 15 to 60 poses a second, so a thread writes about
250 times a second and smooths between camera frames.

The layout is opentrack's (FTHeap in its freetrackclient), checked against the real DLL
in the game: tools/headtrack_spike/results/REPORT.md.
"""

from __future__ import annotations

import math
import struct
import threading
import time

from dudecmd import system

SIZE = 108
DATA_ID_AT = 0  # counts up with each write
ANGLES_AT = 12  # yaw, pitch, roll: three floats, radians
Z_AT = 32  # after x and y, in millimeters: farther from the screen is positive
GAME_AT = 92  # the DLL writes the game's ID here when the game registers
KEY_AT = 96  # the key the game expects poses scrambled with
CONFIRMED_AT = 104  # we write the ID here once the key is in place
STAR_CITIZEN = 3450
KEY = bytes([0x34, 0x4E, 0xCE, 0xF4, 0xA2, 0xB4, 0xC6, 0x3E])
# The DLL treats a pose of exactly zero as "not tracking", so a centered head is
# written as a hair off zero.
NEARLY_ZERO = 1e-6

SMOOTHING = 0.035  # seconds, in each of two stages. 0.07 felt slow in the game
# Each stage also lasts at least this much of the time between camera pictures. Two
# stages of it hide the steps of a slow camera; a whole one each only added delay.
OF_A_FRAME = 0.7
WRITES_A_SECOND = 250


def prepare(memory) -> None:
    """The key first, then the ID that makes the DLL read it."""
    memory[KEY_AT : KEY_AT + len(KEY)] = KEY
    struct.pack_into("<i", memory, CONFIRMED_AT, STAR_CITIZEN)


def write_pose(
    memory, yaw: float, pitch: float, roll: float, count: int = 0, lean: float = 0.0
) -> None:
    """Degrees in NOVA's own sense (right, up and right-ear-down are positive), and lean in
    centimeters toward the screen. The TrackIR interface has all four the other way round."""
    struct.pack_into(
        "<3f",
        memory,
        ANGLES_AT,
        -math.radians(yaw) or NEARLY_ZERO,
        -math.radians(pitch),
        -math.radians(roll),
    )
    struct.pack_into("<f", memory, Z_AT, -10.0 * lean)
    struct.pack_into("<I", memory, DATA_ID_AT, count & 0x7FFFFFFF)


def clear(memory) -> None:
    """Exactly zero: the DLL reports no tracking and the game centers the view."""
    struct.pack_into("<3f", memory, ANGLES_AT, 0.0, 0.0, 0.0)
    struct.pack_into("<f", memory, Z_AT, 0.0)


def game_reading(memory) -> bool:
    """Star Citizen has loaded the DLL and registered with it."""
    return struct.unpack_from("<i", memory, GAME_AT)[0] == STAR_CITIZEN


class Smoother:
    """Two one-pole stages in a row. One stage alone leaves a corner at every camera
    frame; two give a view that starts and stops moving gently."""

    def __init__(self):
        self.first = [0.0, 0.0, 0.0, 0.0]  # yaw, pitch, roll, lean
        self.value = [0.0, 0.0, 0.0, 0.0]

    def step(self, goal, dt: float, seconds: float) -> list[float]:
        g = 1.0 - math.exp(-dt / seconds) if seconds > 0 and dt > 0 else 1.0
        for i in range(4):
            self.first[i] += (goal[i] - self.first[i]) * g
            self.value[i] += (self.first[i] - self.value[i]) * g
        return self.value

    def at_rest(self, within: float = 0.05) -> bool:
        return all(abs(v) < within for v in self.value)


class PoseOutput:
    """Start it, give it each shaped pose with set(), and stop it when done.

        with PoseOutput() as out:
            out.set(yaw, pitch, roll)

    Stopping eases the view back to center first, so it's never left off to one side.
    """

    def __init__(self, memory=None, smoothing: float = SMOOTHING):
        self._memory = memory if memory is not None else system.head_pose_memory()
        self.smoothing = smoothing
        self._goal = (0.0, 0.0, 0.0, 0.0)
        self._frame_seconds = 0.0
        self._smoother = Smoother()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.writes = 0

    def set(
        self,
        yaw: float,
        pitch: float,
        roll: float = 0.0,
        frame_seconds: float = 0.0,
        lean: float = 0.0,
    ):
        """The newest view, in degrees, and lean in centimeters. frame_seconds is the
        time between camera frames: the smoothing follows it, so a slow camera doesn't
        show as steps."""
        self._goal = (yaw, pitch, roll, lean)
        self._frame_seconds = frame_seconds

    def view(self) -> tuple[float, float, float]:
        """What the game is being given right now."""
        return tuple(self._smoother.value[:3])

    def game_reading(self) -> bool:
        return game_reading(self._memory)

    def start(self) -> None:
        if self._thread is not None:
            return
        prepare(self._memory)
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="headtrack-output", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._thread is None:
            return
        self._stop.set()
        self._thread.join(timeout=2.0)
        self._thread = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()

    def step(self, dt: float) -> None:
        """One write. The thread calls this; tests call it with their own clock."""
        seconds = max(self.smoothing, OF_A_FRAME * self._frame_seconds)
        yaw, pitch, roll, lean = self._smoother.step(self._goal, dt, seconds)
        self.writes += 1
        write_pose(self._memory, yaw, pitch, roll, self.writes, lean)

    def _run(self) -> None:
        pause = 1.0 / WRITES_A_SECOND
        last = time.perf_counter()
        ending = None
        while True:
            now = time.perf_counter()
            if self._stop.is_set():
                # Ease to center, then let go. Half a second at most.
                if ending is None:
                    ending = now
                    self._goal = (0.0, 0.0, 0.0, 0.0)
                if self._smoother.at_rest() or now - ending > 0.5:
                    break
            self.step(now - last)
            last = now
            time.sleep(pause)
        clear(self._memory)
