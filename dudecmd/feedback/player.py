"""Play feedback clips on the chosen output device."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from dudecmd.feedback.output import OUTPUT
from dudecmd.feedback.packs import (
    ABORTED,
    CONFIRMED,
    GENERIC_CAPTIONS,
    REPEAT,
    UNAVAILABLE,
    Clip,
    VoicePack,
    read_clip,
)
from dudecmd.feedback.rotation import Rotation

REPORT_PAIR_S, REPORT_GAP_S = 0.08, 0.32  # inside "Shields: down", and after it
SILENT = "silent"  # a command's reply: say nothing
# A command's reply in another voice: "pack:<voice name>" for any of its recognized lines,
# or "pack:<voice name>|<file>" for one line in particular, e.g. "pack:Jeeves|confirmed_7.ogg".
PACK = "pack:"
_LINE = re.compile(r"^[a-z]+(?:_\d+)?\.(?:wav|ogg)$")


def pack_reply(name: str, line: str | None = None) -> str:
    return f"{PACK}{name}|{line}" if line else f"{PACK}{name}"


def split_pack_reply(reply: str) -> tuple[str, str | None]:
    """("Jeeves", "confirmed_7.ogg") or ("Jeeves", None) for any line."""
    rest = reply[len(PACK) :]
    name, sep, line = rest.rpartition("|")
    if sep and _LINE.match(line.lower()):
        return name, line
    return rest, None


log = logging.getLogger(__name__)


def list_output_devices() -> list[tuple[int, str]]:
    """Empty when the audio system can't be reached (see speech.capture)."""
    try:
        import sounddevice as sd

        apis = sd.query_hostapis()
    except Exception:  # sounddevice raises its own PortAudioError, or OSError
        return []
    wanted = next((i for i, a in enumerate(apis) if "WASAPI" in a["name"]), sd.default.hostapi)
    return [
        (i, d["name"])
        for i, d in enumerate(sd.query_devices())
        if d["hostapi"] == wanted and d["max_output_channels"] > 0
    ]


def find_output_device(name: str | None) -> int | None:
    if not name:
        return None  # "System default"
    for i, n in list_output_devices():
        if n == name:
            return i
    for i, n in list_output_devices():
        if name.lower() in n.lower():
            return i
    return None


@dataclass
class FeedbackSettings:
    pack: VoicePack | None
    output_device: str | None = None
    volume: float = 0.8
    confirmed_on: bool = True
    repeat_on: bool = True
    aborted_on: bool = True
    unavailable_on: bool = True
    repeat_volume: float | None = None  # "didn't catch that" at its own volume
    silent: bool = False  # Visual Only: captions, no sound at all


def _prompt_tone(rate: int = 48000) -> Clip:
    """Two rising notes: "waiting for you to say confirm"."""
    parts = []
    for f in (660.0, 990.0):
        t = np.arange(int(rate * 0.11)) / rate
        env = np.minimum(1.0, np.minimum(t, t[::-1]) / 0.012)
        parts.append(0.35 * env * np.sin(2 * np.pi * f * t))
        parts.append(np.zeros(int(rate * 0.04)))
    return Clip(np.concatenate(parts).astype(np.float32), rate)


ASKED_S = 10.0  # after a voice command, callouts about the same thing keep quiet this long
# What each of those callouts is about, as the game's action names spell it. None of them
# warns of danger: those always speak.
ABOUT = {
    "gearup": ("landing_system",),
    "doorsopen": ("door", "all_port"),
    "unlocked": ("door", "all_port"),
}


