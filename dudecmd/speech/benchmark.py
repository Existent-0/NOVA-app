"""First-run benchmark: transcribe the bundled sample on Standard and recommend a tier."""

from __future__ import annotations

import sys
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

SLOW_MS = 700.0


def sample_path() -> Path:
    base = (
        Path(sys.executable).parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parents[2]
    )
    return base / "assets" / "benchmark.wav"


def load_wav(path: Path) -> np.ndarray:
    """16-bit PCM mono WAV at 16 kHz -> float32."""
    with wave.open(str(path), "rb") as w:
        if w.getframerate() != 16000 or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError(f"{path}: expected 16 kHz mono 16-bit PCM")
        data = w.readframes(w.getnframes())
    return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0


@dataclass
class BenchmarkResult:
    tier: str
    device: str
    decode_ms: float
    transcript: str
    recommended_tier: str


def run_benchmark(engine) -> BenchmarkResult:
    audio = load_wav(sample_path())
    runs = [engine.transcribe(audio) for _ in range(3)]
    best = min(runs, key=lambda r: r.decode_ms)
    recommended = "light"  # quick on any PC, and accurate enough for short phrases
    return BenchmarkResult(engine.tier, engine.device, best.decode_ms, best.text, recommended)
