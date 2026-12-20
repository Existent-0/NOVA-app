"""Recordings of the telemetry stream, in the SDK's capture format: each frame is its length
as a varint followed by the encoded TelemetryStreamResponse, with no header. CIG's
Telemetry Viewer and test tools read the same files.

A recording is only ever made on purpose by the player (tools/record_telemetry.py). By
default the player's handle and aUEC balance are blanked as frames are written.
"""

from __future__ import annotations

from pathlib import Path
from typing import BinaryIO

from dudecmd.telemetry.schema import api_pb2

SUFFIX = ".sctelemetry"


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def scrub(frame: api_pb2.TelemetryStreamResponse) -> api_pb2.TelemetryStreamResponse:
    """A copy without what identifies the player: handle and balance."""
    out = api_pb2.TelemetryStreamResponse()
    out.CopyFrom(frame)
    if out.HasField("actor"):
        out.actor.state.player_name = ""
        out.actor.state.uec_balance = 0
    return out


def write_frame(f: BinaryIO, frame: api_pb2.TelemetryStreamResponse) -> None:
    data = frame.SerializeToString()
    f.write(_varint(len(data)) + data)


def write(path: Path, frames) -> None:
    with open(path, "wb") as f:
        for frame in frames:
            write_frame(f, frame)


def read(path: Path) -> list[api_pb2.TelemetryStreamResponse]:
    """Every frame in a recording. ValueError if it's cut short or isn't one."""
    data = Path(path).read_bytes()
    frames, pos = [], 0
    while pos < len(data):
        n = shift = 0
        while True:
            if pos >= len(data) or shift > 63:
                raise ValueError(f"recording frame {len(frames)} is cut short")
            b = data[pos]
            pos += 1
            n |= (b & 0x7F) << shift
            shift += 7
            if not b & 0x80:
                break
        if pos + n > len(data):
            raise ValueError(f"recording frame {len(frames)} is cut short")
        frame = api_pb2.TelemetryStreamResponse()
        try:
            frame.ParseFromString(data[pos : pos + n])
        except Exception as exc:  # protobuf's DecodeError
            raise ValueError(f"recording frame {len(frames)} isn't a telemetry frame") from exc
        frames.append(frame)
        pos += n
    return frames


class Recorder:
    """Appends frames to a recording as they arrive. Thread-safe enough for one writer."""

    def __init__(self, path: Path, *, keep_identity: bool = False) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.keep_identity = keep_identity
        self.frames = 0
        self._f = open(self.path, "wb")

    def add(self, frame: api_pb2.TelemetryStreamResponse) -> None:
        if self._f is None:
            return
        write_frame(self._f, frame if self.keep_identity else scrub(frame))
        self.frames += 1

    def close(self) -> None:
        if self._f is not None:
            self._f.close()
            self._f = None
