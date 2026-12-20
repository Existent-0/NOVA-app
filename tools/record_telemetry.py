"""Record what the game's telemetry says while you play, to build and test against later.

    python tools/record_telemetry.py [out.sctelemetry] [--keep-identity] [--seconds N]

Needs Star Citizen 5.0 or later with Game Telemetry turned on (Options › Comms, FOIP, VR &
Head Tracking). The passphrase is read from your profile, as the app does. Stop with Ctrl+C.

The file stays on this PC. Your handle and aUEC balance are blanked unless you pass
--keep-identity. Play it back with tools/replay_telemetry.py, or open it in CIG's
Telemetry Viewer (same format).
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dudecmd.telemetry import capture, client, passphrase  # noqa: E402


def game_channels(folder: str | None) -> list[Path]:
    if folder:
        return passphrase.channels_near(folder)
    from dudecmd.store.config import load_config

    return passphrase.channels_from_config(load_config())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="where to save (default: recordings/<time>)")
    ap.add_argument("--keep-identity", action="store_true", help="keep handle and balance")
    ap.add_argument("--seconds", type=float, default=0, help="stop after this long")
    ap.add_argument("--game", help="the game's channel folder, such as X:/StarCitizen/LIVE")
    args = ap.parse_args()
    out = Path(
        args.out or ROOT / "recordings" / f"{datetime.now():%Y-%m-%d_%H%M%S}{capture.SUFFIX}"
    )
    channels = game_channels(args.game)
    rec = capture.Recorder(out, keep_identity=args.keep_identity)
    link = client.Link(lambda: channels, on_frame=rec.add)
    print(f"Recording to {out}. Ctrl+C to stop.")
    link.start()
    started = time.monotonic()
    shown = None
    try:
        while not args.seconds or time.monotonic() - started < args.seconds:
            if link.status != shown:
                shown = link.status
                print(" ", client.status_text(shown, link.channel_name))
            time.sleep(0.25)
    except KeyboardInterrupt:
        pass
    finally:
        link.stop()
        rec.close()
    print(f"Saved {rec.frames} frames.")


if __name__ == "__main__":
    main()
