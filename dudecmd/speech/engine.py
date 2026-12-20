"""faster-whisper wrapper: English-only models on the CPU (int8), leaving the GPU to the game."""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
import zlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from dudecmd.system import recognition_threads

log = logging.getLogger(__name__)

TIERS = {"light": "tiny.en", "standard": "base.en", "accurate": "small.en"}
DEFAULT_TIER = "light"
PROMPT_TOKEN_BUDGET = 200  # Whisper keeps at most ~223 prompt tokens
FULL_FRAMES = 3000  # 30 s of 10 ms mel frames: Whisper's native window
FAST_FRAMES = 1500  # 15 s
ANSWER_TOKENS = 64  # a spoken command is far shorter


def models_dir() -> Path:
    env = os.environ.get("DUDECMD_MODELS")
    if env:
        return Path(env)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / "models"
    return Path(__file__).resolve().parents[2] / "models"


def model_path(tier: str) -> Path:
    return models_dir() / TIERS[tier]


def available_tiers() -> list[str]:
    return [t for t in TIERS if (model_path(t) / "model.bin").is_file()]


@dataclass
class Transcript:
    text: str
    duration_s: float  # audio length
    decode_ms: float
    peak: float = 0.0  # input peak level before auto-gain, 0..1
    voiced_s: float = 0.0  # speech the voice detector found
    vad_fallback: bool = False  # detector found nothing, so the whole clip was decoded


