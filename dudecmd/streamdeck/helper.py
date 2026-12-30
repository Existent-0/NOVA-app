"""The Macro Pad helper: NOVA without its window, so Stream Deck and Stream Dock
buttons work while the app is closed.

    NOVA.exe --macro-pad

The plug-in starts it when it can't reach NOVA. It reads the same settings,
command set and game keybinds as the app, presses keys the same way, and draws the same
key pictures, but has no window, tray icon, microphone or overlays. It stops by itself:

- when NOVA opens (the app asks it to, see stop_running, and it also checks),
- when no button has asked for anything for IDLE_S (Stream Deck or Stream Dock closed),
- straight away if Macro Pad buttons are turned off in Settings.

The app writes how to start it to LAUNCH_FILE, next to the link file, while Macro Pad
buttons are on (write_launcher), and removes it when they're turned off or an update is
about to replace the program.
"""

from __future__ import annotations

import http.client
import json
import logging
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from dudecmd import system
from dudecmd.streamdeck import link as _link

log = logging.getLogger(__name__)

FLAG = "--macro-pad"
LAUNCH_FILE = "streamdeck-helper.json"
NAME = r"Local\NOVAMacroPad" if system.IS_WINDOWS else "nova-macro-pad"
IDLE_S = 120  # no button has asked for anything this long: Stream Deck is closed
CHECK_MS = 1000


def launch_path() -> Path:
    return _link.link_path().with_name(LAUNCH_FILE)


def command() -> tuple[list[str], str]:
    """How to start the helper, and the folder to start it in."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable)
        return [str(exe), FLAG], str(exe.parent)
    python = Path(sys.executable)
    quiet = python.with_name("pythonw.exe")  # no console window
    if quiet.exists():
        python = quiet
    root = Path(__file__).resolve().parents[2]
    return [str(python), "-m", "dudecmd.app", FLAG], str(root)


def write_launcher(path: Path | None = None) -> None:
    """Tell the plug-in how to start the helper (Macro Pad buttons are on)."""
    path = path or launch_path()
    cmd, cwd = command()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"command": cmd, "cwd": cwd}, indent=1), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        log.warning("Macro Pad: couldn't write %s: %s", path, exc)


def remove_launcher(path: Path | None = None) -> None:
    """The plug-in can't start the helper any more (turned off, or an update is on its
    way and needs the program files free)."""
    try:
        (path or launch_path()).unlink(missing_ok=True)
    except OSError as exc:
        log.warning("Macro Pad: couldn't remove the helper's launch file: %s", exc)


def stop_running(timeout_s: float = 4.0, path: Path | None = None) -> bool:
    """NOVA is opening: ask a running helper to stop, and wait until it has (it
    removes its link file as it goes). True if one was running."""
    path = path or _link.link_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict) or not data.get("helper"):
        return False
    token, port = data.get("token"), data.get("port")
    req = urllib.request.Request(  # noqa: S310 - our own link on 127.0.0.1
        f"http://127.0.0.1:{int(port)}/v1/quit",
        data=b"{}",
        method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        urllib.request.urlopen(req, timeout=2).read()  # noqa: S310
    except (OSError, http.client.HTTPException) as exc:
        # Nothing there, or something else on its port: it's gone and left the file behind.
        # Anything else means it got the request and closed before its answer reached us,
        # so it's still finishing and gets the full time.
        gone = isinstance(exc, urllib.error.HTTPError) or isinstance(
            getattr(exc, "reason", exc), ConnectionRefusedError
        )
        if gone:
            timeout_s = min(timeout_s, 1.5)
        end = time.monotonic() + timeout_s
        while time.monotonic() < end:
            try:
                if json.loads(path.read_text(encoding="utf-8")).get("token") != token:
                    return True
            except (OSError, ValueError):
                return True
            time.sleep(0.1)
        return False
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        try:
            if json.loads(path.read_text(encoding="utf-8")).get("token") != token:
                return True
        except (OSError, ValueError):
            return True
        time.sleep(0.1)
    log.warning("Macro Pad: the helper didn't stop in time")
    return True


def should_stop(link, idle_s: float = IDLE_S) -> str:
    """Why the helper should stop now, or ""."""
    if link.quit.is_set():
        return "NOVA is opening"
    if system.instance_running():
        return "NOVA is open"
    if time.monotonic() - link.last_seen > idle_s:
        return "no button has asked for anything lately"
    return ""


def run(app) -> int:
    """The helper's main loop, in a QApplication that never shows a window."""
    from PySide6.QtCore import QTimer

    from dudecmd.store.config import load_config

    if system.instance_running():
        return 0  # NOVA is open: it serves the buttons itself
    if not system.single_instance(NAME):
        return 0  # another helper is already running
    config = load_config()
    if not config.get("streamdeck", {}).get("enabled"):
        return 0
    _log_to_file()
    from dudecmd.service import VoiceService

    system.lower_process_priority()
    service = VoiceService(config)
    if config.get("active_channel"):
        try:
            service.import_index()
        except Exception:
            log.exception("Macro Pad: couldn't read the keybinds")
    service.start(listen=False, helper=True)
    link = service.streamdeck
    if link is None:
        service.shutdown()
        return 1
    link.seen()  # give the plug-in time to ask
    log.info("Macro Pad helper started (NOVA is closed)")

    def check() -> None:
        why = should_stop(link)
        if why:
            log.info("Macro Pad helper stopping: %s", why)
            app.quit()

    timer = QTimer()
    timer.timeout.connect(check)
    timer.start(CHECK_MS)
    code = app.exec()
    timer.stop()
    service.shutdown()
    return code


def _log_to_file() -> None:
    from logging.handlers import RotatingFileHandler

    from dudecmd.store.files import data_root

    folder = data_root() / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        folder / "macro-pad.log", maxBytes=500_000, backupCount=2, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
