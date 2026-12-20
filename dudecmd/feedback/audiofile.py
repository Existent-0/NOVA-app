"""Reading sound files for Custom Voices: WAV, MP3, OGG (Vorbis) and FLAC.

Decoding is done by miniaudio, which is small. (FFmpeg, through PyAV, read more formats but
was a quarter of the app's size, most of it video codecs.) Changing the sample rate is done
here with NumPy, band-limited through the FFT, so beeps and clicks stay as crisp as the
original.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np

TYPES = ("*.wav", "*.mp3", "*.ogg", "*.flac")
PAD = 2048  # silence added around a clip while resampling, so its ends don't wrap around


class AudioFileError(Exception):
    """The file couldn't be read as sound."""


def read(path: Path, max_seconds: float | None = None) -> tuple[np.ndarray, int]:
    """(samples, sample rate): float32 in -1..1, shaped (frames, channels)."""
    import miniaudio

    try:
        info = miniaudio.get_file_info(str(path))  # decode at the file's own rate and channels
        snd = miniaudio.decode_file(
            str(path),
            output_format=miniaudio.SampleFormat.FLOAT32,
            nchannels=info.nchannels,
            sample_rate=info.sample_rate,
        )
    except (miniaudio.DecodeError, OSError, ValueError) as exc:
        raise AudioFileError(str(exc)) from exc
    data = np.frombuffer(snd.samples, dtype=np.float32)
    channels = max(1, snd.nchannels)
    data = data[: len(data) // channels * channels].reshape(-1, channels)
    if max_seconds is not None:
        data = data[: int(snd.sample_rate * max_seconds)]
    return data.copy(), snd.sample_rate


def resample(audio: np.ndarray, src: int, dst: int) -> np.ndarray:
    """Change the sample rate of (frames,) or (frames, channels) audio, band-limited."""
    if src == dst or len(audio) == 0:
        return audio.astype(np.float32)
    one = audio.ndim == 1
    x = audio[:, None] if one else audio
    # Pad in whole steps of src/gcd, so the padded length and the left pad both map to a
    # whole number of output samples. Otherwise the timing drifts and high notes go off.
    step = src // math.gcd(src, dst)
    left = -(-PAD // step) * step
    n = -(-(len(x) + 2 * left) // step) * step
    x = np.pad(x.astype(np.float64), ((left, n - len(x) - left), (0, 0)))
    m = n * dst // src
    spec = np.fft.rfft(x, axis=0)
    keep = min(spec.shape[0], m // 2 + 1)
    out = np.zeros((m // 2 + 1, x.shape[1]), dtype=complex)
    out[:keep] = spec[:keep]
    if dst < src:  # going down: roll off gently below the new limit instead of a hard edge
        fade = max(1, keep // 20)
        out[keep - fade : keep] *= (0.5 + 0.5 * np.cos(np.linspace(0, np.pi, fade)))[:, None]
    y = np.fft.irfft(out, n=m, axis=0) * (m / n)
    first = left * dst // src
    y = y[first : first + round(len(audio) * dst / src)].astype(np.float32)
    return y[:, 0] if one else y


def to_int16(audio: np.ndarray) -> np.ndarray:
    return np.round(np.clip(audio, -1.0, 1.0) * 32767).astype("<i2")
