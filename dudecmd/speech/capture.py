"""Microphone capture: 16 kHz mono, a 300 ms pre-roll, hold-to-talk clips.

The stream stays open so the pre-roll always holds the last 300 ms; that catches the
first syllable when the push-to-talk button goes down a little late. Audio lives only
in memory.
"""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

SAMPLE_RATE = 16_000
PRE_ROLL_S = 0.300
MIN_CLIP_S = 0.250
MAX_CLIP_S = 8.0
BLOCK = 480  # 30 ms


@dataclass(frozen=True)
class InputDevice:
    index: int
    name: str
    is_default: bool


def list_input_devices() -> list[InputDevice]:
    """Input devices on the preferred host API (WASAPI on Windows). Empty when the audio
    system can't be reached (on Linux, no PulseAudio or PipeWire running)."""
    try:
        import sounddevice as sd

        apis = sd.query_hostapis()
    except Exception:  # sounddevice raises its own PortAudioError, or OSError
        return []
    wanted = next(
        (i for i, a in enumerate(apis) if "WASAPI" in a["name"]),
        sd.default.hostapi,
    )
    default_in = apis[wanted]["default_input_device"]
    return [
        InputDevice(i, d["name"], i == default_in)
        for i, d in enumerate(sd.query_devices())
        if d["hostapi"] == wanted and d["max_input_channels"] > 0
    ]


def find_device(name: str | None) -> int | None:
    """Device index by (partial) name; None means the system default."""
    if not name:
        return None
    devices = list_input_devices()
    for d in devices:
        if d.name == name:
            return d.index
    for d in devices:
        if name.lower() in d.name.lower():
            return d.index
    return None


class ClipBuffer:
    """Pre-roll ring + current recording. Thread-safe; fed by the audio callback."""

    def __init__(self, rate: int = SAMPLE_RATE) -> None:
        self.rate = rate
        self._lock = threading.Lock()
        self._pre: deque[np.ndarray] = deque()
        self._pre_len = 0
        self._clip: list[np.ndarray] | None = None
        self._clip_len = 0
        self.level = 0.0  # RMS of the last block, 0..1, for a level meter
        self.blocks = 0  # blocks received; a stalled count means the device stopped
        # Open Mic: gets every block (on the audio thread). None when Open Mic is off.
        self.listener: Callable[[np.ndarray], None] | None = None

    def feed(self, block: np.ndarray) -> None:
        # Always copy: the audio library reuses one buffer for every callback, so keeping a
        # view would turn the whole clip into copies of the latest block.
        block = np.array(block, dtype=np.float32, copy=True).reshape(-1)
        self.level = float(np.sqrt(np.mean(block * block))) if block.size else 0.0
        self.blocks += 1
        with self._lock:
            if self._clip is not None:
                room = int(MAX_CLIP_S * self.rate) - self._clip_len
                if room > 0:
                    part = block[:room]
                    self._clip.append(part)
                    self._clip_len += part.size
            self._pre.append(block)
            self._pre_len += block.size
            limit = int(PRE_ROLL_S * self.rate)
            while self._pre and self._pre_len - self._pre[0].size >= limit:
                self._pre_len -= self._pre.popleft().size
        listener = self.listener
        if listener is not None:
            listener(block)

    def start(self) -> None:
        with self._lock:
            pre = np.concatenate(list(self._pre)) if self._pre else np.zeros(0, np.float32)
            pre = pre[-int(PRE_ROLL_S * self.rate) :]
            self._clip = [pre]
            self._clip_len = pre.size

    def stop(self) -> np.ndarray | None:
        """End the clip. None if it was too short (accidental tap)."""
        with self._lock:
            parts, self._clip = self._clip, None
        if not parts:
            return None
        audio = np.concatenate(parts)
        speech_len = audio.size - int(PRE_ROLL_S * self.rate)
        if speech_len < MIN_CLIP_S * self.rate:
            return None
        return audio[: int(MAX_CLIP_S * self.rate)]

    def snapshot(self) -> np.ndarray | None:
        """The clip so far, while recording (a copy). None when not recording."""
        with self._lock:
            parts = list(self._clip) if self._clip is not None else None
        return np.concatenate(parts) if parts else None

    @property
    def recording(self) -> bool:
        return self._clip is not None


