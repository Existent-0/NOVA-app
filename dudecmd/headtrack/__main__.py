"""Head tracking from the command line, before it has a page in the app.

    python -m dudecmd.headtrack status
    python -m dudecmd.headtrack install       point the game at NOVA's head tracking file
    python -m dudecmd.headtrack remove        put back what was there before
    python -m dudecmd.headtrack replay TRACE  play recorded head movement into the game
    python -m dudecmd.headtrack fetch         download the two models (20 MB, once)
    python -m dudecmd.headtrack run           track your head with the webcam
    python -m dudecmd.headtrack summary TRACE what a lost face cost in a recording

Install first, then start Star Citizen (it only looks for the file at startup), set
Head Tracking Source to TrackIR in its options and turn FOIP off, sit in a seat and run.

run needs the camera library: pip install -e ".[headtrack]". While it runs, press Enter
to recenter and Ctrl+C to stop. Sit the way you fly and look at the middle of the screen
while it finds center.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from dudecmd import system
from dudecmd.headtrack import install, output, shape, trace


def _status() -> int:
    folder = system.trackir_library_folder()
    print("NOVA's file:", install.dll_folder() / install.DLL_NAME)
    print("  intact:", "yes" if install.dll_ok() else "NO, missing or changed")
    print("The game loads its TrackIR library from:", folder or "(nothing set)")
    print("  that is NOVA's:", "yes" if install.installed() else "no")
    memory = system.head_pose_memory()
    print("Star Citizen is reading it:", "yes" if output.game_reading(memory) else "no")
    return 0


def _install() -> int:
    before = install.install()
    print("Star Citizen will load NOVA's head tracking file the next time it starts.")
    print("Before this it was:", before or "(nothing set)")
    if system.game_running():
        print("Star Citizen is running. Restart it: it only looks at startup.")
    return 0


def _remove() -> int:
    now = install.remove()
    print("Put back. The game now loads its TrackIR library from:", now or "(nothing set)")
    return 0


def _replay(path: Path, loops: int, speed: float) -> int:
    frames = trace.load(path)
    if not frames:
        print("That trace has no rows.")
        return 1
    if not install.installed():
        print("NOVA's file isn't installed, so the game won't see this. Run install first.")
    shaper = shape.Shaper()
    length = frames[-1].t - frames[0].t
    print(f"{len(frames)} pictures, {length:.0f} s. Ctrl+C stops and centers the view.")
    with output.PoseOutput() as out:
        # On Linux a small program inside the game's Wine prefix carries the poses in.
        bridge = system.start_head_pose_bridge(install.game_folder())
        if not system.IS_WINDOWS and bridge is None:
            print("Star Citizen isn't running, so there's nothing to carry the poses to.")
        try:
            for n in range(loops):
                start, said = time.perf_counter(), 0.0
                offset = n * (length + 1.0)  # the shaper's clock never goes backwards
                for f in frames:
                    due = start + (f.t - frames[0].t) / speed
                    wait = due - time.perf_counter()
                    if wait > 0:
                        time.sleep(wait)
                    o = shaper.update(f.rotation(), offset + f.t)
                    out.set(o.yaw, o.pitch, o.roll, shaper.frame_seconds / speed)
                    now = time.perf_counter()
                    if now - said >= 2.0:
                        said = now
                        y, p, r = out.view()
                        reading = "reading" if out.game_reading() else "NOT reading"
                        print(
                            f"{f.t - frames[0].t:6.1f} s  view {y:+6.1f} {p:+6.1f} "
                            f"roll {r:+5.1f}  Star Citizen is {reading}",
                            flush=True,
                        )
        except KeyboardInterrupt:
            print("Stopped.")
    return 0


# A few of Face Mesh's rings, enough to draw a mask in the preview.
_RINGS = (
    [10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377]
    + [152, 148, 176, 149, 150, 136, 172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109, 10],
    [70, 63, 105, 66, 107],
    [336, 296, 334, 293, 300],
    [33, 160, 158, 133, 153, 144, 33],
    [362, 385, 387, 263, 373, 380, 362],
    [168, 6, 197, 195, 5, 4, 1, 19, 94],
    [61, 40, 37, 0, 267, 270, 291, 321, 314, 17, 84, 91, 61],
)


def _preview():
    """Shows the camera picture with the mask, mirrored. Returns the key pressed."""
    import cv2

    def show(frame, face, held: bool) -> str:
        if face is not None and face.points is not None:
            h, w = frame.shape[:2]
            color = (90, 90, 90) if held else (255, 77, 124)
            pts = [(int(p.x * w), int(p.y * h)) for p in face.points]
            for ring in _RINGS:
                for a, b in zip(ring, ring[1:], strict=False):
                    cv2.line(frame, pts[a], pts[b], color, 1, cv2.LINE_AA)
        cv2.imshow("NOVA head tracking (C center, Q quit)", cv2.flip(frame, 1))
        return chr(cv2.waitKey(1) & 0xFF).lower()

    return show


def _line(status: dict) -> str:
    y, p, r = status.get("view", (0.0, 0.0, 0.0))
    reading = "reading" if status.get("game_reading") else "NOT reading"
    return (
        f"{status.get('fps', 0):4.1f} fps {status.get('ms', 0):4.1f} ms  "
        f"light {status.get('light', 0):3.0f}{' boost' if status.get('boost') else '      '}  "
        f"{status['state']:<15} {status.get('source', ''):<4} "
        f"view {y:+6.1f} {p:+6.1f} roll {r:+5.1f}  Star Citizen is {reading}"
    )


def _run(args) -> int:
    import queue
    import threading

    from dudecmd.headtrack import worker

    if not install.installed():
        print("NOVA's file isn't installed, so the game won't see this. Run install first.")
    profile = {"roll": args.roll} if args.roll is not None else {}
    settings = worker.Settings(
        camera=args.camera,
        profile=profile,
        far_turns=not args.no_far_turns,
        boost=args.boost,
        record=str(args.record or ""),
    )
    asked: queue.Queue = queue.Queue()

    def keys():  # Enter recenters
        for _ in sys.stdin:
            asked.put("recenter")

    threading.Thread(target=keys, daemon=True).start()
    last = [0.0]

    def report(status: dict) -> None:
        for said in status.get("said", []):
            print(said, flush=True)
        if status.get("problem"):
            print(status["problem"], flush=True)
        now = time.perf_counter()
        if now - last[0] >= 1.0 and "view" in status:
            last[0] = now
            print(_line(status), flush=True)

    def commands():
        try:
            return asked.get_nowait()
        except queue.Empty:
            return None

    print("Starting camera. This can take half a minute with some webcams.")
    parts = worker.Parts(show=_preview() if args.preview else None)
    try:
        code = worker.run(settings, report, commands, parts, report_every=0.25)
    except KeyboardInterrupt:
        code = 0
        print("Stopped.")
    if args.record and Path(args.record).is_file():
        print("\n".join(trace.summarize(trace.load(args.record)).lines()))
    return code


def _summary(path: Path) -> int:
    print("\n".join(trace.summarize(trace.load(path)).lines()))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m dudecmd.headtrack", description=__doc__)
    sub = ap.add_subparsers(dest="do", required=True)
    sub.add_parser("status")
    sub.add_parser("install")
    sub.add_parser("remove")
    rp = sub.add_parser("replay")
    rp.add_argument("trace", type=Path)
    rp.add_argument("--loops", type=int, default=1)
    rp.add_argument("--speed", type=float, default=1.0)
    sub.add_parser("fetch")
    sm = sub.add_parser("summary")
    sm.add_argument("trace", type=Path)
    rn = sub.add_parser("run")
    rn.add_argument("--camera", type=int, default=0)
    rn.add_argument("--roll", type=float, help="0 keeps the horizon level, 1 is full roll")
    rn.add_argument("--boost", choices=["auto", "on", "off"], default="auto")
    rn.add_argument("--no-far-turns", action="store_true", help="Face Mesh only, to compare")
    rn.add_argument("--record", type=Path, help="write angles to this CSV (no pictures)")
    rn.add_argument("--preview", action="store_true", help="show the camera with the mask")
    args = ap.parse_args(argv)
    try:
        if args.do == "status":
            return _status()
        if args.do == "install":
            return _install()
        if args.do == "remove":
            return _remove()
        if args.do == "fetch":
            from dudecmd.headtrack import models

            models.fetch()
            print("The models are in", models.models_dir())
            return 0
        if args.do == "summary":
            return _summary(args.trace)
        if args.do == "run":
            return _run(args)
        return _replay(args.trace, max(1, args.loops), max(0.1, args.speed))
    except system.SystemProblem as e:
        print(e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