class FeedbackPlayer:
    def __init__(self, settings: FeedbackSettings, rotation: Rotation | None = None) -> None:
        """rotation: whose turn it is among a voice's callout lines, kept between runs."""
        self.settings = settings
        self.rotation = rotation or Rotation()
        self._cache: dict[Path, Clip] = {}
        self._packs: dict[str, VoicePack] = {}  # by name, for per-command voices
        self.on_played: Callable[[str], None] = lambda text: None  # captions
        self._ends = 0.0  # when what's playing now is over
        self.docked = False  # kept current from the game's reports, for "undock"
        self._asked: dict[str, float] = {}  # game actions asked for by voice, and when
        self._danger_ends = 0.0  # the same, for a danger callout: nothing cuts it off

    def pack_named(self, name: str) -> VoicePack | None:
        """A voice by name; rescans the folders once if it's new (just created). A voice
        that was replaced gives the voice that took its place."""
        from dudecmd.store.config import RETIRED_VOICES

        name = RETIRED_VOICES.get(name, name)
        pack = self._packs.get(name)
        if pack is None:
            from dudecmd.feedback.packs import discover_packs

            self._packs = {p.name: p for p in discover_packs()}
            pack = self._packs.get(name)
        return pack

    def _load(self, path: Path) -> Clip:
        clip = self._cache.get(path)
        if clip is None:
            clip = read_clip(path)
            self._cache[path] = clip
        return clip

    def clip_for(self, name: str) -> Clip | None:
        path = self._path_for(name)
        return self._load(path) if path else None

    def _path_for(self, name: str) -> Path | None:
        s = self.settings
        if s.pack is None:
            return None
        # One switch per reply in Settings › Sound › When to Speak.
        switch = {
            CONFIRMED: s.confirmed_on,
            ABORTED: s.aborted_on,
            REPEAT: s.repeat_on,
            UNAVAILABLE: s.unavailable_on,
        }
        if not switch.get(name, True):
            return None
        return s.pack.pick(name)

    def play(self, name: str) -> None:
        """Non-blocking. Only called after push-to-talk is released."""
        path = self._path_for(name)
        if path is None:
            return
        self._caption(self.settings.pack, path, name)
        volume = None if name in (CONFIRMED, ABORTED) else self.settings.repeat_volume
        try:
            self._play_clip(self._load(path), name, volume)
        except Exception as exc:
            log.warning("Couldn't read %s: %s", path, exc)

    # -- callouts (telemetry.callouts, said by feedback.speaker) --

    def has(self, clip: str) -> bool:
        """The reply voice has a line for this."""
        from dudecmd.telemetry.callouts import lines_for

        pack = self.settings.pack
        return pack is not None and bool(lines_for(clip, pack.clips.get))

    def answered(self, actions: set[str]) -> None:
        """A voice command was just answered. Callouts about the same thing keep quiet for a
        moment (asked_lately), so one command never gets two replies."""
        now = time.monotonic()
        recent = {a: t for a, t in self._asked.items() if now - t < ASKED_S}
        self._asked = recent | dict.fromkeys(actions, now)

    def asked_lately(self, clip: str, now: float) -> bool:
        """The player's own voice command is what this callout is about."""
        about = ABOUT.get(clip, ())
        return any(
            now - t < ASKED_S and any(word in a for word in about) for a, t in self._asked.items()
        )

    def quiet_for(self, now: float) -> float:
        """Seconds since the last clip ended; negative while one plays."""
        return now - self._ends

    def in_danger(self, now: float) -> bool:
        return now < self._danger_ends

    def callout(self, clip: str, danger: bool = False, helmet: bool | None = None) -> None:
        """helmet: on, off, or None when it isn't known. Lines about it have to be true."""
        from dudecmd.telemetry.callouts import helmet_fits, lines_for

        pack = self.settings.pack
        path = None
        if self.has(clip):
            path = pack.pick_from(
                *lines_for(clip, pack.clips.get),
                fits=lambda text: helmet_fits(text, helmet),
                rotation=self.rotation,
            )
        if path is None:
            return
        self._caption(pack, path, clip)
        try:
            self._play_clip(self._load(path), clip, danger=danger)
        except Exception as exc:
            log.warning("Couldn't read %s: %s", path, exc)

    def say_together(self, groups: list[tuple[str, ...]]) -> bool:
        """Short clips as one line: "Shields: down. Hydrogen: low." A group with a clip this
        voice doesn't have is left out. False: nothing to say."""
        pack = self.settings.pack
        parts, words, rate = [], [], 0
        for group in groups:
            if not all(self.has(c) for c in group):
                continue
            paths = [pack.pick_from(c) for c in group]
            try:
                clips = [self._load(p) for p in paths]
            except Exception as exc:
                log.warning("Couldn't read %s: %s", paths, exc)
                continue
            rate = rate or clips[0].rate
            if any(c.rate != rate for c in clips):
                continue
            for n, c in enumerate(clips, 1):
                mono = c.samples if c.samples.ndim == 1 else c.samples.mean(axis=1)
                gap = REPORT_GAP_S if n == len(clips) else REPORT_PAIR_S
                parts += [mono, np.zeros(int(gap * rate), dtype=np.float32)]
            said = [
                (pack.caption(p, c) or "").strip().rstrip(".:,")
                for p, c in zip(paths, group, strict=True)
            ]
            words.append(": ".join(w for w in said if w) + ".")
        if not parts:
            return False
        try:
            self.on_played(" ".join(words))
        except Exception:
            log.exception("Caption listener failed")
        self._play_clip(Clip(np.concatenate(parts[:-1]), rate), "status report")
        return True

    def prompt(self) -> None:
        """A risky command is waiting for "confirm"."""
        self._play_clip(_prompt_tone(), "prompt")

    def _caption(self, pack: VoicePack | None, path: Path | None, slot: str) -> None:
        text = pack.caption(path, slot) if pack is not None else GENERIC_CAPTIONS.get(slot, "")
        if text:
            try:
                self.on_played(text)
            except Exception:
                log.exception("Caption listener failed")

    def acknowledge(self, reply: str | None = None) -> None:
        """The "recognized" reply for one command: its own sound, silence, or the voice
        pack's line. Follows the Settings switch for recognized replies."""
        if reply == SILENT or not self.settings.confirmed_on:
            return
        if reply and reply.startswith(PACK):
            name, line = split_pack_reply(reply)
            pack = self.pack_named(name)
            path = pack.line(CONFIRMED, line) if pack is not None else None
            if path is not None:
                try:
                    self._caption(pack, path, CONFIRMED)
                    self._play_clip(self._load(path), path.name)
                    return
                except Exception as exc:
                    log.warning("Couldn't read %s: %s", path, exc)
        elif reply:
            path = Path(reply)
            if path.is_file():
                try:
                    self._caption(None, None, CONFIRMED)
                    self._play_clip(self._load(path), path.name)
                    return
                except Exception as exc:  # unreadable file: fall back to the pack
                    log.warning("Couldn't read %s: %s", path, exc)
        self.play(CONFIRMED)

    def acknowledge_undock(self) -> bool:
        """The voice's own answer to "undock" while docked. False: reply as usual."""
        from dudecmd.telemetry.callouts import UNDOCK

        if not (self.docked and self.settings.confirmed_on and self.has(UNDOCK)):
            return False
        self.callout(UNDOCK)
        return True

    def play_file(self, path: Path) -> None:
        """Play one specific clip file (the Settings sample buttons). Non-blocking."""
        self._play_clip(self._load(path), path.name)

    def _play_clip(
        self, clip: Clip, name: str, volume: float | None = None, danger: bool = False
    ) -> None:
        now = time.monotonic()
        if not danger and self.in_danger(now):
            return  # "Done." doesn't cut off "Missile incoming."
        self._ends = now + len(clip.samples) / clip.rate
        self._danger_ends = self._ends if danger else 0.0
        if self.settings.silent:
            return
        if volume is None:
            volume = self.settings.volume
        device = self.settings.output_device
        OUTPUT.play(
            clip.samples * float(volume), clip.rate, name, lambda: find_output_device(device)
        )

    def test(self, name: str = REPEAT) -> None:
        self.play(name)
