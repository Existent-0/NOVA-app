"""Input check: inject real input into a test window and verify what arrives.

Run:  python tools/input_test_window.py            (click "Run check")
      python tools/input_test_window.py --auto     (runs at once, exits with 0/1)

Input is only sent while this window is focused (and, for mouse cases, while the cursor
is over it), so nothing reaches another program. A low-level hook records every event
tagged as ours, and each case is compared with its plan: exact key-down/key-up sequence
(scan code + extended flag, mouse button, wheel direction) and the timing between events.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import sys
import threading
import time
import xml.etree.ElementTree as ET
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dudecmd.importer.model import Bind  # noqa: E402
from dudecmd.importer.profile import parse_profile  # noqa: E402
from dudecmd.input.activation import DOWN, UP, WAIT, WHEEL, Plan, build_plan  # noqa: E402
from dudecmd.input.display_names import step_label  # noqa: E402
from dudecmd.input.keymap import KIND_KEY, KIND_MOUSE_BUTTON  # noqa: E402
from dudecmd.input.player import play  # noqa: E402
from dudecmd.system.windows_hooks import HookEvent, LowLevelHooks  # noqa: E402
from dudecmd.system.windows_input import (  # noqa: E402
    HighResolutionTimer,
    WindowsSender,
    foreground_window,
    window_focus_guard,
)

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.WindowFromPoint.argtypes = (wintypes.POINT,)
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
user32.GetAncestor.restype = wintypes.HWND
GA_ROOT = 2

TIMING_TOLERANCE_MS = 10


def load_modes():
    """Prefer the real game's activation-mode table from the import cache."""
    candidates = [ROOT / "out" / "cache" / "LIVE" / "defaultProfile.xml"]
    if os.environ.get("APPDATA"):
        candidates += sorted(
            (Path(os.environ["APPDATA"]) / "NOVA" / "cache").glob("*/defaultProfile.xml")
        )
    for p in candidates:
        if p.is_file():
            return parse_profile(ET.parse(p).getroot()).activation_modes, str(p)
    sample = ROOT / "tests" / "samples" / "defaultProfile.xml"
    return parse_profile(ET.parse(sample).getroot()).activation_modes, str(sample)


def kb(text: str, mode: str) -> Bind:
    *mods, key = text.split("+")
    return Bind("keyboard", 1, key, mods, activation_mode=mode)


CASES = [
    ("tap", kb("n", "tap")),
    ("press + two modifiers", kb("lalt+lshift+q", "press")),
    ("extended modifier + numpad", kb("rctrl+np_add", "press")),
    ("extended keys", kb("up", "press")),
    ("numpad enter / divide", kb("np_enter", "press")),
    ("numpad divide", kb("np_divide", "press")),
    ("double tap", kb("q", "double_tap")),
    ("hold (delayed_press)", kb("h", "delayed_press")),
    ("long hold (delayed_press_long)", kb("backspace", "delayed_press_long")),
    ("continuous hold (hold)", kb("w", "hold")),
    ("mouse middle button", Bind("mouse", 1, "mouse3", [], "press")),
    ("mouse button 4 + modifier", Bind("mouse", 1, "mouse4", ["lctrl"], "press")),
    ("mouse wheel up", Bind("mouse", 1, "mwheel_up", [], "press")),
]


def expected_events(plan: Plan) -> list[tuple[tuple, int]]:
    """(signature, planned ms offset from the first event) for each input event."""
    out = []
    t = 0
    for s in plan.steps:
        if s.op == WAIT:
            t += s.ms
            continue
        k = s.key
        if s.op == WHEEL:
            sig = ("wheel", k.wheel, True)
        elif k.kind == KIND_KEY:
            sig = ("key", k.scan, k.extended, s.op == DOWN)
        elif k.kind == KIND_MOUSE_BUTTON:
            sig = ("mouse", k.button, s.op == DOWN)
        else:
            continue
        assert s.op in (DOWN, UP, WHEEL)
        out.append((sig, t))
    return out


def signature(e: HookEvent) -> tuple:
    if e.kind == "key":
        return ("key", e.scan, e.extended, e.down)
    if e.kind == "mouse":
        return ("mouse", e.button, e.down)
    return ("wheel", e.wheel, True)


class Bridge(QObject):
    line = Signal(str)
    finished = Signal(bool)


