"""Recorded head movement: one row per camera picture, numbers only, never a picture.

A CSV with at least these columns: t (seconds), state (1 when the head was read),
raw_yaw, raw_pitch and raw_roll (degrees from the player's center). Newer recordings
also say which model read each picture (source: mesh, far or nothing). Recordings replay
through shape.py exactly, in tests and into the game (python -m dudecmd.headtrack replay).
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from dudecmd.headtrack import shape


@dataclass(frozen=True)
class Frame:
    t: float
    tracked: bool
    yaw: float = 0.0
    pitch: float = 0.0
    roll: float = 0.0
    source: str = ""  # which model read it, where the recording says

    def rotation(self) -> np.ndarray | None:
        """What the tracker would have handed the shaper for this picture."""
        if not self.tracked:
            return None
        return shape.rotation_from_angles(self.yaw, self.pitch, self.roll)


def load(path: Path) -> list[Frame]:
    with open(path, newline="", encoding="utf-8") as f:
        return [
            Frame(
                float(r["t"]),
                r["state"] == "1",
                float(r["raw_yaw"]),
                float(r["raw_pitch"]),
                float(r.get("raw_roll") or 0.0),
                r.get("source") or "",
            )
            for r in csv.DictReader(f)
        ]


COLUMNS = ("t", "state", "raw_yaw", "raw_pitch", "raw_roll", "yaw", "pitch", "roll", "source")


class Recorder:
    """Writes a trace as the tracker runs. Angles only."""

    def __init__(self, path: Path):
        self._file = open(path, "w", newline="", encoding="utf-8")  # noqa: SIM115
        self._rows = csv.writer(self._file)
        self._rows.writerow([*COLUMNS, "brightness", "ms"])

    def add(self, t: float, result, brightness: float, ms: float) -> None:
        self._rows.writerow(
            [
                f"{t:.4f}",
                result.state,
                *(f"{v:.3f}" for v in result.raw),
                f"{result.yaw:.3f}",
                f"{result.pitch:.3f}",
                f"{result.roll:.3f}",
                result.source,
                f"{brightness:.0f}",
                f"{ms:.2f}",
            ]
        )

    def close(self) -> None:
        self._file.close()


@dataclass
class Summary:
    pictures: int = 0
    seconds: float = 0.0
    unread: int = 0  # pictures neither model could read
    by_far_model: int = 0
    gaps: int = 0  # runs of unread pictures
    freezes: int = 0  # gaps longer than a quarter second: the view stood still
    longest_gap: float = 0.0

    def lines(self) -> list[str]:
        fps = self.pictures / self.seconds if self.seconds > 0 else 0.0
        share = 100.0 * self.unread / self.pictures if self.pictures else 0.0
        return [
            f"{self.pictures} pictures in {self.seconds:.0f} s ({fps:.1f} a second)",
            f"head not read in {self.unread} of them ({share:.2f}%), in {self.gaps} gaps",
            f"read by the far-turn model: {self.by_far_model}",
            f"view frozen for over a quarter second: {self.freezes} times",
            f"longest gap: {self.longest_gap:.2f} s",
        ]


def summarize(frames: list[Frame], freeze_after: float = 0.25) -> Summary:
    """What a lost face cost in a recording: how often and for how long."""
    s = Summary(pictures=len(frames))
    if not frames:
        return s
    s.seconds = frames[-1].t - frames[0].t
    gap_from: float | None = None
    for i, f in enumerate(frames):
        if f.tracked:
            s.by_far_model += f.source == "far"
        else:
            s.unread += 1
            if gap_from is None:
                gap_from = frames[i - 1].t if i else f.t
                s.gaps += 1
        if gap_from is not None and (f.tracked or i == len(frames) - 1):
            length = f.t - gap_from
            s.longest_gap = max(s.longest_gap, length)
            s.freezes += length > freeze_after
            gap_from = None
    return s
