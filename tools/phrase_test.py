"""Offline accuracy + latency check for the voice pipeline (no mic, nothing sent).

Feeds WAV files through the real pipeline (silence trim, Whisper, matcher, bind choice,
key plan, dry executor) and reports how many fired the expected command.

  python tools/phrase_test.py <folder> [--noise 0.02] [--tier standard]

The folder holds phrases.txt (one phrase per line) and NN_*.wav files, where NN is the
0-based line number of the phrase spoken in that file. Commands come from the normal
commands.json (DUDECMD_HOME), so add them first with dudecmd-voice --add.
"""

from __future__ import annotations

import argparse
import statistics
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dudecmd.pipeline import EXECUTE, NOT_AVAILABLE, Job  # noqa: E402
from dudecmd.speech.benchmark import load_wav  # noqa: E402
from dudecmd.store.config import load_config  # noqa: E402
from dudecmd.voice_cli import build, load_index  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", type=Path)
    ap.add_argument("--noise", type=float, default=0.0, help="add white noise (RMS)")
    ap.add_argument("--tier")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    config = load_config()
    if args.tier:
        config["recognition"]["tier"] = args.tier
    index = load_index(config["active_channel"])

    class A:
        verbose = False

    pipeline, commands = build(A, config, index, dry=True)
    pipeline.activity.listeners.clear()
    pipeline.feedback.settings.pack = None  # silent
    phrases = (args.folder / "phrases.txt").read_text(encoding="utf-8").splitlines()
    by_phrase = {p: c for c in commands.commands for p in c.phrases}
    rng = np.random.default_rng(7)

    ok = 0
    total = 0
    latencies = []
    for wav in sorted(args.folder.glob("*.wav")):
        expected_phrase = phrases[int(wav.name[:2])]
        expected = by_phrase.get(expected_phrase)
        audio = load_wav(wav)
        # Pad like a real push-to-talk clip: pre-roll before, a short tail after.
        audio = np.concatenate([np.zeros(4800, np.float32), audio, np.zeros(3200, np.float32)])
        if args.noise:
            audio = audio + rng.normal(0, args.noise, audio.size).astype(np.float32)
        t = time.perf_counter()
        d = pipeline.process(audio, t)
        latency = None
        if d.kind == EXECUTE:
            job = pipeline._exec_q.get_nowait()
            pipeline.run_job(Job(job.decision, t))
            latency = pipeline.last_latency_ms
            latencies.append(latency)
        got = d.command.id if d.command else None
        hit = expected is not None and got == expected.id
        # A matched command with no keyboard bind still counts as recognized correctly.
        status = "OK " if hit else "BAD"
        ok += hit
        total += 1
        what = d.kind if d.kind != NOT_AVAILABLE else f"unavailable ({d.note})"
        lat = f"{latency:4.0f} ms" if latency is not None else "      "
        print(f"{status} {wav.name:<24} {d.match.transcript!r:<32} -> {what:<34} {lat}")
    print(f"\n{ok}/{total} recognized as the right command")
    if latencies:
        print(
            f"release -> first key event: median {statistics.median(latencies):.0f} ms, "
            f"max {max(latencies):.0f} ms over {len(latencies)} presses"
        )
    return 0 if ok >= total * 0.95 else 1


if __name__ == "__main__":
    sys.exit(main())
