"""dudecmd-voice: run the voice pipeline from a console (without the UI).

Examples:
  dudecmd-voice --channel "X:\\StarCitizen\\LIVE" --ptt capslock
  dudecmd-voice --find "landing"
  dudecmd-voice --add "landing gear=spaceship_movement/v_toggle_landing_system"
  dudecmd-voice --wav clip1.wav clip2.wav     (recognize files, press nothing)
  dudecmd-voice --list-devices | --benchmark
"""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import time
from pathlib import Path

from dudecmd.input.activation import TimingSettings
from dudecmd.input.base import InputSender
from dudecmd.input.keymap import KeyInfo
from dudecmd.store.commands import Command, load_commands, save_commands
from dudecmd.store.config import load_config, save_config
from dudecmd.store.files import data_root


class DrySender(InputSender):
    """Sends nothing; used by --dry-run and --wav."""

    dry = True

    def __init__(self) -> None:
        self.sent: list[str] = []

    def press(self, key: KeyInfo) -> None:
        self.sent.append(f"down {key.token}")

    def release(self, key: KeyInfo) -> None:
        self.sent.append(f"up {key.token}")

    def wheel(self, key: KeyInfo) -> None:
        self.sent.append(f"wheel {key.token}")

    def is_physically_down(self, key: KeyInfo) -> bool:
        return False


def save_debug_clip(audio) -> None:
    """Opt-in debug mode: the only time audio is written to disk."""
    import threading
    import wave

    import numpy as np

    def write():
        folder = data_root() / "logs" / "debug_audio"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / (time.strftime("%H%M%S") + f"_{int(time.time() * 1000) % 1000:03d}.wav")
        pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(pcm.tobytes())
        _print(f"  saved {path}")

    threading.Thread(target=write, daemon=True).start()


def mic_test(seconds: float = 8.0) -> int:
    """Listen on every input at once while the user talks; show which one hears them."""
    import math
    import sys as _sys

    import numpy as np
    import sounddevice as sd

    from dudecmd.speech.capture import SAMPLE_RATE, list_input_devices

    peaks: dict[int, float] = {}
    loud: dict[int, int] = {}  # 100 ms blocks above -35 dBFS (speech-like)
    streams = []
    names = {}
    for d in list_input_devices():
        names[d.index] = d.name
        peaks[d.index] = 0.0
        loud[d.index] = 0

        def cb(indata, frames, t, status, i=d.index):
            x = indata[:, 0]
            p = float(np.max(np.abs(x))) if x.size else 0.0
            peaks[i] = max(peaks[i], p)
            if p > 0.018:
                loud[i] += 1

        try:
            s = sd.InputStream(
                device=d.index,
                channels=1,
                samplerate=SAMPLE_RATE,
                blocksize=1600,
                dtype="float32",
                callback=cb,
                extra_settings=sd.WasapiSettings(auto_convert=True),
            )
            s.start()
            streams.append(s)
        except Exception as exc:
            _print(f"  can't open {d.name}: {exc}")
            peaks.pop(d.index)
    _print(f"Talk normally for {seconds:.0f} seconds (count to ten)...")
    end = time.time() + seconds
    while time.time() < end:
        _sys.stdout.write(f"\r  {end - time.time():4.1f} s left ")
        _sys.stdout.flush()
        time.sleep(0.1)
    _print("")
    for s in streams:
        s.stop()
        s.close()

    def db(p):
        return 20 * math.log10(max(p, 1e-6))

    ranked = sorted(peaks, key=lambda i: peaks[i], reverse=True)
    _print(f"{'peak':>9}  {'voice':>6}  device")
    for i in ranked:
        bar = "#" * max(0, int((db(peaks[i]) + 60) / 3))
        _print(f"{db(peaks[i]):6.0f} dB  {loud[i] / 10:5.1f}s  {names[i]}  {bar}")
    heard = [i for i in ranked if loud[i] >= 5]
    if heard:
        _print("\nThese mics heard you (any of them works):")
        for i in heard:
            _print(f'  --mic "{names[i]}"')
        _print(
            "Loudest isn't best: an open webcam or desk mic also picks up game sound.\n"
            "Pick the mic you talk into (your headset, or Sonar if it carries your headset)."
        )
    else:
        _print("\nNo microphone heard speech. Check that your mic isn't muted.")
    return 0


