"""Voice packs from recorded lines (ElevenLabs or your own recordings).

    python tools/voice_lines.py scripts    # paste-ready text per character and clip
    python tools/voice_lines.py generate   # optional: make every line via the ElevenLabs API
    python tools/voice_lines.py split all.mp3 --pack C-H4L  # one take of every line -> clips
    python tools/voice_lines.py import     # recordings -> assets/voices/<pack>/

A cast lives in its own folder, voice-lines/<cast>/, with lines.csv (pack, clip, n, text)
and cast.json (each character's description). The current cast is cast2, the default; pick
another with --cast. Lines can carry Eleven v4 audio tags like "[Calm] Done."; the tags are
left out of the captions. See voice-lines/cast2/README.md for the whole workflow.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dudecmd.telemetry.callouts import MOMENTS, UNDOCK  # noqa: E402
from dudecmd.telemetry.status import PARTS, STATES, STATUS_CLIPS  # noqa: E402

DEFAULT_CAST = "cast2"
LINES_DIR = ROOT / "voice-lines" / DEFAULT_CAST
CSV_PATH = LINES_DIR / "lines.csv"
PASTE_DIR = LINES_DIR / "paste"
REC_DIR = LINES_DIR / "recordings"
VOICES_JSON = LINES_DIR / "voices.json"
PACKS_DIR = ROOT / "assets" / "voices"
BATCH = 0  # lines per paste file; 0 = one file per clip (set by a cast's cast.json)
TAG = re.compile(r"\[[^\]]*\]\s*")
REPLIES = ("confirmed", "repeat", "unavailable", "aborted")
CALLOUTS = tuple(MOMENTS)  # what the voice says about the game on its own
SPECIAL = (UNDOCK, *STATUS_CLIPS)  # replies to one command
CLIPS = REPLIES + CALLOUTS + SPECIAL
AUDIO_EXT = (".mp3", ".wav", ".ogg", ".flac")
BREAK = '<break time="1.5s" />'
SEPARATOR = BREAK  # between lines in a paste file (a cast can choose its own)

PACKS: dict[str, dict] = {}  # from the cast's cast.json


def use_cast(name: str) -> None:
    """Point every path at voice-lines/<name>/ and take its characters from cast.json."""
    global LINES_DIR, CSV_PATH, PASTE_DIR, REC_DIR, VOICES_JSON, PACKS, BATCH, SEPARATOR
    LINES_DIR = ROOT / "voice-lines" / name
    CSV_PATH = LINES_DIR / "lines.csv"
    PASTE_DIR = LINES_DIR / "paste"
    REC_DIR = LINES_DIR / "recordings"
    VOICES_JSON = LINES_DIR / "voices.json"
    cast = json.loads((LINES_DIR / "cast.json").read_text(encoding="utf-8"))
    PACKS = cast["packs"]
    BATCH = int(cast.get("batch", 0))
    SEPARATOR = cast.get("separator", BREAK)


def caption(text: str) -> str:
    """The words only, without audio tags like [Calm]."""
    return re.sub(r"\s+", " ", TAG.sub("", text)).strip()


def batches(items: list) -> list[tuple[str, list]]:
    """(suffix, lines) per paste file: ("", all) or ("_a", first BATCH), ("_b", ...)."""
    if not BATCH:
        return [("", items)]
    return [
        (f"_{chr(ord('a') + i)}", items[k : k + BATCH])
        for i, k in enumerate(range(0, len(items), BATCH))
    ]


def read_lines() -> dict[str, dict[str, list[tuple[int, str]]]]:
    out: dict = defaultdict(lambda: defaultdict(list))
    with open(CSV_PATH, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            out[row["pack"]][row["clip"]].append((int(row["n"]), row["text"].strip()))
    for clips in out.values():
        for lines in clips.values():
            lines.sort()
    return out


def in_order(
    clips: dict[str, list[tuple[int, str]]], which: tuple[str, ...] = REPLIES
) -> list[tuple[str, int, str]]:
    """A character's lines as (clip, n, text), in the order all.txt has them."""
    return [(clip, n, text) for clip in which for n, text in clips.get(clip, [])]


PART_CHARS = 4700  # one generation: the callouts are too many for a single take


