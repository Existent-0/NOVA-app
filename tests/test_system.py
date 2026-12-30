"""Keeps Windows and Linux in step: system-specific code stays in dudecmd/system/, and
both sides of it offer the same things. If one of these fails after a change, move the
system-specific part into dudecmd/system/windows.py and linux.py (see its __init__)."""

from __future__ import annotations

import ast
import os
import re
import sys
from pathlib import Path

import pytest

from dudecmd import system

ROOT = Path(__file__).resolve().parents[1] / "dudecmd"
SYSTEM = ROOT / "system"
# The updater is a separate Windows-only program (NOVAUpdater.exe).
ALLOWED = {ROOT / "update" / "swap.py", ROOT / "update" / "bridge.py"}
FORBIDDEN = re.compile(r"sys\.platform|os\.name\b|\bwinreg\b|windll|WinDLL|\bwintypes\b|\bfcntl\b")


def test_system_specific_code_stays_in_the_system_package():
    offenders = []
    for path in sorted(ROOT.rglob("*.py")):
        if SYSTEM in path.parents or path in ALLOWED:
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if FORBIDDEN.search(line.split("#", 1)[0]):
                offenders.append(f"{path.relative_to(ROOT.parent)}:{n}: {line.strip()}")
    assert not offenders, "Use dudecmd.system instead:\n" + "\n".join(offenders)


def _top_level_names(path: Path) -> set[str]:
    names = set()
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.FunctionDef | ast.ClassDef):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names |= {t.id for t in node.targets if isinstance(t, ast.Name)}
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


def test_windows_and_linux_offer_the_same_things():
    used = set(re.findall(r"_impl\.(\w+)", (SYSTEM / "__init__.py").read_text(encoding="utf-8")))
    assert used, "dudecmd/system/__init__.py should forward to _impl"
    for side in ("windows", "linux"):
        missing = used - _top_level_names(SYSTEM / f"{side}.py")
        assert not missing, f"dudecmd/system/{side}.py is missing: {sorted(missing)}"


def test_the_layer_loads_and_answers():
    from dudecmd import system

    assert system.NAME in ("Windows", "Linux")
    assert system.physical_cores() >= 1
    assert 1 <= system.recognition_threads() <= 4
    assert system.config_root().is_absolute()
    assert isinstance(system.game_folder_candidates(), list)
    assert system.game_focused() in (True, False, None)


@pytest.mark.skipif(not system.IS_WINDOWS, reason="Windows shortcuts")
def test_an_update_in_place_renames_void_commands_shortcuts(tmp_path):
    from dudecmd.system import windows

    programs, desktop = tmp_path / "Programs", tmp_path / "Desktop"
    (programs / "Void Command").mkdir(parents=True)
    (programs / "Void Command" / "Void Command.lnk").write_text("start menu")
    desktop.mkdir()
    (desktop / "Void Command.lnk").write_text("desktop")
    moved = windows.show_new_name("0.16.0", programs, desktop, uninstall_key=None)
    assert moved == ["NOVA.lnk", "NOVA.lnk"]
    assert (programs / "NOVA" / "NOVA.lnk").read_text() == "start menu"
    assert not (programs / "Void Command").exists()  # the empty old folder goes
    assert (desktop / "NOVA.lnk").read_text() == "desktop"
    assert not (desktop / "Void Command.lnk").exists()
    # Every start after that: nothing left to do.
    assert windows.show_new_name("0.16.0", programs, desktop, uninstall_key=None) == []
    # A fresh install already made NOVA's: the old one just goes.
    (desktop / "Void Command.lnk").write_text("old")
    assert windows.show_new_name("0.16.0", programs, desktop, uninstall_key=None) == ["NOVA.lnk"]
    assert (desktop / "NOVA.lnk").read_text() == "desktop"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_the_repeating_process_check_is_right_without_reading_the_whole_list(monkeypatch):
    from dudecmd.system import windows_input as ws

    running = {4: "System", 10: "explorer.exe"}
    full, clock = [], {"now": 100.0}
    openable = {10, 20}

    def whole():
        full.append(1)
        return list(running.items())

    monkeypatch.setattr(ws, "process_ids", lambda: list(running))
    monkeypatch.setattr(ws, "_processes", whole)
    monkeypatch.setattr(
        ws, "process_image", lambda i: "C:\\x\\" + running[i] if i in openable else None
    )
    monkeypatch.setattr(ws.time, "monotonic", lambda: clock["now"])
    w = ws.ProcessWatch()
    assert set(w.names()) == {"System", "explorer.exe"} and len(full) == 1
    running[20] = "StarCitizen.exe"
    assert "StarCitizen.exe" in w.names() and len(full) == 1  # only the new one looked up
    del running[20]
    assert "StarCitizen.exe" not in w.names() and len(full) == 1
    running[30] = "opentrack.exe"  # one NOVA can't open: the whole list names it
    assert "opentrack.exe" in w.names() and len(full) == 2
    w.names()
    assert len(full) == 2
    running[10] = "StarCitizen.exe"  # an ID used again
    clock["now"] += w.FRESH_S
    assert "StarCitizen.exe" in w.names() and len(full) == 3


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_the_repeating_process_check_finds_this_very_process():
    from dudecmd.system import windows_input as ws

    me = Path(ws.process_image(os.getpid())).name
    w = ws.ProcessWatch()
    assert me in w.names() and me in w.names() and me in ws.process_names()