def key_probe(key: str, mic: str | None, seconds: float = 15.0) -> int:
    """Record the mic while logging a key's state and the front window, every 100 ms.

    Shows whether holding a key (e.g. the game's own voice-chat key) silences the mic.
    Windows only.
    """
    import math
    import os

    import numpy as np
    import sounddevice as sd

    from dudecmd import system

    if not system.IS_WINDOWS:
        _print("The key probe only works on Windows.")
        return 2
    from dudecmd.input.keymap import lookup
    from dudecmd.speech.capture import SAMPLE_RATE, find_device
    from dudecmd.system import windows_input as ws

    info = lookup(key)
    if info is None:
        _print(f"Unknown key {key!r}")
        return 2
    vk = ws.vk_for(info)
    idx = find_device(mic)
    levels: list[float] = []

    def cb(indata, frames, t, status):
        levels.append(float(np.max(np.abs(indata[:, 0]))) if frames else 0.0)

    stream = sd.InputStream(
        device=idx,
        channels=1,
        samplerate=SAMPLE_RATE,
        blocksize=1600,
        dtype="float32",
        callback=cb,
        extra_settings=sd.WasapiSettings(auto_convert=True),
    )
    user32 = ws.user32
    _print(
        f"Recording {mic or 'default mic'} for {seconds:.0f} s.\n"
        f"Count out loud the WHOLE time. Switch to Star Citizen, and in the middle\n"
        f"hold {key} for about 3 seconds (keep counting), then let go."
    )
    rows = []
    stream.start()
    end = time.time() + seconds
    while time.time() < end:
        time.sleep(0.1)
        held = bool(user32.GetAsyncKeyState(vk) & 0x8000)
        image = ws.process_image(ws.window_pid(ws.foreground_window())) or "?"
        lv = levels[-1] if levels else 0.0
        rows.append((held, os.path.basename(image), lv))
    stream.stop()
    stream.close()

    def db(p):
        return 20 * math.log10(max(p, 1e-6))

    lines = []
    for i, (held, app, lv) in enumerate(rows):
        bar = "#" * max(0, int((db(lv) + 60) / 3))
        lines.append(
            f"{i / 10:5.1f}s  {'HELD' if held else '    '}  {app:<22} {db(lv):6.0f} dB {bar}"
        )
    out = data_root() / "logs" / "key_probe.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    for ln in lines:
        _print(ln)
    on = [db(lv) for h, _, lv in rows if h]
    off = [db(lv) for h, _, lv in rows if not h]
    if on and off:
        _print(
            f"\nAverage peak while {key} held: {sum(on) / len(on):.0f} dB, "
            f"released: {sum(off) / len(off):.0f} dB   (saved to {out})"
        )
    else:
        _print(f"\n{key} was never held during the test. (Saved to {out})")
    return 0


def _single_instance() -> bool:
    from dudecmd.system import single_instance

    return single_instance()


def _print(text: str) -> None:
    print(text, flush=True)


def load_index(channel: str):
    from dudecmd.importer.channel import import_channel

    return import_channel(Path(channel))


def build(args, config, index, *, dry: bool):
    from dudecmd.feedback.packs import discover_packs
    from dudecmd.feedback.player import FeedbackPlayer, FeedbackSettings
    from dudecmd.matching.matcher import PRESETS, Matcher
    from dudecmd.pipeline import ActivityLog, VoicePipeline
    from dudecmd.speech.engine import SpeechEngine

    rec = config["recognition"]
    fb = config["feedback"]
    packs = discover_packs()
    pack = next((p for p in packs if p.name == fb["pack"]), packs[0] if packs else None)
    feedback = FeedbackPlayer(
        FeedbackSettings(
            pack,
            config["audio"]["output_device"],
            fb["volume"],
            fb["confirmed_on"],
            fb["repeat_on"],
            fb["aborted_on"],
            fb["unavailable_on"],
        )
    )
    t = time.perf_counter()
    engine = SpeechEngine(rec["tier"])
    _print(
        f"Speech model {rec['tier']} on {engine.device} loaded in {time.perf_counter() - t:.1f} s"
    )
    matcher = Matcher(threshold=PRESETS[rec["sensitivity"]], fillers=tuple(rec["fillers"]))
    commands = load_commands()
    if dry:
        sender, guard, timer = DrySender(), None, None
    else:
        from dudecmd import system

        sender, guard, timer = system.make_sender(config["behavior"]["only_when_game_focused"])
    activity = ActivityLog(data_root() / "logs" / "activity.log")
    activity.listeners.append(lambda e: _print(e.line().replace("\t", "  |  ")))
    pipeline = VoicePipeline(
        engine=engine,
        matcher=matcher,
        commands=commands,
        index=index,
        sender=sender,
        guard=guard,
        feedback=feedback,
        activity=activity,
        timing=TimingSettings.from_config(config),
        on_state=lambda s: _print(f"[{s}]") if args.verbose else None,
        timer_ctx=timer,
    )
    return pipeline, commands


