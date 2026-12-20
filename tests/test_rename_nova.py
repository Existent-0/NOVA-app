"""0.16.1 gives NOVA's last old-name pieces the new name: folders, the program, layouts."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from dudecmd.binds.before import BEFORE_NAME, OLD_BEFORE_NAME, rename_old_before
from dudecmd.store import files
from dudecmd.update import bridge, swap


def test_the_old_folders_move_to_nova_once(tmp_path):
    roaming, local = tmp_path / "Roaming", tmp_path / "Local"
    (roaming / "VoidCommand").mkdir(parents=True)
    theme = roaming / "VoidCommand" / "themes" / "mine"
    (roaming / "VoidCommand" / "config.json").write_text(
        json.dumps({"ui": {"theme_dir": str(theme)}})
    )
    (local / "VoidCommand" / "updates").mkdir(parents=True)
    moved = files.migrate_app_dirs([roaming, local])
    assert moved == [str(roaming / "NOVA"), str(local / "NOVA")]
    assert not (roaming / "VoidCommand").exists() and (local / "NOVA" / "updates").is_dir()
    cfg = json.loads((roaming / "NOVA" / "config.json").read_text())
    assert cfg["ui"]["theme_dir"] == str(roaming / "NOVA" / "themes" / "mine")
    assert files.migrate_app_dirs([roaming, local]) == []  # once


def test_a_folder_that_cant_move_yet_stays_in_use(tmp_path):
    (tmp_path / "VoidCommand").mkdir()
    assert files.app_dir(tmp_path) == tmp_path / "VoidCommand"
    (tmp_path / "VoidCommand" / "config.json").write_text("{}")
    (tmp_path / "NOVA" / "cache").mkdir(parents=True)  # made first by something else
    assert files.app_dir(tmp_path) == tmp_path / "VoidCommand"  # the settings are still there


def test_the_move_merges_into_a_nova_folder_made_first(tmp_path):
    old, new = tmp_path / "VoidCommand", tmp_path / "NOVA"
    (old / "notes").mkdir(parents=True)
    (old / "config.json").write_text('{"mine": true}')
    (old / "notes" / "a.md").write_text("route")
    (new / "cache").mkdir(parents=True)
    (new / "cache" / "x").write_text("new")
    assert files.migrate_app_dirs([tmp_path]) == [str(new)]
    assert not old.exists()
    assert json.loads((new / "config.json").read_text()) == {"mine": True}
    assert (new / "notes" / "a.md").read_text() == "route" and (new / "cache" / "x").exists()
    assert files.app_dir(tmp_path) == new


def test_the_before_layout_takes_the_new_name(tmp_path):
    old = tmp_path / f"layout_{OLD_BEFORE_NAME}_exported.xml"
    old.write_text(
        f'<ActionMaps profileName="{OLD_BEFORE_NAME}"><x label="{OLD_BEFORE_NAME}"/></ActionMaps>'
    )
    config = {"binds": {"before_layout": {"LIVE": str(old)}}}
    assert rename_old_before(config) == [f"layout_{BEFORE_NAME}_exported.xml"]
    new = Path(config["binds"]["before_layout"]["LIVE"])
    assert not old.exists() and OLD_BEFORE_NAME not in new.read_text()
    assert rename_old_before(config) == []


def test_after_an_update_from_0_16_0_the_old_name_still_starts_nova(tmp_path, monkeypatch):
    """0.16.0's updater restarts VoidCommand.exe: the bridge by that name starts NOVA.exe."""
    started = []
    monkeypatch.setattr(swap.subprocess, "Popen", lambda cmd, **kw: started.append(cmd))
    monkeypatch.setattr(bridge.subprocess, "Popen", lambda cmd, **kw: started.append(cmd))
    (tmp_path / "VoidCommand.exe").write_text("bridge")
    (tmp_path / "NOVA.exe").write_text("app")
    swap.restart({"install_dir": str(tmp_path), "exe": "VoidCommand.exe"}, "--updated")
    assert started[-1] == [str(tmp_path / "VoidCommand.exe"), "--updated"]
    monkeypatch.setattr(bridge.sys, "executable", str(tmp_path / "VoidCommand.exe"))
    monkeypatch.setattr(bridge.sys, "frozen", True, raising=False)
    monkeypatch.setattr(bridge.sys, "argv", ["VoidCommand.exe", "--updated"])
    assert bridge.main() == 0
    assert started[-1] == [str(tmp_path / "NOVA.exe"), "--updated"]


def test_a_rollback_to_0_16_0_restarts_the_old_program(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(swap.subprocess, "Popen", lambda cmd, **kw: started.append(cmd))
    (tmp_path / "VoidCommand.exe").write_text("0.16.0")
    swap.restart({"install_dir": str(tmp_path), "exe": "NOVA.exe"})
    assert started == [[str(tmp_path / "VoidCommand.exe")]]


def test_a_rollback_to_0_16_0_gives_its_settings_folder_back(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    (tmp_path / "NOVA").mkdir()
    swap._settings_back_to_old_name()
    assert (tmp_path / "VoidCommand").is_dir() and not (tmp_path / "NOVA").exists()


def test_settings_and_command_sets_are_backed_up_before_they_move(tmp_path, monkeypatch):
    import zipfile

    docs, appdata = tmp_path / "Documents", tmp_path / "Roaming"
    (appdata / "VoidCommand" / "notes").mkdir(parents=True)
    (appdata / "VoidCommand" / "config.json").write_text("{}")
    (appdata / "VoidCommand" / "notes" / "a.md").write_text("route")
    (appdata / "VoidCommand" / "cache").mkdir()
    (appdata / "VoidCommand" / "cache" / "global.ini").write_text("big")
    (docs / "Void Command").mkdir(parents=True)
    (docs / "Void Command" / "My Commands.json").write_text('{"commands": []}')
    monkeypatch.setattr(files, "documents_dir", lambda: docs)
    monkeypatch.delenv("DUDECMD_HOME", raising=False)
    tmp = files.backup_before_move(docs, appdata)
    files.migrate_app_dirs([appdata])
    files.migrate_docs_to_nova(docs, appdata / "NOVA" / "config.json")
    placed = files.place_backup(tmp)
    assert placed == docs / "NOVA" / "Backups" / files.BACKUP_NAME
    names = set(zipfile.ZipFile(placed).namelist())
    assert {"Settings/config.json", "Settings/notes/a.md", "Command sets/My Commands.json"} <= names
    assert not any(n.startswith("Settings/cache") for n in names)
    assert files.backup_before_move(docs, appdata) is None  # once