class SpeechEngine:
    """Load once at startup and keep in memory. One job at a time: a lock makes the
    live words shown while you talk (partial) wait their turn behind real commands."""

    def __init__(self, tier: str = DEFAULT_TIER) -> None:
        from faster_whisper import WhisperModel
        from faster_whisper.tokenizer import Tokenizer

        self.tier = tier
        self.device = "cpu"
        path = str(model_path(tier))
        self.model = WhisperModel(
            path, device="cpu", compute_type="int8", cpu_threads=recognition_threads()
        )
        self._tokenizer = Tokenizer(
            self.model.hf_tokenizer, False, task="transcribe", language="en"
        )
        self.hotwords: str | None = None
        self._lock = threading.Lock()
        # Warm up (VAD, encoder, decoder) so the first real command isn't slow.
        self._decode(np.zeros(16000, dtype=np.float32), FAST_FRAMES)
        self.trim_silence(np.zeros(16000, dtype=np.float32))

    def set_vocabulary(self, phrases_by_use: list[str]) -> None:
        """Bias decoding toward the user's phrases, most-used first, within the prompt limit."""
        tok = self.model.hf_tokenizer
        chosen: list[str] = []
        used = 0
        seen = set()
        for p in phrases_by_use:
            p = p.strip()
            if not p or p.lower() in seen:
                continue
            n = len(tok.encode(" " + p + ",").ids)
            if used + n > PROMPT_TOKEN_BUDGET:
                break
            chosen.append(p)
            seen.add(p.lower())
            used += n
        self.hotwords = ", ".join(chosen) if chosen else None

    def trim_silence(self, audio: np.ndarray) -> np.ndarray:
        """Keep only the voiced parts (Silero VAD), with a little padding."""
        from faster_whisper.vad import VadOptions, collect_chunks, get_speech_timestamps

        opts = VadOptions(min_silence_duration_ms=300, speech_pad_ms=200)
        chunks = get_speech_timestamps(audio, opts)
        if not chunks:
            return np.zeros(0, dtype=np.float32)
        parts, _ = collect_chunks(audio, chunks)
        return np.concatenate(parts).astype(np.float32)

    def _decode(self, audio: np.ndarray, frames: int) -> str:
        import ctranslate2

        feats = self.model.feature_extractor(audio)
        feats = feats[:, :frames]
        if feats.shape[1] < frames:
            feats = np.pad(feats, ((0, 0), (0, frames - feats.shape[1])))
        sv = ctranslate2.StorageView.from_array(np.ascontiguousarray(feats[None], np.float32))
        enc = self.model.model.encode(sv, to_cpu=False)
        prompt = self.model.get_prompt(
            self._tokenizer, [], without_timestamps=True, hotwords=self.hotwords
        )
        res = self.model.model.generate(
            enc,
            [prompt],
            beam_size=3,
            # The limit counts the prompt (vocabulary hint) too; leave room for the answer.
            max_length=min(len(prompt) + ANSWER_TOKENS, 448),
            suppress_blank=True,
            suppress_tokens=[-1],
        )
        ids = res[0].sequences_ids
        return self._tokenizer.decode(ids[0]).strip() if ids and ids[0] else ""

    def transcribe(self, audio: np.ndarray, *, hints: bool = True) -> Transcript:
        """Decode with a shortened encoder window (15 s instead of Whisper's 30 s).

        Measured on 40 test clips: same accuracy, about half the time. Clips are at most
        8 s, so they always fit. If the output looks like a repetition loop, decode again
        with the full window.

        Dictation passes hints=False: the command phrases would pull ordinary words
        toward command names.
        """
        with self._lock:
            if hints:
                return self._transcribe(audio)
            saved, self.hotwords = self.hotwords, None
            try:
                return self._transcribe(audio)
            finally:
                self.hotwords = saved

    def partial(self, audio: np.ndarray) -> str | None:
        """What's been said so far, while push-to-talk is still held: shown on the
        overlay as you talk. None when a real command is being worked out (it goes first)
        or there's nothing to hear yet. Never used to run anything."""
        if not self._lock.acquire(blocking=False):
            return None
        try:
            peak = float(np.max(np.abs(audio))) if audio.size else 0.0
            if peak < SILENCE_PEAK:
                return None
            voiced = self.trim_silence(auto_gain(audio, peak))
            if voiced.size < 1600:  # under 100 ms of speech so far
                return None
            text = self._decode(voiced, FAST_FRAMES)
            return text if text and not looks_degenerate(text) else None
        finally:
            self._lock.release()

    def _transcribe(self, audio: np.ndarray) -> Transcript:
        t0 = time.perf_counter()
        peak = float(np.max(np.abs(audio))) if audio.size else 0.0
        audio = auto_gain(audio, peak)
        voiced = self.trim_silence(audio)
        voiced_s = voiced.size / 16000
        fallback = False
        if voiced.size < 1600 and peak >= SILENCE_PEAK:
            # The detector heard no speech, but there is sound. Let Whisper judge;
            # the matcher still decides whether anything fires.
            voiced, fallback = audio, True
        text = ""
        if voiced.size >= 1600:  # 100 ms of speech
            text = self._decode(voiced, FAST_FRAMES)
            if looks_degenerate(text):
                log.info("Repetition in the transcript; retrying with the full window.")
                text = self._decode(voiced, FULL_FRAMES)
                if looks_degenerate(text):
                    text = ""
        ms = (time.perf_counter() - t0) * 1000
        return Transcript(text, audio.size / 16000, ms, peak, voiced_s, fallback)


SILENCE_PEAK = 0.003  # below this a clip is treated as silence (about -50 dBFS)
TARGET_PEAK = 0.5
MAX_GAIN = 30.0


def auto_gain(audio: np.ndarray, peak: float | None = None) -> np.ndarray:
    """Raise quiet clips (e.g. after a mic's own noise suppression) to a steady level."""
    if peak is None:
        peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if peak < SILENCE_PEAK or peak >= TARGET_PEAK:
        return audio
    return (audio * min(TARGET_PEAK / peak, MAX_GAIN)).astype(np.float32)


def looks_degenerate(text: str) -> bool:
    """Whisper's failure mode on short windows: one word repeated many times."""
    words = text.lower().split()
    if len(words) < 4:
        return False
    raw = text.encode()
    if len(raw) / len(zlib.compress(raw)) > 2.4:  # Whisper's own compression-ratio test
        return True
    most = max(words.count(w) for w in set(words))
    return most >= 4 and most / len(words) > 0.5
