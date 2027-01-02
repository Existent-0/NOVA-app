"""Entry point: theme, single instance, splash while loading, then the main window.

Options: --minimized (start in the tray), --wizard (run first-time setup again),
--smoke-test (open an empty window and quit), --self-test <file> (load the speech model,
transcribe the bundled sample, load the voice packs and theme, write the result to
<file> and exit 0 or 1). Both are used by the release build.
"""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

from dudecmd import __version__


def setup_logging() -> None:
    from dudecmd.store.files import data_root

    folder = data_root() / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        folder / "app.log", maxBytes=1_000_000, backupCount=5, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    _record_crashes(folder)


_crash_file = None  # kept open: faulthandler writes to it when the process dies


def _record_crashes(folder) -> None:
    """A crash inside Qt or another library ends the process without a Python error, so
    app.log says nothing. faulthandler writes every thread's Python stack to crash.log
    when that happens, which says where it was."""
    import faulthandler
    import time

    global _crash_file
    try:
        path = folder / "crash.log"
        if path.exists() and path.stat().st_size > 1_000_000:
            path.unlink()
        _crash_file = open(path, "a", encoding="utf-8")  # noqa: SIM115 - open for life
        _crash_file.write(f"\n--- NOVA {__version__} started {time.ctime()}\n")
        _crash_file.flush()
        faulthandler.enable(_crash_file, all_threads=True)
    except OSError:
        pass


