"""Turn recorded voice lines into pack clips: decode, split, trim, level, write.

Used by tools/voice_lines.py when importing audio made outside the app (ElevenLabs or
your own recordings). Nothing here runs while the app is in use.
"""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

RATE = 48_000
TARGET_LUFS = -16.0
PEAK_LIMIT = 10 ** (-1.0 / 20)  # -1 dBFS
FRAME_S = 0.02


def decode(path: Path, rate: int = RATE) -> np.ndarray:
    """A WAV, MP3, OGG or FLAC file as mono float32 at ``rate``."""
    from dudecmd.feedback.audiofile import read, resample

    audio, src = read(path)
    return resample(audio.mean(axis=1), src, rate) if len(audio) else np.zeros(0, np.float32)


def _frame_db(audio: np.ndarray, rate: int) -> np.ndarray:
    n = max(1, int(FRAME_S * rate))
    frames = audio[: len(audio) // n * n].reshape(-1, n) if len(audio) >= n else audio[None]
    rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1))
    return 20 * np.log10(np.maximum(rms, 1e-9))


def _silence_db(audio: np.ndarray, rate: int) -> float:
    """Threshold for "silence": 40 dB under the loud parts, never above -45 dBFS."""
    db = _frame_db(audio, rate)
    loud = np.percentile(db, 95) if db.size else -90.0
    return min(loud - 40.0, -45.0)


def _gaps(audio: np.ndarray, rate: int) -> list[tuple[int, int]]:
    """Quiet runs between sounds, as (start frame, end frame)."""
    quiet = _frame_db(audio, rate) < _silence_db(audio, rate)
    gaps, i = [], 0
    while i < len(quiet):
        if quiet[i]:
            j = i
            while j < len(quiet) and quiet[j]:
                j += 1
            if i > 0 and j < len(quiet):  # not the lead-in or the tail
                gaps.append((i, j))
            i = j
        else:
            i += 1
    return gaps