class UtteranceDetector:
    """Open Mic: cuts the live stream into single utterances by loudness.

    An utterance starts when the level stays above the threshold for 90 ms and ends after
    0.6 s of quiet. The threshold follows the background noise (down quickly, up slowly).
    Anything over 4 s is talk, not a command, and is dropped. Audio is only held in memory
    until it is handed on.
    """

    START_BLOCKS = 3  # 90 ms above the threshold
    END_S = 0.6
    MAX_S = 4.0
    MIN_S = 0.25
    MIN_LEVEL = 0.005  # about -46 dBFS; some headset mics are quiet
    RATIO = 3.0  # this much louder than the background

    def __init__(
        self, rate: int = SAMPLE_RATE, block: int = BLOCK, end_s: float | None = None
    ) -> None:
        self.rate = rate
        self.block = block
        if end_s is not None:
            self.END_S = end_s  # Patient listening waits longer before deciding you're done
        self.noise = 0.0
        self._pre: deque[np.ndarray] = deque(maxlen=max(1, round(PRE_ROLL_S * rate / block)))
        self.reset()

    def reset(self) -> None:
        self._pre.clear()
        self._clip: list[np.ndarray] | None = None
        self._len = 0
        self._loud = 0
        self._quiet = 0
        self._too_long = False

    @property
    def threshold(self) -> float:
        return max(self.MIN_LEVEL, self.noise * self.RATIO)

    @property
    def active(self) -> bool:
        return self._clip is not None

    def feed(self, block: np.ndarray) -> np.ndarray | None:
        """Add one block; returns a finished utterance, or None."""
        level = float(np.sqrt(np.mean(block * block))) if block.size else 0.0
        thr = self.threshold
        if self._clip is None:
            self._pre.append(block)
            if level > thr:
                self._loud += 1
                if self._loud >= self.START_BLOCKS:
                    self._clip = list(self._pre)
                    self._len = sum(b.size for b in self._clip)
                    self._quiet = 0
            else:
                self._loud = 0
                if level < self.noise:
                    self.noise = level
                else:
                    self.noise = self.noise * 0.995 + level * 0.005
            return None
        if not self._too_long:
            self._clip.append(block)
            self._len += block.size
            if self._len > self.MAX_S * self.rate:
                self._too_long, self._clip = True, []
        self._quiet = self._quiet + 1 if level < thr * 0.6 else 0
        if self._quiet * self.block < self.END_S * self.rate:
            if self._too_long and self._len > 3 * self.MAX_S * self.rate:
                # Steady sound (music, game audio): raise the bar above it and start over.
                self.noise = max(self.noise, level / self.RATIO * 1.2)
                self.reset()
            elif self._too_long:
                self._len += block.size
            return None
        clip, too_long, quiet = self._clip, self._too_long, self._quiet
        self.reset()
        if too_long or not clip:
            return None
        audio = np.concatenate(clip)
        speech = audio.size - quiet * self.block - self._pre.maxlen * self.block
        if speech < self.MIN_S * self.rate:
            return None
        return audio


class Microphone:
    """Owns the input stream and a ClipBuffer."""

    def __init__(self, device: str | None = None) -> None:
        self.device_name = device
        self.buffer = ClipBuffer()
        self._stream = None
        self.opened_name = ""  # full name of the device actually opened
        self.fell_back = False  # the named device wasn't found; the default was used

    def open(self) -> None:
        import sounddevice as sd

        from dudecmd import system

        idx = find_device(self.device_name)
        if idx is None:
            self.fell_back = bool(self.device_name)
            idx = next((d.index for d in list_input_devices() if d.is_default), None)
        # WASAPI's auto-convert lets any Windows device open at 16 kHz. On Linux the
        # default device (PipeWire or PulseAudio) converts; a raw device might not, so
        # fall back to the default if the chosen one refuses 16 kHz.
        extra = sd.WasapiSettings(auto_convert=True) if system.IS_WINDOWS else None

        def callback(indata, frames, time_info, status):
            self.buffer.feed(indata[:, 0].copy())

        def open_stream(device):
            return sd.InputStream(
                device=device,
                channels=1,
                samplerate=SAMPLE_RATE,
                dtype="float32",
                blocksize=BLOCK,
                callback=callback,
                extra_settings=extra,
            )

        try:
            self._stream = open_stream(idx)
        except sd.PortAudioError:
            if system.IS_WINDOWS or idx is None:
                raise
            self.fell_back = True
            self._stream = open_stream(None)
        self._stream.start()
        self.opened_name = sd.query_devices(self._stream.device)["name"]

    def close(self) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