def self_test(out: str | None) -> int:
    """Check the parts a broken build would lose: the speech model and its libraries
    (CTranslate2, onnxruntime for the voice detector), the OCR models, voice packs and
    the theme."""
    lines, ok = [], True
    try:
        import time

        from dudecmd.feedback.packs import discover_packs
        from dudecmd.speech.benchmark import load_wav, sample_path
        from dudecmd.speech.engine import SpeechEngine, available_tiers
        from dudecmd.ui.theme import load_theme

        lines.append(f"version {__version__}; tiers {available_tiers()}")
        t0 = time.perf_counter()
        engine = SpeechEngine("standard")
        lines.append(f"model loaded in {time.perf_counter() - t0:.1f} s on {engine.device}")
        text = engine.transcribe(load_wav(sample_path())).text
        lines.append(f"heard: {text!r}")
        ok &= bool(text.strip())
        from dudecmd.feedback.custom import decode  # Custom Voices' decoder (miniaudio)

        lines.append(f"custom voice decode: {decode(sample_path()).shape}")
        import numpy as np

        from dudecmd.ocr.engine import Ocr, installed

        ok &= installed()
        ocr = Ocr()
        page = np.full((64, 256, 3), 255, np.uint8)
        lines.append(f"ocr: found {len(ocr.find(page))}, read {ocr.read_line(page).text!r}")
        found = discover_packs()
        packs = [p.name for p in found]
        lines.append(f"voice packs: {packs}")
        ok &= len(packs) >= 3
        from dudecmd.feedback.packs import read_clip

        oggs = [f for p in found for f in p.clips.get("confirmed", []) if f.suffix == ".ogg"]
        if oggs:  # the bundled voices are Ogg Vorbis
            clip = read_clip(oggs[0])
            lines.append(f"ogg voice decode: {clip.samples.shape} at {clip.rate} Hz")
            ok &= clip.samples.size > 0
        theme = load_theme("nova")
        ok &= bool(theme.stylesheet())
        fonts = theme.register_fonts()
        lines.append(f"fonts: {fonts}")
        ok &= len(fonts) >= 2
        lines.append(f"theme: {theme.name}")
        import importlib.util

        if importlib.util.find_spec("mediapipe") is None:
            lines.append("head tracking: the camera library isn't in this build")
        else:
            from dudecmd.headtrack.worker import check

            works, said = check()
            lines.append(f"head tracking: {said}")
            ok &= works
    except Exception as exc:  # report anything, never crash silently
        import traceback

        ok = False
        lines.append(traceback.format_exc())
        lines.append(f"FAILED: {exc!r}")
    lines.append("OK" if ok else "FAILED")
    if out:
        from pathlib import Path

        Path(out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0 if ok else 1


def update_failed(window) -> None:
    """The update was undone: say so, and offer the installer, which works either way."""
    import webbrowser

    from PySide6.QtWidgets import QMessageBox

    from dudecmd.update import REPO

    box = QMessageBox(
        QMessageBox.Icon.Warning,
        "NOVA",
        "The update couldn't be installed, so the previous version was kept.\n\n"
        "Restart your PC and try again, or get the installer and run it. It keeps your "
        "settings and command sets.\n\n"
        "Details are in the updater log in %LOCALAPPDATA%\\NOVA\\updates.",
        QMessageBox.StandardButton.Close,
        window,
    )
    get = box.addButton("Get the Installer", QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(get)
    box.exec()
    if box.clickedButton() is get:
        webbrowser.open(f"https://github.com/{REPO}/releases/latest")


def start_updates(window, config) -> None:
    """After an update: say how it went and tidy up. Then the background check, which
    only runs in the installed app, after the window is up, and only if it's turned on."""
    from dudecmd.update import client

    if "--updated" in sys.argv:
        window._message(f"Updated to {__version__}.")
    elif "--update-failed" in sys.argv:
        update_failed(window)
    if client.install_root() is None:
        return
    try:
        client.cleanup()
    except OSError:
        pass
    if config.get("updates", {}).get("check_on_start", True):
        window.update_banner.start_checking()


def main() -> int:
    from dudecmd import system

    system.prepare_process()  # before Qt and the audio library load
    try:  # Settings › Accessibility › Interface scale: Qt reads it before the app starts
        from dudecmd.store.config import load_config as _early_config
        from dudecmd.ui.access import apply_scale_env

        apply_scale_env(_early_config())
    except Exception:
        pass
    app = QApplication(sys.argv)
    app.setApplicationName("NOVA")
    app.setApplicationVersion(__version__)
    app.setQuitOnLastWindowClosed(False)
    from dudecmd.ui.icon import app_icon

    app.setWindowIcon(app_icon())
    from dudecmd import system

    system.app_identity(app)

    from dudecmd.ui.theme import load_theme
    from dudecmd.ui.widgets.common import install_scroll_containment, set_palette

    install_scroll_containment(app)

    from dudecmd.streamdeck import helper

    if helper.FLAG in sys.argv:  # the Macro Pad helper: no window, see helper.py
        return helper.run(app)

    if "--self-test" in sys.argv:
        i = sys.argv.index("--self-test")
        return self_test(sys.argv[i + 1] if len(sys.argv) > i + 1 else None)

    if "--smoke-test" in sys.argv:
        from dudecmd.ui.main_window import MainWindow

        window = MainWindow()
        window.show()
        QTimer.singleShot(500, app.quit)
        return app.exec()

    from dudecmd.store.config import load_config
    from dudecmd.store.files import (
        backup_before_move,
        migrate_app_dirs,
        migrate_docs_to_nova,
        migrate_old_name,
        place_backup,
    )
    from dudecmd.system import single_instance

    try:
        renamed = migrate_old_name()  # Dude Command -> NOVA, once
    except OSError:
        renamed = []
    try:  # a copy of everything as it was, before anything below moves it
        backup = backup_before_move()
    except Exception:
        backup = None
    try:
        moved_dirs = migrate_app_dirs()  # %APPDATA%\VoidCommand -> %APPDATA%\NOVA, once
    except OSError:
        moved_dirs = []
    try:
        moved_docs = migrate_docs_to_nova()  # Documents\Void Command -> Documents\NOVA, once
    except OSError:
        moved_docs = ""
    try:
        backup = place_backup(backup)
    except OSError:
        pass
    config = load_config()
    theme = load_theme(config["ui"].get("theme", "nova"))
    theme.register_fonts()
    set_palette(theme.palette)
    from dudecmd.ui.access import apply_appearance

    apply_appearance(app, theme, config)
    if not single_instance():
        QMessageBox.information(
            None,
            "NOVA",
            "NOVA is already running. Look for its icon in the taskbar tray.",
        )
        return 0
    setup_logging()
    if getattr(sys, "frozen", False):  # the installed app only, never a run from source
        try:
            moved = system.show_new_name(__version__)
            if moved:
                logging.getLogger(__name__).info("Renamed to NOVA: %s", ", ".join(moved))
        except Exception:
            logging.getLogger(__name__).exception("Couldn't rename the old shortcuts")
    try:  # the Macro Pad helper served the buttons while we were closed: we take over
        if helper.stop_running():
            logging.getLogger(__name__).info("Stopped the Macro Pad helper")
    except Exception:
        logging.getLogger(__name__).exception("Couldn't stop the Macro Pad helper")
    from dudecmd.store.commands import migrate_user_files
    from dudecmd.store.config import save_config

    if renamed:
        logging.getLogger(__name__).info("Copied data from the old name to %s", renamed)
    if backup:
        logging.getLogger(__name__).info("Backed up settings and command sets to %s", backup)
    if moved_dirs:
        logging.getLogger(__name__).info("Moved NOVA's folders to %s", moved_dirs)
    try:
        from dudecmd.binds.before import rename_old_before

        if renamed_layouts := rename_old_before(config):
            save_config(config)
            logging.getLogger(__name__).info("Renamed layouts: %s", renamed_layouts)
    except Exception:
        logging.getLogger(__name__).exception("Couldn't rename the Before layouts")
    if moved_docs:
        logging.getLogger(__name__).info("Moved command sets to %s", moved_docs)
    before = config.get("command_set")
    try:
        copied = migrate_user_files(config)
        if copied:
            logging.getLogger(__name__).info("Copied command sets to Documents: %s", copied)
        if config.get("command_set") != before:
            save_config(config)
    except OSError:
        logging.getLogger(__name__).exception("Couldn't copy command sets to Documents")

    from dudecmd.service import VoiceService
    from dudecmd.system import lower_process_priority
    from dudecmd.ui.bridge import Bridge
    from dudecmd.ui.main_window import MainWindow
    from dudecmd.ui.widgets.common import run_in_thread

    lower_process_priority()
    service = VoiceService(config)
    bridge = Bridge(service)
    from dudecmd.ui.access import reduce_motion
    from dudecmd.ui.splash import Splash

    splash = Splash(theme, __version__, steps=3, still=reduce_motion(config))
    splash.start()

    def say(text: str) -> None:
        splash.advance(text)

    say("Reading your keybinds…")
    app.processEvents()
    state = {}

    def load():
        errors = []
        if config.get("active_channel"):
            try:
                service.import_index()
            except Exception as exc:
                errors.append(f"binds: {exc}")
        bridge.later(lambda: say("Loading the speech model…"))
        service.load_engine()
        return errors

    def loaded(errors, err):
        if err is not None:
            splash.close()
            QMessageBox.critical(None, "NOVA", f"Couldn't load the speech model:\n{err}")
            app.quit()
            return
        service.start()
        # Build the window now but fill its long lists only once the splash has faded,
        # so the splash animation isn't held up.
        window = MainWindow(service, bridge, theme, lazy=True)
        state["window"] = window
        fade = splash.finish(window)
        first_run = not config.get("active_channel") or not config["push_to_talk"]["triggers"]

        def reveal() -> None:
            if "--minimized" not in sys.argv or first_run:
                window.show()
            elif not QSystemTrayIcon.isSystemTrayAvailable():  # nowhere to hide: minimize
                window.showMinimized()
            QTimer.singleShot(0, after_show)

        def after_show() -> None:
            window.populate()
            if first_run or "--wizard" in sys.argv:
                from dudecmd.ui.wizard import SetupWizard

                wiz = SetupWizard(service, theme, window)
                wiz.exec()
                window.commands_tab.reload()
                window.test_tab.refresh_hint()
            if window.isVisible() and not service.config["ui"].get("toured"):
                window.tour()  # once, the first time the window opens
            from dudecmd.ui import whats_new

            whats_new.check(window, service.config, first_run=first_run)
            start_updates(window, config)

        fade.finished.connect(reveal)

    run_in_thread(load, loaded)
    code = app.exec()
    if app.property("restart"):
        restart_self()
    return code


def restart_self() -> None:
    """Start a fresh copy (Settings › Accessibility › Restart Now)."""
    import subprocess

    from dudecmd.system import release_single_instance
    from dudecmd.ui.access import restart_env

    release_single_instance()
    if getattr(sys, "frozen", False):
        args = [sys.executable, *sys.argv[1:]]
    else:
        args = [sys.executable, "-m", "dudecmd.app", *sys.argv[1:]]
    args = [a for a in args if a != "--minimized"]
    try:
        subprocess.Popen(args, close_fds=True, env=restart_env())
    except OSError:
        logging.getLogger(__name__).exception("Couldn't restart")


if __name__ == "__main__":
    # Head tracking runs in a process of its own. In the built app that process starts
    # from this same program, and this line is what sends it to its own work instead.
    import multiprocessing

    multiprocessing.freeze_support()
    sys.exit(main())