def cmd_find(index, text: str) -> None:
    from dudecmd.importer.display import badge

    words = text.lower().split()
    for a in index.actions:
        hay = f"{a.label} {a.id} {a.category}".lower()
        if all(w in hay for w in words):
            binds = "  ".join(badge(b, index.devices) for b in a.binds) or "-"
            _print(f"{a.id:<55} {a.label:<40} {a.status:<14} {binds}")


def cmd_add(index, spec: str) -> int:
    from dudecmd.matching.conflicts import check_phrases

    if "=" not in spec:
        _print('Use --add "phrase one|phrase two=action_id"')
        return 2
    phrases_part, action_id = spec.rsplit("=", 1)
    phrases = [p.strip() for p in phrases_part.split("|") if p.strip()]
    action = next((a for a in index.actions if a.id == action_id.strip()), None)
    if action is None:
        _print(f"No action {action_id!r}. Use --find to look it up.")
        return 2
    cs = load_commands()
    existing = next((c for c in cs.commands if c.action_id == action.id), None)
    target_id = existing.id if existing else cs.new_id()
    others = {c.id: c.phrases for c in cs.commands}
    conflicts = check_phrases(target_id, phrases, others)
    for c in conflicts:
        other = cs.get(c.other_command_id)
        _print(f"{'BLOCKED' if c.blocking else 'warning'}: '{c.phrase}' vs '{c.other_phrase}' "
               f"({other.action_id if other else c.other_command_id}): {c.message}")  # fmt: skip
    if any(c.blocking for c in conflicts):
        return 1
    if existing:
        existing.phrases += [p for p in phrases if p not in existing.phrases]
    else:
        cs.commands.append(Command(target_id, action.id, phrases))
    save_commands(cs)
    _print(f"{action.label} ({action.status}): {phrases}")
    if action.is_toggle:
        _print(
            "  Toggle control: this presses the same toggle every time, whatever the phrase says."
        )
    return 0


def run_wav(args, config, index) -> int:
    from dudecmd.speech.benchmark import load_wav

    pipeline, _ = build(args, config, index, dry=True)
    for f in args.wav:
        audio = load_wav(Path(f))
        t = time.perf_counter()
        d = pipeline.process(audio, t)
        if d.plan is not None:
            from dudecmd.pipeline import Job

            pipeline.run_job(Job(d, t))
        _print(f"  {f}: {' '.join(d.plan.describe()) if d.plan else d.note}")
    return 0


