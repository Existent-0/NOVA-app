"""Play a telemetry recording back as if the game were running, for work without the game.

    python tools/replay_telemetry.py [recording.sctelemetry] [--port 2942]

Serves the frames on 127.0.0.1 (port 2942 by default, the game's) in a loop at 20 a second,
with the passphrase "replay". With no recording it serves a made-up flight. Turn on Game Link
in NOVA's Diagnostics with NOVA_GAME_LINK_PASSPHRASE=replay set, and it connects.
Game actions are answered OK and printed.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dudecmd.telemetry import capture, replay  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("recording", nargs="?")
    ap.add_argument("--port", type=int, default=2942)
    ap.add_argument("--passphrase", default="replay")
    args = ap.parse_args()
    frames = capture.read(Path(args.recording)) if args.recording else replay.sample_frames()
    if not frames:
        sys.exit("That recording has no frames.")
    game = replay.FakeGame(frames, passphrase=args.passphrase, port=args.port).start()
    print(f"Serving {len(frames)} frames on 127.0.0.1:{game.port}. Ctrl+C to stop.")
    seen = 0
    try:
        while True:
            time.sleep(0.2)
            for name, hold in game.triggered[seen:]:
                print(f"  action {name}" + (f" held {hold} ms" if hold else ""))
            seen = len(game.triggered)
    except KeyboardInterrupt:
        pass
    finally:
        game.stop()


if __name__ == "__main__":
    main()