def callout_parts(clips: dict[str, list[tuple[int, str]]]) -> list[list[tuple[str, int, str]]]:
    """The callouts, in the order they're listed, as takes short enough to generate at
    once. A clip's lines stay together."""
    parts: list[list[tuple[str, int, str]]] = [[]]
    size = 0
    for clip in CALLOUTS:
        lines = in_order(clips, (clip,))
        n = sum(len(t) + len(SEPARATOR) + 2 for _c, _n, t in lines)
        if parts[-1] and size + n > PART_CHARS:
            parts.append([])
            size = 0
        parts[-1] += lines
        size += n
    return [p for p in parts if p]


def not_recorded(pack: str, clips: dict[str, list[tuple[int, str]]]) -> list:
    """The lines the app has no clip for yet, in script order: new.txt."""
    have = PACKS_DIR / slug(pack)
    return [
        (clip, n, text)
        for clip, n, text in in_order(clips, CLIPS)
        if not (have / (f"{clip}.ogg" if n == 1 else f"{clip}_{n}.ogg")).is_file()
    ]


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


# -- scripts ----------------------------------------------------------------------------


def cmd_scripts(_args) -> None:
    lines = read_lines()
    for pack, clips in lines.items():
        for clip, items in clips.items():
            for suffix, part in batches(items):
                path = PASTE_DIR / pack / f"{clip}{suffix}.txt"
                path.parent.mkdir(parents=True, exist_ok=True)
                text = f"\n{SEPARATOR}\n".join(t for _, t in part) + "\n"
                path.write_text(text, encoding="utf-8")
        takes = {"all": in_order(clips)}
        takes |= {f"callouts_{i}": part for i, part in enumerate(callout_parts(clips), 1)}
        fresh = not_recorded(pack, clips)
        takes["new"] = fresh if len(fresh) < sum(map(len, clips.values())) else []
        (PASTE_DIR / pack / "new.txt").unlink(missing_ok=True)
        for name, found in takes.items():
            if found:
                text = f"\n{SEPARATOR}\n".join(t for _, _, t in found) + "\n"
                (PASTE_DIR / pack / f"{name}.txt").write_text(text, encoding="utf-8")
    if not VOICES_JSON.exists():
        VOICES_JSON.write_text(
            json.dumps(
                {
                    "model_id": "eleven_multilingual_v2",
                    "voice_settings": {
                        "stability": 0.45,
                        "similarity_boost": 0.75,
                        "style": 0.15,
                        "use_speaker_boost": True,
                    },
                    "packs": {
                        p: {"voice_id": "", "look_for": m["look_for"]} for p, m in PACKS.items()
                    },
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    n = sum(len(v) for c in lines.values() for v in c.values())
    print(f"Wrote {PASTE_DIR} ({n} lines).")


# -- generate (ElevenLabs API) ----------------------------------------------------------


def cmd_generate(args) -> None:
    key = os.environ.get("ELEVENLABS_API_KEY")
    if not key:
        sys.exit("Set ELEVENLABS_API_KEY first (your key from elevenlabs.io → Profile → API key).")
    cfg = json.loads(VOICES_JSON.read_text(encoding="utf-8"))
    lines = read_lines()
    wanted = set(args.pack or lines)
    for pack, clips in lines.items():
        if pack not in wanted:
            continue
        voice = cfg["packs"].get(pack, {}).get("voice_id")
        if not voice:
            print(f"Skipping {pack}: no voice_id in {VOICES_JSON.name}.")
            continue
        for clip, items in clips.items():
            for n, text in items:
                out = REC_DIR / pack / f"{clip}_{n}.mp3"
                if out.exists() and not args.force:
                    continue
                body = json.dumps(
                    {
                        "text": text,
                        "model_id": cfg.get("model_id", "eleven_multilingual_v2"),
                        "voice_settings": {
                            **cfg.get("voice_settings", {}),
                            **cfg["packs"].get(pack, {}).get("voice_settings", {}),
                        },
                    }
                ).encode()
                req = urllib.request.Request(
                    f"https://api.elevenlabs.io/v1/text-to-speech/{voice}"
                    "?output_format=mp3_44100_128",
                    data=body,
                    headers={
                        "xi-api-key": key,
                        "Content-Type": "application/json",
                        "Accept": "audio/mpeg",
                    },
                )
                for attempt in range(4):
                    try:
                        with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310
                            data = r.read()
                        break
                    except urllib.error.HTTPError as e:
                        if e.code == 429 and attempt < 3:
                            time.sleep(5 * (attempt + 1))
                            continue
                        sys.exit(f"{pack} {clip} {n}: HTTP {e.code} {e.read()[:300]!r}")
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(data)
                print(f"{pack:10} {clip:12} {n:>2}  {text}")
    print("Done. Now run:  python tools/voice_lines.py import")


# -- split ------------------------------------------------------------------------------


NUMBERS = {
    "1": "one", "2": "two", "3": "three", "4": "four", "5": "five", "6": "six", "10": "ten",
    "25": "twenty five", "30": "thirty", "50": "fifty", "75": "seventy five", "900": "nine hundred",
    "%": "percent",
    "7": "seven",
    "8": "eight",
    "9": "nine",
    "11": "eleven",
    "12": "twelve",
    "13": "thirteen",
    "14": "fourteen",
    "15": "fifteen",
    "mics": "mikes",
}  # fmt: skip


def spoken(text: str) -> list[str]:
    """The words as they sound, so "25%" and "twenty-five percent" match."""
    text = text.lower().replace("’", "'")
    text = re.sub(r"\b(?:[a-z]\.){2,}", lambda m: m[0].replace(".", "") + " ", text)  # E.T.A.
    text = text.replace("crimestat", "crime stat").replace("alright", "all right")
    out = []
    for w in re.findall(r"\d+|%|[a-z']+", text):
        out += NUMBERS.get(w, w).replace("'", "").split()
    return out


def listen(audio, rate: int) -> list[tuple[str, float, float]]:
    """Every word heard in a recording, with when it starts and ends."""
    folder = ROOT / "models" / "small.en"
    if not (folder / "model.bin").is_file():
        sys.exit(
            "The pauses alone don't tell the lines apart, and cutting by the words needs the "
            "small.en speech model. Nothing was written. Get it with: "
            "python tools/fetch_models.py small.en"
        )
    from faster_whisper import WhisperModel

    step = rate // 16_000
    n = len(audio) // step
    mono = audio[: n * step].reshape(-1, step).mean(1).astype("float32")
    model = WhisperModel(str(folder), device="cpu", compute_type="int8")
    segments, _ = model.transcribe(
        mono, language="en", word_timestamps=True, condition_on_previous_text=False
    )
    return [
        (w, float(x.start), float(x.end)) for s in segments for x in s.words for w in spoken(x.word)
    ]


def match_words(script: list[str], heard: list[str]) -> list[int | None]:
    """For each word of the script, which heard word it is (None: it wasn't heard)."""
    rows, cols = len(script), len(heard)
    best = [[0] * (cols + 1) for _ in range(rows + 1)]
    for i in range(rows - 1, -1, -1):
        for j in range(cols - 1, -1, -1):
            same = 1 + best[i + 1][j + 1] if script[i] == heard[j] else 0
            best[i][j] = max(same, best[i + 1][j], best[i][j + 1])
    out: list[int | None] = [None] * rows
    i = j = 0
    while i < rows and j < cols:
        if script[i] == heard[j] and best[i][j] == 1 + best[i + 1][j + 1]:
            out[i] = j
            i, j = i + 1, j + 1
        elif best[i + 1][j] >= best[i][j + 1]:
            i += 1
        else:
            j += 1
    return out


def drop_lead_noise(audio, rate: int):
    """Start at the voice, not at a faint crackle a radio filter left just before it."""
    import numpy as np

    from dudecmd.feedback import postprocess as pp

    gaps = pp._gaps(audio, rate)
    if not gaps:
        return audio
    start, end = (int(f * pp.FRAME_S * rate) for f in gaps[0])
    lead, voice = audio[:start], audio[end:]
    if start > 0.25 * rate or not lead.size or not voice.size:
        return audio
    level = [float(np.sqrt((x**2).mean())) for x in (lead, voice)]
    if level[0] > level[1] * 0.1:  # less than 20 dB apart: it could be a word
        return audio
    return pp.trim(audio[end - int(0.02 * rate) :], rate)


def pick_gaps(gaps: list, joins: list[float], texts: list[str]) -> list:
    """One pause for each join between two lines: long, and near where the words change.
    Each is used once, in order, so a one-word line can't end up with no sound."""
    near = 1.5  # the word times can be this far off
    none = float("-inf")
    best = [0.0] * (len(gaps) + 1)  # the joins so far, using only the first k pauses
    picked = []
    for join, text in zip(joins, texts, strict=False):
        row, took = [none], [False]
        for k, (a, b) in enumerate(gaps):
            off = max(a - join, join - b, 0.0)
            score = best[k] + (b - a) - 2 * off if off <= near else none
            took.append(score > row[k])
            row.append(max(score, row[k]))
        if row[-1] == none:
            sys.exit(f"There's no pause after this line, so nothing was written: {text}")
        best = row
        picked.append(took)
    out, k = [], len(gaps)
    for took in reversed(picked):
        while not took[k]:
            k -= 1
        k -= 1
        out.append(gaps[k])
    return out[::-1]


def split_on_words(audio, texts: list[str], words, rate: int) -> list:
    """Cut a take at the pause between each line's last word and the next line's first.
    Unlike the longest pauses, this holds up when a voice lingers inside a line."""
    from dudecmd.feedback import postprocess as pp

    lines = [spoken(t) for t in texts]
    found = match_words([w for line in lines for w in line], [w for w, _s, _e in words])
    spans, at = [], 0
    for text, line in zip(texts, lines, strict=True):
        hits = [k for k in found[at : at + len(line)] if k is not None]
        at += len(line)
        if len(hits) < max(1, len(line) * 0.6):
            sys.exit(f"Couldn't hear this line, so nothing was written: {text}")
        spans.append((hits[0], hits[-1]))
    gaps = [(a * pp.FRAME_S, b * pp.FRAME_S) for a, b in pp._gaps(audio, rate)]
    joins = [(words[a[1]][2] + words[b[0]][1]) / 2 for a, b in zip(spans, spans[1:], strict=False)]
    cuts = [int((a + b) / 2 * rate) for a, b in pick_gaps(gaps, joins, texts)]
    bounds = [0, *cuts, len(audio)]
    pieces = [audio[a:b] for a, b in zip(bounds, bounds[1:], strict=False)]
    return [drop_lead_noise(pp.trim(p, rate), rate) for p in pieces]


def cmd_split(args) -> None:
    """Cut one recording of all.txt into confirmed_1.wav, repeat_1.wav and so on."""
    from dudecmd.feedback import postprocess as pp

    lines = read_lines()
    if args.pack not in lines:
        sys.exit(f"No character called {args.pack} in {CSV_PATH}.")
    order = in_order(lines[args.pack])
    part = getattr(args, "callouts", None)
    if part:
        parts = callout_parts(lines[args.pack])
        if part > len(parts):
            sys.exit(f"There are {len(parts)} callout files, not {part}.")
        order = parts[part - 1]
    elif getattr(args, "new", False):
        order = not_recorded(args.pack, lines[args.pack])
        if not order:
            sys.exit(f"Every {args.pack} line is already recorded.")
    audio = pp.decode(Path(args.file))
    by_ear = pp.split_margin(audio, len(order)) < 1.5
    if by_ear:  # the pauses alone don't tell the lines apart: go by the words
        texts = [caption(text) for _clip, _n, text in order]
        parts = split_on_words(audio, texts, listen(audio, pp.RATE), pp.RATE)
    else:
        parts = pp.split_on_silence(audio, expected=len(order))
    if len(parts) != len(order):
        # One missing break would put every later line under the wrong name.
        sys.exit(f"Found {len(parts)} lines, expected {len(order)}. Nothing was written.")
    dest = REC_DIR / args.pack
    for (clip, n, text), part in zip(order, parts, strict=True):
        pp.write_wav(dest / f"{clip}_{n}.wav", part)
        print(f"{clip:12} {n:>2}  {part.size / pp.RATE:4.1f} s  {caption(text)}")
    print(f"{len(parts)} clips -> {dest}")
    if by_ear:
        print("  Cut by the words heard, because the pauses between lines were short.")


# -- import -----------------------------------------------------------------------------


def _find_take(folder: Path, clip: str) -> Path | None:
    """A single long take for a clip: confirmed.mp3, or any file whose name has the clip."""
    files = [p for p in folder.iterdir() if p.suffix.lower() in AUDIO_EXT]
    for p in files:
        if p.stem.lower() == clip:
            return p
    hits = [p for p in files if clip in p.stem.lower() and not re.search(r"_\d+$", p.stem)]
    return hits[0] if len(hits) == 1 else None


def _batch_takes(folder: Path, clip: str) -> list[Path]:
    """Batch recordings in order: confirmed_a.mp3, confirmed_b.mp3, ..."""
    found = [
        p
        for p in folder.iterdir()
        if p.suffix.lower() in AUDIO_EXT and re.fullmatch(rf"{clip}_[a-z]", p.stem.lower())
    ]
    return sorted(found, key=lambda p: p.stem.lower())


def _per_line(folder: Path, clip: str) -> dict[int, Path]:
    out = {}
    for p in folder.iterdir():
        m = re.fullmatch(rf"{clip}_(\d+)", p.stem.lower())
        if m and p.suffix.lower() in AUDIO_EXT:
            out[int(m.group(1))] = p
    return out


OGG_LEVEL = 0.3  # Vorbis at about 150 kbps for mono voice: sounds the same as the WAV


def write_ogg(path: Path, audio, rate: int = 48_000) -> None:
    """A pack clip as Ogg Vorbis. Encoding needs soundfile (a dev tool, not in the app)."""
    import soundfile

    path.parent.mkdir(parents=True, exist_ok=True)
    soundfile.write(path, audio, rate, format="OGG", subtype="VORBIS", compression_level=OGG_LEVEL)


def cmd_import(args) -> None:
    from dudecmd.feedback import postprocess as pp

    lines = read_lines()
    problems: list[str] = []
    made = 0
    rec_dir = Path(args.recordings) if args.recordings else REC_DIR
    packs_dir = Path(args.out) if args.out else PACKS_DIR
    for pack, clips in lines.items():
        src = rec_dir / pack
        if not src.is_dir():
            continue
        meta = PACKS.get(pack, {"description": "", "max_s": 2.0})
        dest = packs_dir / slug(pack + (" radio" if args.radio else ""))
        clips_out: dict[str, list] = {}
        for clip in CLIPS:
            if args.add and (dest / f"{clip}.ogg").is_file():
                continue
            expected = clips.get(clip, [])
            singles = _per_line(src, clip)
            batch_files = {p.stem.lower()[len(clip) :]: p for p in _batch_takes(src, clip)}
            if BATCH and (singles or batch_files):
                # Per batch of lines: the line-by-line files if all of them are there
                # (a batch redone one line at a time), otherwise the batch recording.
                takes = []
                for suffix, part in batches(expected):
                    nums = [n for n, _ in part]
                    if all(n in singles for n in nums):
                        takes += [pp.decode(singles[n]) for n in nums]
                        continue
                    take = batch_files.get(suffix)
                    if take is None:
                        problems.append(f"{pack}/{clip}{suffix}: no recording found")
                        continue
                    audio = pp.decode(take)
                    got = pp.split_on_silence(audio, expected=len(part))
                    if len(got) != len(part):
                        problems.append(
                            f"{pack}/{take.name}: found {len(got)} lines, expected "
                            f"{len(part)}. Check the pauses, or generate it again."
                        )
                    takes += got
            else:
                take = _find_take(src, clip)
                takes = []
                if take is not None:
                    audio = pp.decode(take)
                    takes = pp.split_on_silence(audio, expected=len(expected) or None)
                    if expected and len(takes) != len(expected):
                        problems.append(
                            f"{pack}/{clip}: found {len(takes)} lines in {take.name}, "
                            f"expected {len(expected)}. Check the pauses between lines."
                        )
                    elif expected and pp.split_margin(audio, len(expected)) < 1.3:
                        problems.append(
                            f"{pack}/{clip}: the breaks between lines in {take.name} are "
                            "barely longer than pauses inside lines; listen to check the split."
                        )
                if singles and (take is None or len(takes) == len(expected)):
                    # Lines redone one at a time (confirmed_7.mp3) replace that line.
                    if take is None:
                        takes = [pp.decode(singles[k]) for k in sorted(singles)]
                    else:
                        for n, path in singles.items():
                            if 1 <= n <= len(takes):
                                takes[n - 1] = pp.decode(path)
                if not takes:
                    if expected:
                        problems.append(f"{pack}/{clip}: no recording found")
                    continue
            clips_out[clip] = [pp.process(t, radio_filter=args.radio) for t in takes]
        if args.add and not clips_out:
            continue
        if not args.add and not (clips_out.get("confirmed") and clips_out.get("repeat")):
            problems.append(f"{pack}: needs at least confirmed and repeat; skipped")
            continue
        if dest.exists() and not args.add:
            for old in (*dest.glob("*.wav"), *dest.glob("*.ogg")):
                old.unlink()
        for clip, audios in clips_out.items():
            for i, audio in enumerate(audios, 1):
                name = f"{clip}.ogg" if i == 1 else f"{clip}_{i}.ogg"
                write_ogg(dest / name, audio)
                secs = audio.size / pp.RATE
                # "Unavailable" explains something, so it may run a little longer.
                limit = meta["max_s"] + {"unavailable": 0.8}.get(
                    clip, 4.0 if clip in SPECIAL else 2.0 if clip in CALLOUTS else 0
                )
                if secs > limit:
                    problems.append(f"{pack}/{name}: {secs:.1f} s (aim for {limit:.1f} s)")
                made += 1
        name = pack + (" (Radio)" if args.radio else "")
        captions = {}
        if args.add and (dest / "pack.json").is_file():
            was = json.loads((dest / "pack.json").read_text(encoding="utf-8"))
            captions = was.get("captions", {})
        for clip, audios in clips_out.items():
            texts = [t for _, t in clips.get(clip, [])]
            if len(texts) == len(audios):  # only when every line lined up
                for i, text in enumerate(texts, 1):
                    captions[f"{clip}.ogg" if i == 1 else f"{clip}_{i}.ogg"] = caption(text)
        (dest / "pack.json").write_text(
            json.dumps(
                {
                    "name": name,
                    "author": "NOVA",
                    "description": meta["description"],
                    "license": "Voices generated with ElevenLabs under the creator's plan.",
                    **({"captions": dict(sorted(captions.items()))} if captions else {}),
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"{name}: {sum(len(v) for v in clips_out.values())} clips -> {dest}")
    print(f"{made} clips written.")
    for p in problems:
        print("  !", p)


# -- record -----------------------------------------------------------------------------

RECORD_PATH = ROOT / "docs" / "VOICE_LINES.md"
IDEAS = "## Ideas\n"  # from here down the file is written by hand, and kept
WHEN = {
    "confirmed": "A command ran",
    "repeat": "It didn't catch what you said",
    "unavailable": "The command has no keybind",
    "aborted": "A Sequence or hold was stopped",
    "morning": "Taking the controls, 5:00 to 12:00",
    "afternoon": "Taking the controls, 12:00 to 17:00",
    "evening": "Taking the controls, 17:00 to 22:00",
    "night": "Taking the controls, 22:00 to 5:00",
    "welcomeback": "Back in a ship after 15 minutes to 4 hours away, anywhere",
    "respawn": "Waking up after dying",
    "qtaboutone": "A quantum trip of 1:00 to 1:25 starts (if the player allows it)",
    "qtundertwo": "A quantum trip of 1:25 to 1:50 starts",
    "qtabouttwo": "A quantum trip of 1:50 to 2:30 starts",
    "qtunderthree": "A quantum trip of 2:30 to 2:50 starts",
    "qtaboutthree": "A quantum trip of 2:50 to 3:30 starts",
    "qtunderfour": "A quantum trip of 3:30 to 3:50 starts",
    "qtaboutfour": "A quantum trip of 3:50 to 4:30 starts",
    "qtunderfive": "A quantum trip of 4:30 to 4:50 starts",
    "qtaboutfive": "A quantum trip of 4:50 to 5:30 starts",
    "qtundersix": "A quantum trip of 5:30 to 5:50 starts",
    "qtaboutsix": "A quantum trip of 5:50 to 6:30 starts",
    "qtaboutseven": "A quantum trip of 6:30 to 7:30 starts",
    "qtabouteight": "A quantum trip of 7:30 to 8:30 starts",
    "qtaboutnine": "A quantum trip of 8:30 to 9:30 starts",
    "qtaboutten": "A quantum trip of 9:30 to 10:30 starts",
    "qtabouteleven": "A quantum trip of 10:30 to 11:30 starts",
    "qtabouttwelve": "A quantum trip of 11:30 to 12:30 starts",
    "qtaboutthirteen": "A quantum trip of 12:30 to 13:30 starts",
    "qtaboutfourteen": "A quantum trip of 13:30 to 14:30 starts",
    "qtaboutfifteen": "A quantum trip of 14:30 to 15:30 starts",
    "qtfive": "Five minutes of quantum travel left. Off to start with",
    "qtthree": "Three minutes of quantum travel left. Off to start with",
    "qtone": "One minute of quantum travel left. Off to start with",
    "arrived": "Quantum travel ends at its destination, after 90 seconds or more",
    "landed": "Down for 3 seconds after a flight, anywhere. Not twice in 90 seconds",
    "landedport": "The same, at a station or city (mixed with `landed`)",
    "landedwild": "The same, out on a planet or moon (mixed with `landed`)",
    "needrepair": "Down at a station or city with the hull under 95%",
    "needfuel": "Down at a station or city with hydrogen or quantum under 50%",
    "needboth": "Down at a station or city needing both",
    "backport": "Back after 15 minutes, still at a station or city (mixed with `welcomeback`)",
    "backwild": "Back after 15 minutes, still out in the wild (mixed with `welcomeback`)",
    "shieldhit": "First shield hit of a fight",
    "shielddown": "Shields are gone",
    "hullhit": "First hull hit of a fight",
    "hullthreequarters": "Hull falls to 75%",
    "hullhalf": "Hull falls to 50%",
    "hullquarter": "Hull falls to 25%",
    "targeted": "Someone targets the ship. Once, until it's been clear for 30 seconds",
    "missilelock": "Someone has a missile lock on the ship",
    "missile": "A missile is in the air, every 6 seconds",
    "fall": "Leaving your seat in gravity without having landed",
    "sinking": "Falling over 40 m/s with little room left for the ship to stop",
    "pullup": "About to hit the ground: under 4 seconds, or 3 in a slow drop",
    "heightkilometer": "Coming down through 1 kilometer",
    "heightfivehundred": "Coming down through 500 meters",
    "heightthreehundred": "Coming down through 300 meters",
    "heighthundred": "Coming down through 100 meters",
    "gearup": "Under 50 meters and slow with the gear up, after a minute well clear of the ground",
    "doorsopen": "Flying over 10 m/s with a door open for 3 seconds",
    "unlocked": "Up from a landed, unlocked ship for 20 seconds, away from stations and cities",
    "powertrouble": "The power warning light is red for 3 seconds",
    "coolingtrouble": "The cooling warning light is red for 3 seconds",
    "thrustertrouble": "The thruster warning light is red for 3 seconds, away from quantum travel",
    "decoyslow": "A quarter of the decoys left",
    "decoysout": "No decoys left",
    "noiselow": "A quarter of the noise left",
    "noiseout": "No noise left",
    "gravityin": "Entering gravity, except when a jump stays at the same planet",
    "gravityinplanet": "The same, at a planet (mixed with `gravityin`)",
    "gravityinmoon": "The same, at a moon (mixed with `gravityin`)",
    "gravityout": "Out of gravity for 3 seconds, not by quantum travel, where there's air",
    "gravityoutplanet": "The same, at a planet (mixed with `gravityout`)",
    "gravityoutmoon": "The same, at a moon (mixed with `gravityout`)",
    "armisticein": "Flying into an armistice zone",
    "armisticeout": "Flying out of an armistice zone",
    "fuellow": "Hydrogen falls to 25%",
    "fuelcritical": "Hydrogen falls to 10%",
    "qfuellow": "Quantum fuel falls to 25%",
    "qfuelcritical": "Quantum fuel falls to 10%",
    "foodlow": "Food falls to 25%",
    "foodcritical": "Food falls to 10%",
    "waterlow": "Water falls to 25%",
    "watercritical": "Water falls to 10%",
    "oxygen": "Oxygen starts falling",
    "oxygenfalling": "Oxygen is still falling, every 4 seconds",
    "oxygencritical": "Oxygen is falling, under 25%",
    "oxygenstable": "Oxygen has held steady for 1.5 seconds",
    "helmetoff": "You leave your seat with your helmet off, except in a hangar",
    "helmetair": "Your helmet is off where there's no air to breathe",
    "helmetboard": "You take the controls of a ship with your helmet off, after any greeting",
    "toohot": "On foot in 60 °C or more for 3 seconds",
    "toocold": "On foot in -50 °C or less for 3 seconds",
    "radiation": "On foot in radiation for 3 seconds",
    "objectivedone": "An objective of the tracked contract is done",
    "contractten": "10 minutes left on the tracked contract",
    "contracttwo": "2 minutes left on the tracked contract",
    "crimeone": "CrimeStat goes up to 1",
    "crimetwo": "CrimeStat goes up to 2",
    "crimethree": "CrimeStat goes up to 3: a bounty",
    "crimefour": "CrimeStat goes up to 4",
    "crimefive": "CrimeStat goes up to 5",
    "crimeclear": "CrimeStat is cleared",
    "undock": 'You say "undock" while docked, instead of `confirmed`',
    "statusgood": 'You say "status report" and nothing is wrong',
    **{c: f"Status report, joined with a state: “{name}: …”" for c, name in PARTS.items()},
    **{c: f"Status report, joined with a part: “…: {name}”" for c, name in STATES.items()},
}


def record_text(ideas: str = "") -> str:
    """docs/VOICE_LINES.md: every line type, and how many each character voice has."""
    counts: dict[str, dict[str, int]] = {}
    captions: dict[str, dict[str, str]] = {}
    for folder in sorted(PACKS_DIR.iterdir()):
        meta = folder / "pack.json"
        if not meta.is_file():
            continue
        data = json.loads(meta.read_text(encoding="utf-8"))
        if not data.get("captions"):
            continue  # tones, not a character
        name = data["name"]
        captions[name] = data["captions"]
        counts[name] = {c: 0 for c in CLIPS}
        for f in data["captions"]:
            counts[name][re.sub(r"(_\d+)?\.ogg$", "", f)] += 1
    # The fullest voice first: it's the one the others are catching up with.
    voices = sorted(counts, key=lambda v: (-sum(counts[v].values()), v.casefold()))
    first = voices[0]
    head = f"| Clip | When it plays | Example | {' | '.join(voices)} |\n"
    head += "|---|---|---|" + "--:|" * len(voices) + "\n"

    def row(clip: str) -> str:
        nums = [str(counts[v][clip] or "–") for v in voices]
        example = captions[first].get(f"{clip}.ogg", "Not recorded yet")
        return f"| `{clip}` | {WHEN[clip]} | {example} | {' | '.join(nums)} |\n"

    out = (
        "# Voice Lines\n\n"
        "Every type of line a character voice can have, when it plays, and how many each "
        "voice has recorded. It's the list to work from when giving another voice the same "
        "depth.\n\n"
        "The tables are made from the voices themselves. Update them after an import, or "
        "after adding a type, with:\n\n"
        "```powershell\n.venv\\Scripts\\python.exe tools\\voice_lines.py record\n```\n\n"
        "## Replies\n\nWhat a voice says back to a command. Every voice needs these.\n\n"
    )
    out += head + "".join(row(c) for c in REPLIES)
    out += (
        "\n## Callouts\n\nWhat a voice says on its own as you play. A voice speaks up "
        "about whatever it has lines for. Three lines or more of each keeps them fresh.\n\n"
    )
    out += head + "".join(row(c) for c in CALLOUTS)
    out += "\n## Special Replies\n\nSaid to one command. "
    out += "One line is enough.\n\n"
    out += head + "".join(row(c) for c in SPECIAL)
    out += "\n## Still to Record\n\n"
    for v in voices:
        missing = [c for c in CLIPS if not counts[v][c]]
        if missing:
            names = ", ".join(f"`{c}`" for c in missing)
            if missing == [*CALLOUTS, *SPECIAL]:
                names = "every callout and special reply"
            out += f"- **{v}:** {names}\n"
    if out.endswith("Still to Record\n\n"):
        out += "Nothing right now.\n"
    return out + "\n" + IDEAS + (ideas or "\nTypes of line to consider next.\n")


def cmd_record(_args) -> None:
    old = RECORD_PATH.read_text(encoding="utf-8") if RECORD_PATH.is_file() else ""
    RECORD_PATH.write_text(record_text(old.partition(IDEAS)[2]), encoding="utf-8")
    print(f"Wrote {RECORD_PATH}.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--cast", default=DEFAULT_CAST, help="use voice-lines/<cast>/ (lines.csv and cast.json)"
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scripts", help="write paste-ready text files")
    g = sub.add_parser("generate", help="make every line with the ElevenLabs API")
    g.add_argument("--pack", action="append", help="only this pack (repeatable)")
    g.add_argument("--force", action="store_true", help="redo lines that already exist")
    c = sub.add_parser("split", help="cut one recording of all.txt into separate clips")
    c.add_argument("file", help="the recording")
    c.add_argument("--pack", required=True, help="the character it belongs to")
    c.add_argument("--callouts", type=int, metavar="N", help="it's a recording of callouts_N.txt")
    c.add_argument("--new", action="store_true", help="it's a recording of new.txt")
    sub.add_parser("record", help="update docs/VOICE_LINES.md, the list of every line type")
    i = sub.add_parser("import", help="build voice packs from voice-lines/recordings")
    i.add_argument(
        "--add", action="store_true", help="only add kinds of line a pack doesn't have yet"
    )
    i.add_argument("--radio", action="store_true", help="add a light radio filter")
    i.add_argument("--recordings", help=f"read from here instead of {REC_DIR}")
    i.add_argument("--out", help=f"write packs here instead of {PACKS_DIR}")
    args = ap.parse_args()
    use_cast(args.cast)
    cmds = {
        "scripts": cmd_scripts,
        "generate": cmd_generate,
        "split": cmd_split,
        "import": cmd_import,
        "record": cmd_record,
    }
    cmds[args.cmd](args)


if __name__ == "__main__":
    main()