def run_live(args, config, index) -> int:
    from dudecmd.speech.capture import Microphone
    from dudecmd.system import lower_process_priority
    from dudecmd.triggers.base import HookTriggerSource, PushToTalkState, Trigger

    if not _single_instance():
        _print("NOVA is already running (another window or the app). Close it first.")
        return 3
    triggers = [Trigger.parse(t) for t in config["push_to_talk"]["triggers"]]
    if not triggers:
        _print("No push-to-talk key. Add one with --ptt KEY (e.g. --ptt capslock, --ptt lalt+v).")
        return 2
    lower_process_priority()
    pipeline, commands = build(args, config, index, dry=args.dry_run)
    if not commands.phrases():
        _print("No voice commands yet. Add some with --add.")
    mic = Microphone(config["audio"]["input_device"])
    mic.open()
    if mic.fell_back:
        _print(f"warning: mic {mic.device_name!r} not found; using the default instead.")
    _print(f"Mic: {mic.opened_name}")

    def on_start():
        mic.buffer.start()
        pipeline.recording_started()

    def on_stop():
        t = time.perf_counter()
        audio = mic.buffer.stop()
        pipeline.recording_finished(audio, t)
        if args.debug_audio and audio is not None:
            save_debug_clip(audio)

    source = HookTriggerSource(PushToTalkState(triggers, on_start, on_stop))
    pipeline.start()
    source.start()
    labels = ", ".join(t.label() for t in triggers)
    _print(f"Ready. Hold {labels} and speak. {len(commands.commands)} commands. Ctrl+C to quit.")
    if args.dry_run:
        _print("Dry run: nothing is sent to the game.")
    stop = False

    def handler(*_):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, handler)
    last_blocks, stalled_since, warned = -1, None, False
    try:
        while not stop:
            time.sleep(0.2)
            # Watchdog: the stream delivers ~33 blocks/s; a frozen count means the mic died.
            now, blocks = time.monotonic(), mic.buffer.blocks
            if blocks != last_blocks:
                last_blocks, stalled_since = blocks, None
                if warned:
                    _print("Mic is sending audio again.")
                    warned = False
            elif stalled_since is None:
                stalled_since = now
            elif now - stalled_since > 2 and not warned:
                _print(f"warning: no audio from {mic.opened_name} for 2 s. Unplugged or "
                       "disabled? Voice commands won't work until it's back.")  # fmt: skip
                warned = True
    finally:
        source.stop()
        pipeline.stop()
        mic.close()
        if pipeline.commands_dirty:
            save_commands(commands)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="dudecmd-voice", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    ap.add_argument("--channel", help="Star Citizen channel folder (saved for next time)")
    ap.add_argument("--ptt", action="append", help="push-to-talk key/button (saved), repeatable")
    ap.add_argument("--mic", help="input device name (saved)")
    ap.add_argument("--speaker", help="output device name for feedback clips (saved)")
    ap.add_argument("--tier", choices=["light", "standard", "accurate"], help="model (saved)")
    ap.add_argument("--sensitivity", choices=["strict", "normal", "loose"], help="(saved)")
    ap.add_argument("--find", metavar="TEXT", help="search actions by name")
    ap.add_argument("--add", metavar="PHRASES=ACTION_ID", help='"a|b=action_id"')
    ap.add_argument("--list-commands", action="store_true")
    ap.add_argument("--wav", nargs="+", help="recognize 16 kHz WAV files instead of the mic")
    ap.add_argument("--dry-run", action="store_true", help="listen, but send nothing")
    ap.add_argument("--debug-audio", action="store_true",
                    help="save each clip as a WAV in logs/debug_audio")  # fmt: skip
    ap.add_argument("--list-devices", action="store_true")
    ap.add_argument("--mic-test", action="store_true", help="find the mic that hears you")
    ap.add_argument("--key-probe", metavar="KEY", help="does holding KEY silence the mic?")
    ap.add_argument("--benchmark", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING)

    config = load_config()
    changed = False
    if args.channel:
        ch = str(Path(args.channel))
        if ch not in config["channels"]:
            config["channels"].append(ch)
        config["active_channel"], changed = ch, True
    if args.ptt:
        config["push_to_talk"]["triggers"], changed = args.ptt, True
    for arg, section, key in (
        (args.mic, "audio", "input_device"),
        (args.speaker, "audio", "output_device"),
        (args.tier, "recognition", "tier"),
        (args.sensitivity, "recognition", "sensitivity"),
    ):
        if arg:
            config[section][key], changed = arg, True
    if changed:
        save_config(config)

    if args.mic_test:
        return mic_test()
    if args.key_probe:
        return key_probe(args.key_probe, args.mic or config["audio"]["input_device"])
    if args.list_devices:
        from dudecmd.feedback.player import list_output_devices
        from dudecmd.speech.capture import list_input_devices

        _print("Inputs:")
        for d in list_input_devices():
            _print(f"  {'*' if d.is_default else ' '} {d.name}")
        _print("Outputs:")
        for _, n in list_output_devices():
            _print(f"    {n}")
        return 0
    if args.benchmark:
        from dudecmd.speech.benchmark import run_benchmark
        from dudecmd.speech.engine import SpeechEngine

        e = SpeechEngine("standard")
        r = run_benchmark(e)
        _print(f"Standard on {r.device}: {r.decode_ms:.0f} ms ({r.transcript!r}). "
               f"Recommended tier: {r.recommended_tier}.")  # fmt: skip
        return 0
    if args.list_commands:
        for c in load_commands().commands:
            _print(f"{c.id}  {c.action_id:<55} {c.phrases}{'' if c.enabled else ' (off)'}")
        return 0

    if not config["active_channel"]:
        _print("Pick the game channel folder first: --channel <...\\StarCitizen\\LIVE>")
        return 2
    index = load_index(config["active_channel"])
    for w in index.warnings:
        _print(f"warning: {w}")
    if args.find:
        cmd_find(index, args.find)
        return 0
    if args.add:
        return cmd_add(index, args.add)
    if args.wav:
        return run_wav(args, config, index)
    return run_live(args, config, index)


if __name__ == "__main__":
    sys.exit(main())