class TestWindow(QMainWindow):
    def __init__(self, auto: bool) -> None:
        super().__init__()
        self.setWindowTitle("NOVA — input test")
        self.resize(900, 650)
        self.auto = auto
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setFont(QFont("Consolas", 10))
        self.log.setFocusPolicy(Qt.NoFocus)
        self.button = QPushButton("Run check")
        self.button.clicked.connect(self.start)
        box = QVBoxLayout()
        box.addWidget(self.button)
        box.addWidget(self.log)
        w = QWidget()
        w.setLayout(box)
        self.setCentralWidget(w)
        self.bridge = Bridge()
        self.bridge.line.connect(self._append)
        self.bridge.finished.connect(self._done)
        self.events: list[HookEvent] = []
        self.lock = threading.Lock()
        self.hooks = LowLevelHooks(self._on_event)
        self.hooks.start()
        self.report: list[str] = []
        self.passed = False

    # Keep keys from doing anything in the window while we test.
    def keyPressEvent(self, e):
        e.accept()

    def keyReleaseEvent(self, e):
        e.accept()

    def _on_event(self, e: HookEvent) -> None:
        if e.ours:
            with self.lock:
                self.events.append(e)

    def _append(self, text: str) -> None:
        self.log.appendPlainText(text)

    def say(self, text: str) -> None:
        self.report.append(text)
        self.bridge.line.emit(text)

    def start(self) -> None:
        self.button.setEnabled(False)
        self.hwnd = int(self.winId())
        threading.Thread(target=self.run_cases, daemon=True).start()

    def _wait_focus(self) -> bool:
        user32.SetForegroundWindow(self.hwnd)
        deadline = time.time() + 20
        warned = False
        while time.time() < deadline:
            if foreground_window() == self.hwnd:
                return True
            if not warned:
                self.say("Click this window to give it focus…")
                warned = True
            time.sleep(0.1)
        return False

    def _cursor_over_window(self) -> bool:
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        h = user32.WindowFromPoint(pt)
        return bool(h) and user32.GetAncestor(h, GA_ROOT) == self.hwnd

    def _put_cursor_in_window(self) -> None:
        r = wintypes.RECT()
        user32.GetWindowRect(self.hwnd, ctypes.byref(r))
        user32.SetCursorPos((r.left + r.right) // 2, (r.top + r.bottom) // 2)

    def run_cases(self) -> None:
        modes, source = load_modes()
        self.say(f"Activation modes from: {source}")
        if not self._wait_focus():
            self.say("FAIL: the test window never got focus; nothing was sent.")
            self.bridge.finished.emit(False)
            return
        sender = WindowsSender()
        focus = window_focus_guard(self.hwnd)
        all_ok = True
        with HighResolutionTimer():
            for name, bind in CASES:
                plan = build_plan(bind, modes)
                is_mouse = bind.device == "mouse"
                if is_mouse and not self._cursor_over_window():
                    self._put_cursor_in_window()
                    time.sleep(0.1)

                def guard(is_mouse=is_mouse):
                    reason = focus()
                    if reason is None and is_mouse and not self._cursor_over_window():
                        reason = "Cursor left the test window."
                    return reason

                with self.lock:
                    self.events.clear()
                result = play(plan, sender, guard=guard)
                time.sleep(0.15)
                with self.lock:
                    got = list(self.events)
                ok, lines = self.compare(plan, got)
                if not result.ok:
                    ok = False
                    lines.append(f"    player stopped: {result.reason}")
                all_ok &= ok
                mode = f"{plan.mode} → {plan.family}"
                self.say(f"{'PASS' if ok else 'FAIL'}  {name}  [{mode}]")
                for ln in lines:
                    self.say(ln)
                time.sleep(0.2)
        self.say("")
        self.say("ALL PASSED" if all_ok else "SOME CASES FAILED")
        self.bridge.finished.emit(all_ok)

    def compare(self, plan: Plan, got: list[HookEvent]) -> tuple[bool, list[str]]:
        exp = expected_events(plan)
        lines = []
        ok = True
        t0 = got[0].t if got else 0.0
        worst = 0.0
        for i in range(max(len(exp), len(got))):
            e_sig, e_t = exp[i] if i < len(exp) else (None, None)
            g = got[i] if i < len(got) else None
            g_sig = signature(g) if g else None
            g_t = (g.t - t0) * 1000 if g else None
            match = e_sig == g_sig
            err = abs(g_t - e_t) if (match and g_t is not None) else None
            if err is not None:
                worst = max(worst, err)
            if not match or (err is not None and err > TIMING_TOLERANCE_MS):
                ok = False
            label = step_label(e_sig or g_sig)
            got_t = f"{g_t:7.1f}" if g_t is not None else "      —"
            exp_t = f"{e_t:5d}" if e_t is not None else "    —"
            flag = "" if match else "   <-- expected " + step_label(e_sig)
            lines.append(f"    {got_t} ms (plan {exp_t})  {label}{flag}")
        lines.append(f"    events {len(got)}/{len(exp)}, worst timing error {worst:.1f} ms")
        return ok, lines

    def _done(self, ok: bool) -> None:
        self.passed = ok
        self.button.setEnabled(True)
        out = ROOT / "out" / "input_check.log"
        out.parent.mkdir(exist_ok=True)
        out.write_text("\n".join(self.report) + "\n", encoding="utf-8")
        print("\n".join(self.report))
        if self.auto:
            self.hooks.stop()
            QApplication.instance().exit(0 if ok else 1)

    def closeEvent(self, e):
        self.hooks.stop()
        super().closeEvent(e)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--auto", action="store_true", help="run immediately and exit 0/1")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    app = QApplication(sys.argv)
    win = TestWindow(args.auto)
    win.show()
    win.raise_()
    win.activateWindow()
    if args.auto:
        QTimer.singleShot(800, win.start)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
