"""Voices you make yourself: your own recordings for each moment NOVA speaks.

A custom voice is an ordinary voice pack in the user voices folder, marked with
"custom": true in pack.json. Sounds can be WAV, MP3, OGG or FLAC; each is converted
to the 48 kHz 16-bit WAV the player uses, so any recording works. What each line says
goes in pack.json's "captions", the same as the voices that come with the app.
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from dudecmd.feedback.packs import (
    ABORTED,
    CONFIRMED,
    REPEAT,
    UNAVAILABLE,
    VoicePack,
    user_voices_dir,
)

RATE = 48000
AUDIO_TYPES = ("*.wav", "*.mp3", "*.ogg", "*.flac")  # what feedback.audiofile reads
MAX_SECONDS = 8.0  # longer clips are cut: a reply should be short
NAME_MAX = 40


@dataclass(frozen=True)
class Slot:
    key: str
    title: str
    text: str


SLOTS = (
    Slot(
        CONFIRMED,
        "Command Recognized",
        "Plays when NOVA understands you and runs the command. Something short "
        "like “Copy that” or “On it”.",
    ),
    Slot(
        REPEAT,
        "Didn't Catch That",
        "Plays when it couldn't make out what you said, so you know to say it again. "
        "Something like “Say again?”",
    ),
    Slot(
        UNAVAILABLE,
        "No Keybind",
        "Plays when it understood you, but that action has no keyboard or mouse bind in "
        "Star Citizen. Left empty, “Didn't Catch That” plays instead.",
    ),
    Slot(
        ABORTED,
        "Sequence Aborted",
        "Plays when you press your Abort key to stop a sequence.",
    ),
)


class VoiceError(Exception):
    pass


def is_custom(pack: VoicePack) -> bool:
    meta = pack.folder / "pack.json"
    try:
        return bool(json.loads(meta.read_text(encoding="utf-8")).get("custom"))
    except (OSError, ValueError):
        return False


def words_from_file(path: Path) -> str:
    """A first guess at what a sound says, from its file name: "copy_that.mp3" says
    "Copy that". Names like "confirmed_3" (a voice's own numbering) say nothing."""
    stem = Path(path).stem
    m = re.fullmatch(r"([a-z]+)(?:_\d+)?", stem.lower())
    if m and m.group(1) in {s.key for s in SLOTS}:
        return ""
    words = " ".join(re.sub(r"[_\-.]+", " ", stem).split())
    words = re.sub(r"(?:\s*\(\d+\)|\s+\d+)$", "", words)  # "copy that (2)", "copy that 2"
    return words[:1].upper() + words[1:]


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s[:40] or "voice"


def decode(path: Path) -> np.ndarray:
    """A WAV, MP3, OGG or FLAC file as 48 kHz 16-bit samples, mono or stereo."""
    from dudecmd.feedback.audiofile import AudioFileError, read, resample, to_int16

    try:
        audio, rate = read(path, MAX_SECONDS)
    except AudioFileError as exc:
        raise VoiceError(
            f"Couldn't read {path.name}. Save it as MP3, WAV, OGG, or FLAC and try again."
        ) from exc
    if not len(audio):
        raise VoiceError(f"{path.name} is empty.")
    audio = audio[:, :2]  # stereo at most
    data = to_int16(resample(audio, rate, RATE))
    return data if data.shape[1] > 1 else data[:, 0]


def write_wav(path: Path, samples: np.ndarray) -> None:
    import wave

    channels = 1 if samples.ndim == 1 else samples.shape[1]
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(samples.astype("<i2").tobytes())


def save_voice(
    name: str,
    sounds: dict[str, list[Path]],
    *,
    replace: VoicePack | None = None,
    root: Path | None = None,
    captions: dict[str, list[str]] | None = None,
) -> Path:
    """Create a custom voice (or rebuild `replace`) from sound files per slot, with what
    each one says (`captions`, in the same order). Returns its folder. Every sound is
    converted first, so a bad file changes nothing.

    A line already in `replace` keeps its file name, so a command set to answer with that
    one line still gets it. A new line gets a number the voice has never used ("numbered"
    in pack.json remembers the highest), so a removed line's name never comes back as a
    different sound."""
    name = " ".join(name.split())[:NAME_MAX]
    if not name:
        raise VoiceError("Give your voice a name.")
    if not any(sounds.get(s.key) for s in SLOTS):
        raise VoiceError("Add at least one sound.")
    root = root or user_voices_dir()
    root.mkdir(parents=True, exist_ok=True)
    own = replace.folder.resolve() if replace is not None else None

    def kept(key: str, p: Path) -> str | None:
        """The file name of a line that's already in this voice, else None."""
        p = Path(p)
        if own is None or p.parent.resolve() != own:
            return None
        m = _LINE.fullmatch(p.name.lower())
        return p.name.lower() if m and m.group(1) == key and p.suffix.lower() == ".wav" else None

    # Each line is a file name and either a file to copy as it is or converted samples.
    lines: dict[str, list[tuple[Path | None, np.ndarray | None]]] = {
        key: [(Path(p), None) if kept(key, p) else (None, decode(Path(p))) for p in files]
        for key, files in sounds.items()
        if files
    }
    numbered = dict(_numbered(replace)) if replace is not None else {}
    if replace is not None and replace.folder.parent == root:
        folder = replace.folder
    else:
        base, folder, n = slug(name), root / slug(name), 2
        while folder.exists():
            folder = root / f"{base}-{n}"
            n += 1
    tmp = folder.with_name(folder.name + ".saving")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir()
    said: dict[str, str] = {}
    for key, clips in lines.items():
        words = (captions or {}).get(key) or []
        files = sounds[key]
        names = [kept(key, files[i]) for i in range(len(clips))]
        top = max([numbered.get(key, 0), *(_number(n) for n in names if n)])
        for i, (src, samples) in enumerate(clips):
            file = names[i]
            if file is None:
                top += 1
                file = f"{key}.wav" if top == 1 else f"{key}_{top}.wav"
            if src is not None:
                shutil.copyfile(src, tmp / file)
            else:
                write_wav(tmp / file, samples)
            if captions is None and src is not None:  # no new words: keep the old ones
                text = replace.captions.get(file, "")
            else:
                text = " ".join(str(words[i]).split()) if i < len(words) else ""
            if text:
                said[file] = text
        numbered[key] = top
    meta = {"name": name, "author": "You", "description": "Your own recordings.", "custom": True}
    if said:
        meta["captions"] = said
    meta["numbered"] = {k: v for k, v in numbered.items() if v}
    (tmp / "pack.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    if folder.exists():
        shutil.rmtree(folder)
    tmp.rename(folder)
    return folder


_LINE = re.compile(r"([a-z]+)(?:_(\d+))?\.(?:wav|ogg)")


def _number(file: str) -> int:
    """confirmed.wav is line 1, confirmed_4.wav line 4."""
    m = _LINE.fullmatch(file.lower())
    return int(m.group(2) or 1) if m else 0


def _numbered(pack: VoicePack) -> dict[str, int]:
    """The highest number each moment of this voice has used, removed lines included."""
    out: dict[str, int] = {}
    try:
        meta = json.loads((pack.folder / "pack.json").read_text(encoding="utf-8"))
        for key, n in (meta.get("numbered") or {}).items():
            out[str(key)] = int(n)
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    for key, files in pack.clips.items():
        out[key] = max([out.get(key, 0), *(_number(f.name) for f in files)])
    return out


def delete_voice(pack: VoicePack) -> None:
    """Remove a custom voice's folder. Bundled voices can't be deleted."""
    if not is_custom(pack):
        raise VoiceError("Only voices you made can be deleted.")
    shutil.rmtree(pack.folder)
