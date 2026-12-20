"""Generate the tone packs (synthetic, no voices, no license issues):

* Beeps    - plain tones (the original placeholder pack, now with more variants)
* Cockpit  - short avionics-style tones: rising pips, a falling pair, a low buzz
* Radio    - mic clicks and squelch, the way pilots acknowledge on the radio

All sounds are made from sine waves and filtered noise here; nothing is sampled.
Run with:  python tools/make_tone_packs.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dudecmd.feedback.postprocess import RATE, normalize, write_wav  # noqa: E402

OUT = ROOT / "assets" / "voices"
rng = np.random.default_rng(7)  # fixed seed: the same files on every run


def t(ms: float) -> np.ndarray:
    return np.arange(int(RATE * ms / 1000)) / RATE


def env(x: np.ndarray, attack_ms: float = 4, release_ms: float = 12) -> np.ndarray:
    a = min(len(x) // 3, int(RATE * attack_ms / 1000))
    r = min(len(x) // 3, int(RATE * release_ms / 1000))
    e = np.ones_like(x)
    if a:
        e[:a] = np.linspace(0, 1, a)
    if r:
        e[-r:] = np.linspace(1, 0, r)
    return x * e


def tone(freq: float, ms: float, vol: float = 0.4, harm: float = 0.0) -> np.ndarray:
    """Sine with an optional touch of 3rd harmonic (a harder, avionics edge)."""
    x = np.sin(2 * np.pi * freq * t(ms)) + harm * np.sin(2 * np.pi * 3 * freq * t(ms)) / 3
    return env(x * vol / (1 + harm / 3))


def buzz(freq: float, ms: float, vol: float = 0.35) -> np.ndarray:
    """Rounded square wave: a low "denied" tone."""
    x = np.tanh(4 * np.sin(2 * np.pi * freq * t(ms)))
    return env(x * vol, 6, 25)


def glide(f0: float, f1: float, ms: float, vol: float = 0.4) -> np.ndarray:
    f = np.linspace(f0, f1, len(t(ms)))
    return env(np.sin(2 * np.pi * np.cumsum(f) / RATE) * vol)


def gap(ms: float) -> np.ndarray:
    return np.zeros(int(RATE * ms / 1000))


def band_noise(ms: float, lo: float = 400, hi: float = 3200, vol: float = 0.3) -> np.ndarray:
    n = len(t(ms))
    spec = np.fft.rfft(rng.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / RATE)
    spec[(f < lo) | (f > hi)] = 0
    x = np.fft.irfft(spec, n)
    return x / (np.max(np.abs(x)) + 1e-9) * vol


def click(vol: float = 0.6, ms: float = 6) -> np.ndarray:
    """Mic key click: a sharp, quickly decaying burst."""
    x = band_noise(ms, 800, 6000, 1.0) * np.exp(-np.linspace(0, 6, len(t(ms))))
    return x * vol


def squelch(ms: float = 90, vol: float = 0.25) -> np.ndarray:
    """Squelch tail: radio hiss that cuts off quickly."""
    x = band_noise(ms, 500, 4000, vol)
    return x * np.exp(-np.linspace(0, 3, len(x)))


def pack(name: str, folder: str, description: str, clips: dict[str, list[np.ndarray]]) -> None:
    dest = OUT / folder
    dest.mkdir(parents=True, exist_ok=True)
    for old in dest.glob("*.wav"):
        old.unlink()
    for clip, variants in clips.items():
        for i, audio in enumerate(variants, 1):
            audio = normalize(np.concatenate([gap(10), audio, gap(20)]).astype(np.float32))
            write_wav(dest / (f"{clip}.wav" if i == 1 else f"{clip}_{i}.wav"), audio)
    meta = {"name": name, "author": "NOVA", "description": description, "license": "CC0"}
    (dest / "pack.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"{name}: {sum(map(len, clips.values()))} clips -> {dest}")


def beeps() -> None:
    pack(
        "Beeps",
        "beeps",
        "Simple, friendly beeps that stay out of your way.",
        {
            "confirmed": [
                np.concatenate([tone(880, 70), gap(30), tone(1320, 90)]),
                np.concatenate([tone(990, 70), gap(30), tone(1480, 90)]),
                np.concatenate([tone(784, 70), gap(30), tone(1175, 90)]),
                np.concatenate([tone(1047, 60), gap(25), tone(1568, 80)]),
            ],
            "repeat": [
                np.concatenate([tone(660, 110), gap(40), tone(440, 160)]),
                np.concatenate([tone(622, 110), gap(40), tone(415, 160)]),
                np.concatenate([tone(698, 100), gap(40), tone(466, 170)]),
            ],
            "unavailable": [tone(330, 260, 0.3), tone(311, 280, 0.3)],
            "aborted": [
                np.concatenate([tone(880, 60), tone(660, 60), tone(440, 120)]),
                np.concatenate([tone(988, 60), tone(740, 60), tone(494, 120)]),
            ],
        },
    )


def cockpit() -> None:
    h = 0.5  # harmonic edge
    pip = lambda f, ms=45: tone(f, ms, 0.4, h)  # noqa: E731
    pack(
        "Cockpit",
        "cockpit",
        "Short cockpit-style tones, like rising pips, a falling pair and a low buzz.",
        {
            "confirmed": [
                np.concatenate([pip(1200), gap(35), pip(1600)]),
                np.concatenate([pip(1100), gap(35), pip(1500)]),
                np.concatenate([pip(1300), gap(30), pip(1300), gap(30), pip(1700)]),
                np.concatenate([pip(1000, 35), gap(25), pip(1350, 35), gap(25), pip(1800, 55)]),
                glide(1100, 1700, 110, 0.4),
            ],
            "repeat": [
                np.concatenate([pip(1500, 90), gap(50), pip(1000, 140)]),
                np.concatenate([pip(1400, 90), gap(50), pip(950, 140)]),
                np.concatenate([pip(1000, 70), gap(40), pip(1000, 70), gap(40), pip(800, 120)]),
                np.concatenate([glide(1500, 1000, 160, 0.4), gap(40), pip(1000, 80)]),
            ],
            "unavailable": [
                buzz(220, 280),
                np.concatenate([buzz(200, 140), gap(60), buzz(200, 140)]),
                buzz(180, 320),
            ],
            "aborted": [
                np.concatenate([pip(1600, 50), gap(20), pip(1200, 50), gap(20), pip(800, 90)]),
                np.concatenate([pip(1500, 50), gap(20), pip(1100, 50), gap(20), pip(700, 90)]),
                glide(1600, 600, 220, 0.4),
            ],
        },
    )


def radio() -> None:
    def key(*parts: np.ndarray) -> np.ndarray:
        """Key the mic, play the parts, let go (click + squelch tail)."""
        return np.concatenate([click(0.5), gap(15), *parts, gap(10), click(0.35), squelch()])

    pack(
        "Radio",
        "radio",
        "Radio mic clicks and squelch, with two clicks for yes and a burst of static for "
        "say again.",
        {
            "confirmed": [
                np.concatenate([click(), squelch(60), gap(90), click(), squelch(80)]),
                np.concatenate([click(0.7), squelch(50), gap(110), click(0.6), squelch(90)]),
                np.concatenate([click(0.6), squelch(70), gap(80), click(0.7), squelch(70)]),
                key(tone(1000, 60, 0.25)),
            ],
            "repeat": [
                key(band_noise(260, vol=0.22)),
                key(band_noise(200, vol=0.2), gap(40), band_noise(120, vol=0.2)),
                key(band_noise(320, 300, 2600, 0.24)),
            ],
            "unavailable": [
                key(buzz(240, 220, 0.25)),
                key(buzz(200, 260, 0.25)),
            ],
            "aborted": [
                np.concatenate(
                    [
                        click(),
                        squelch(40),
                        gap(70),
                        click(),
                        squelch(40),
                        gap(70),
                        click(),
                        squelch(90),
                    ]
                ),
                np.concatenate(
                    [
                        click(0.7),
                        squelch(40),
                        gap(60),
                        click(0.6),
                        squelch(40),
                        gap(60),
                        click(0.7),
                        squelch(100),
                    ]
                ),
            ],
        },
    )


def main() -> None:
    beeps()
    cockpit()
    radio()


if __name__ == "__main__":
    main()