def split_on_silence(
    audio: np.ndarray, rate: int = RATE, min_gap_s: float = 0.8, expected: int | None = None
) -> list[np.ndarray]:
    """Cut a long take into lines.

    With ``expected`` (the number of lines in the script), cut at the ``expected - 1``
    longest pauses: the breaks put between lines are longer than the pauses a voice makes
    inside a line ("Copy. Executing."), even when both are long. Without it, cut at every
    pause of at least ``min_gap_s``.
    """
    if audio.size == 0:
        return []
    gaps = _gaps(audio, rate)
    if expected is not None and expected > 1 and len(gaps) >= expected - 1:
        chosen = sorted(sorted(gaps, key=lambda g: g[1] - g[0], reverse=True)[: expected - 1])
    else:
        min_frames = max(1, round(min_gap_s / FRAME_S))
        chosen = [g for g in gaps if g[1] - g[0] >= min_frames]
    n = int(FRAME_S * rate)
    cuts = [(a + b) // 2 * n for a, b in chosen]
    bounds = [0, *cuts, len(audio)]
    parts = [audio[a:b] for a, b in zip(bounds, bounds[1:], strict=False)]
    return [p for p in (trim(p, rate) for p in parts) if p.size]


def split_margin(audio: np.ndarray, expected: int, rate: int = RATE) -> float:
    """How clearly the line breaks stand out: shortest chosen break / longest pause left
    inside a line. Under ~1.3 the split may be wrong."""
    lengths = sorted((b - a for a, b in _gaps(audio, rate)), reverse=True)
    if expected < 2 or len(lengths) < expected - 1:
        return 0.0
    if len(lengths) == expected - 1:
        return float("inf")
    return lengths[expected - 2] / max(lengths[expected - 1], 1)


def trim(audio: np.ndarray, rate: int = RATE, head_s: float = 0.02, tail_s: float = 0.06):
    """Drop leading and trailing silence, keep a little air, and fade the edges."""
    if audio.size == 0:
        return audio
    db = _frame_db(audio, rate)
    loud = np.nonzero(db >= _silence_db(audio, rate))[0]
    if loud.size == 0:
        return np.zeros(0, np.float32)
    n = int(FRAME_S * rate)
    a = max(0, loud[0] * n - int(head_s * rate))
    b = min(len(audio), (loud[-1] + 1) * n + int(tail_s * rate))
    out = audio[a:b].astype(np.float32).copy()
    fade = min(len(out) // 4, int(0.005 * rate))
    if fade:
        out[:fade] *= np.linspace(0, 1, fade, dtype=np.float32)
        out[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)
    return out


def _biquad_response(b, a, w: np.ndarray) -> np.ndarray:
    z = np.exp(-1j * w)
    return (b[0] + b[1] * z + b[2] * z * z) / (a[0] + a[1] * z + a[2] * z * z)


def loudness(audio: np.ndarray, rate: int = RATE) -> float:
    """Approximate loudness in LUFS (ITU-R BS.1770 K-weighting, no gating: the clips are
    short and already trimmed)."""
    if audio.size == 0:
        return -120.0
    # BS.1770 filter coefficients at 48 kHz (shelf, then high-pass).
    shelf_b = (1.53512485958697, -2.69169618940638, 1.19839281085285)
    shelf_a = (1.0, -1.69065929318241, 0.73248077421585)
    hp_b = (1.0, -2.0, 1.0)
    hp_a = (1.0, -1.99004745483398, 0.99007225036621)
    spec = np.fft.rfft(audio.astype(np.float64))
    w = 2 * np.pi * np.fft.rfftfreq(audio.size, 1 / rate) / 48_000
    h = _biquad_response(shelf_b, shelf_a, w) * _biquad_response(hp_b, hp_a, w)
    power = np.abs(spec * h) ** 2
    # Parseval: mean square of the filtered signal.
    if audio.size % 2 == 0:
        total = power[0] + 2 * power[1:-1].sum() + power[-1]
    else:
        total = power[0] + 2 * power[1:].sum()
    ms = total / audio.size**2
    return -0.691 + 10 * np.log10(max(ms, 1e-12))


def limit(audio: np.ndarray, rate: int = RATE, ceiling: float = PEAK_LIMIT) -> np.ndarray:
    """Smooth peak limiter: instant gain reduction ahead of each peak, 60 ms recovery."""
    block = max(1, int(0.001 * rate))  # 1 ms
    n = -(-audio.size // block)
    padded = np.pad(np.abs(audio), (0, n * block - audio.size))
    peaks = padded.reshape(n, block).max(axis=1)
    want = np.minimum(1.0, ceiling / np.maximum(peaks, 1e-9))
    # Look ahead 2 ms so the gain is already down when the peak arrives.
    ahead = np.minimum.reduce([np.roll(want, -k) for k in range(3)])
    ahead[-2:] = want[-2:]
    gain = np.empty(n)
    g = 1.0
    rel = np.exp(-1 / 60)  # per 1 ms block
    for i, w in enumerate(ahead):
        g = w if w < g else min(w, 1 - (1 - g) * rel)
        gain[i] = g
    curve = np.interp(np.arange(audio.size), np.arange(n) * block + block / 2, gain)
    out = audio * curve
    return np.clip(out, -ceiling, ceiling).astype(np.float32)


def normalize(audio: np.ndarray, rate: int = RATE, target: float = TARGET_LUFS) -> np.ndarray:
    """Level to ``target`` LUFS; a limiter keeps the peaks under -1 dBFS."""
    if audio.size == 0:
        return audio
    out = audio * 10 ** ((target - loudness(audio, rate)) / 20)
    out = limit(out, rate)
    # The limiter took a little level off; one more pass gets close to the target.
    out = limit(out * 10 ** ((target - loudness(out, rate)) / 20), rate)
    return out.astype(np.float32)


def radio(audio: np.ndarray, rate: int = RATE) -> np.ndarray:
    """Light radio filter: 300 Hz - 3.4 kHz band and a touch of saturation."""
    spec = np.fft.rfft(audio.astype(np.float64))
    f = np.fft.rfftfreq(audio.size, 1 / rate)
    band = 1 / np.sqrt(1 + (300 / np.maximum(f, 1)) ** 4) / np.sqrt(1 + (f / 3400) ** 4)
    out = np.fft.irfft(spec * band, n=audio.size)
    out = np.tanh(out * 2.0) / 2.0
    return out.astype(np.float32)


def write_wav(path: Path, audio: np.ndarray, rate: int = RATE) -> None:
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())


def process(audio: np.ndarray, rate: int = RATE, *, radio_filter: bool = False) -> np.ndarray:
    out = trim(audio, rate)
    if radio_filter:
        out = radio(out, rate)
    return normalize(out, rate)
