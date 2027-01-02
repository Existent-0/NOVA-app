"""Voice packs: a folder with pack.json and its clips, WAV (16-bit) or Ogg Vorbis.

Clips: confirmed and repeat (required), unavailable (falls back to repeat), aborted
(falls back to silence). A voice you made yourself ("custom": true) needs just one clip of
any kind: a moment it has nothing for stays silent. Numbered variants (confirmed_2.ogg,
...) are picked at random.
The bundled voices are Ogg, a sixth the size of WAV with no difference you can hear.
"""

from __future__ import annotations

import json
import random
import re
import sys
import wave
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from dudecmd.feedback.rotation import Rotation

CONFIRMED = "confirmed"
REPEAT = "repeat"
UNAVAILABLE = "unavailable"
ABORTED = "aborted"
REQUIRED = (CONFIRMED, REPEAT)
FALLBACK = {UNAVAILABLE: REPEAT, ABORTED: None}
# Captions for clips with no words of their own (tones, your own recordings).
GENERIC_CAPTIONS = {
    CONFIRMED: "Got it.",
    REPEAT: "Didn't catch that.",
    UNAVAILABLE: "That one has no key bound.",
    ABORTED: "Stopped.",
}

CLIP_TYPES = (".wav", ".ogg")
_VARIANT = re.compile(r"^([a-z]+)(?:_(\d+))?\.(?:wav|ogg)$")


@dataclass
class Clip:
    samples: np.ndarray  # float32, mono or (n, channels)
    rate: int


def read_clip(path: Path) -> Clip:
    """A pack clip, WAV or Ogg."""
    if path.suffix.lower() == ".wav":
        return read_wav(path)
    from dudecmd.feedback.audiofile import read

    data, rate = read(path)
    return Clip(data[:, 0] if data.shape[1] == 1 else data, rate)


def read_wav(path: Path) -> Clip:
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError(f"{path.name}: only 16-bit PCM is supported")
        ch = w.getnchannels()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32)
        data /= 32768.0
        if ch > 1:
            data = data.reshape(-1, ch)
        return Clip(data, w.getframerate())


@dataclass
class VoicePack:
    folder: Path
    name: str
    author: str = ""
    description: str = ""
    license: str = ""
    custom: bool = False  # made in Settings › Sound: every moment is optional
    clips: dict[str, list[Path]] = field(default_factory=dict)
    captions: dict[str, str] = field(default_factory=dict)  # file name -> the words
    _last: dict[str, Path] = field(default_factory=dict, repr=False, compare=False)
    _rotation: Rotation = field(default_factory=Rotation, repr=False, compare=False)

    @classmethod
    def load(cls, folder: Path) -> VoicePack:
        meta_path = folder / "pack.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
        pack = cls(
            folder,
            meta.get("name", folder.name),
            meta.get("author", ""),
            meta.get("description", ""),
            meta.get("license", ""),
            bool(meta.get("custom")),
        )
        raw = meta.get("captions")
        if isinstance(raw, dict):
            pack.captions = {str(k).lower(): str(v) for k, v in raw.items()}
        found = []
        for f in folder.iterdir():
            m = _VARIANT.match(f.name.lower())
            if m:
                found.append((m.group(1), int(m.group(2) or 1), f))
        for key, _n, f in sorted(found, key=lambda t: (t[0], t[1], t[2].name)):
            pack.clips.setdefault(key, []).append(f)  # in line order: 2 before 10
        return pack

    @property
    def valid(self) -> bool:
        if self.custom:
            return any(self.clips.values())
        return all(self.clips.get(c) for c in REQUIRED)

    def caption(self, path: Path | None, slot: str) -> str:
        """The words a clip says, for on-screen captions."""
        if path is not None:
            text = self.captions.get(path.name.lower())
            if text:
                return text
        return GENERIC_CAPTIONS.get(slot, "")

    def line(self, clip: str, name: str | None) -> Path | None:
        """That one line of the clip if it's still there; otherwise a random one."""
        for f in self.clips.get(clip) or []:
            if name and f.name.lower() == name.lower():
                return f
        return self.pick(clip)

    def pick_from(
        self,
        *clips: str | None,
        fits: Callable[[str], bool] | None = None,
        rotation: Rotation | None = None,
    ) -> Path | None:
        """The next line from several clips taken together: all of them in turn, shuffled.
        fits: leave out lines whose words don't, if any others are left. rotation: whose turn
        it is, when that's kept between runs."""
        names = [c for c in clips if c]
        files = [f for c in names for f in self.clips.get(c) or []]
        by_name = {f.name: f for f in files}
        ok = {n for n, f in by_name.items() if fits is None or fits(self.caption(f, ""))}
        # A line two moments share isn't said twice running, whichever asks for it.
        last = {f.name for c in names if (f := self._last.get(c)) is not None}
        ok = (ok - last) or ok or set(by_name)
        key = f"{self.folder.name}/{'+'.join(names)}"
        chosen = (rotation or self._rotation).pick(key, list(by_name), ok.__contains__)
        if chosen is None:
            return None
        self._last.update(dict.fromkeys(names, by_name[chosen]))
        return by_name[chosen]

    def pick(self, clip: str, rng: random.Random | None = None) -> Path | None:
        """A random variant of the clip, following the fallbacks; None means silence."""
        name: str | None = clip
        while name is not None:
            files = self.clips.get(name)
            if files:
                # Never the same variant twice in a row.
                choices = [f for f in files if f != self._last.get(name)] or files
                chosen = (rng or random).choice(choices)
                self._last[name] = chosen
                return chosen
            name = FALLBACK.get(name)
        return None


def bundled_voices_dir() -> Path:
    base = (
        Path(sys.executable).parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parents[2]
    )
    return base / "assets" / "voices"


def user_voices_dir() -> Path:
    """Voices you add yourself: the voices folder next to your settings."""
    from dudecmd.store.files import data_root

    return data_root() / "voices"


def discover_packs(*dirs: Path) -> list[VoicePack]:
    """Valid packs from the bundled folder, then user packs. Rescan = call again."""
    roots = dirs or (bundled_voices_dir(), user_voices_dir())
    packs = []
    for root in roots:
        if not root.is_dir():
            continue
        for sub in sorted(p for p in root.iterdir() if p.is_dir()):
            try:
                pack = VoicePack.load(sub)
            except (OSError, ValueError):
                continue
            if pack.valid:
                packs.append(pack)
    return packs
