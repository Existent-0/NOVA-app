"""The Bind Writer (spec 3.2, A1): smallest change, backups, check after writing, queue.

Every test works on a copy in tmp_path. Nothing here touches a real game folder.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from dudecmd.binds import writer
from dudecmd.binds.backups import KEEP, Backups
from dudecmd.binds.combo import Combo
from dudecmd.binds.queue import QUIET_S, PendingQueue, ready_to_apply
from dudecmd.binds.writer import Change, WriteError, apply_text, check, restore, write_changes

FIXTURES = Path(__file__).parent / "samples" / "writer"
BEFORE = (FIXTURES / "before.xml").read_text(encoding="utf-8")

CASES = {
    "add_to_action_without_one": [
        Change("spaceship_general", "v_flight_ready", Combo.parse("rctrl+ralt+np_7"))
    ],
    "fill_a_cleared_slot": [
        Change("spaceship_general", "v_eject", Combo.parse("rctrl+rshift+delete"))
    ],
    "new_action_in_existing_map": [
        Change("spaceship_general", "v_toggle_quantum_mode", Combo.parse("rctrl+lalt+b"))
    ],
    "new_action_map": [Change("spaceship_power", "v_power_toggle", Combo.parse("rctrl+rshift+p"))],
    "replace_keeps_mode": [Change("player", "wave", Combo.parse("lctrl+np_add"))],
    "several": [
        Change("spaceship_power", "v_power_increase", Combo.parse("rctrl+pgup")),
        Change("spaceship_power", "v_power_decrease", Combo.parse("rctrl+pgdn")),
        Change("spaceship_general", "v_eject", None),
    ],
}


def _apply(text: str, changes: list[Change]) -> str:
    for c in changes:
        text = apply_text(text, c)
    return text


@pytest.mark.parametrize("name", sorted(CASES))
def test_golden_files(name):
    """Each change matches the recorded result exactly, byte for byte."""
    want = (FIXTURES / f"after_{name}.xml").read_text(encoding="utf-8")
    assert _apply(BEFORE, CASES[name]) == want


@pytest.mark.parametrize("name", sorted(CASES))
def test_every_other_line_stays_as_it_was(name):
    after = _apply(BEFORE, CASES[name])
    old, new = BEFORE.splitlines(), after.splitlines()
    removed = [line for line in old if line not in new]
    assert len(removed) <= sum(1 for c in CASES[name])  # only the rebinds it replaced
    assert all("<rebind" in line for line in removed)
    assert not check(BEFORE, after, CASES[name])  # reads back exactly, nothing else moved


def test_windows_line_endings_stay_windows_line_endings():
    crlf = BEFORE.replace("\n", "\r\n")
    for changes in CASES.values():
        after = _apply(crlf, changes)
        assert "\n" not in after.replace("\r\n", "")  # no bare line feeds crept in
        assert after.replace("\r\n", "\n") == _apply(BEFORE, changes)


def test_a_self_closing_action_opens_up():
    text = BEFORE.replace(
        '   <action name="wave">\n'
        '    <rebind input="kb1_rctrl+np_add" activationMode="double_tap"/>\n'
        "   </action>",
        '   <action name="wave"/>',
    )
    after = apply_text(text, Change("player", "wave", Combo.parse("rctrl+np_add")))
    assert '<action name="wave">\n    <rebind input="kb1_rctrl+np_add"/>\n   </action>' in after
    assert not check(text, after, [Change("player", "wave", Combo.parse("rctrl+np_add"))])


def test_names_are_matched_whole():
    """v_eject must not match v_eject_seat, and the other way round."""
    text = BEFORE.replace('name="v_eject"', 'name="v_eject_seat"')
    after = apply_text(text, Change("spaceship_general", "v_eject", Combo.parse("rctrl+e")))
    assert 'name="v_eject_seat">\n    <rebind input="kb1_ "/>' in after
    assert re.search(r'<action name="v_eject">\s*<rebind input="kb1_rctrl\+e"/>', after)


# -- writing for real, to a copy --
@pytest.fixture
def game(tmp_path):
    path = tmp_path / "LIVE/user/client/0/Profiles/default/actionmaps.xml"
    path.parent.mkdir(parents=True)
    path.write_text(BEFORE, encoding="utf-8", newline="")
    return path


@pytest.fixture
def backups(tmp_path):
    return Backups(tmp_path / "bind-backups" / "LIVE")


def test_write_backs_up_first_and_reads_back(game, backups):
    result = write_changes(game, CASES["several"], backups, "Added 2 keybinds")
    assert result.changed == 3
    assert result.backup.read_text(encoding="utf-8") == BEFORE
    assert game.read_text(encoding="utf-8") == (FIXTURES / "after_several.xml").read_text(
        encoding="utf-8"
    )
    [b] = backups.list()
    assert b.summary == "Added 2 keybinds" and b.original
    assert not list(game.parent.glob(".actionmaps-*"))  # no temporary file left behind


def test_a_windows_file_is_written_and_restored_with_its_line_endings(game, backups):
    crlf = BEFORE.replace("\n", "\r\n").encode("utf-8")
    game.write_bytes(crlf)
    result = write_changes(game, CASES["several"], backups, "Added 2 keybinds")
    written = game.read_bytes()
    assert b"\r\n" in written and b"\n" not in written.replace(b"\r\n", b"")
    restore(game, result.backup, backups)
    assert game.read_bytes() == crlf


def test_a_damaged_file_is_never_touched(game, backups):
    game.write_text(BEFORE[:-40], encoding="utf-8")
    damaged = game.read_bytes()
    with pytest.raises(WriteError, match="couldn't be read"):
        write_changes(game, CASES["several"], backups, "x")
    assert game.read_bytes() == damaged
    assert not backups.list()


def test_an_unexpected_change_is_rolled_back(game, backups, monkeypatch):
    """If what lands on disk has moved anything else, the old file goes back."""
    real = writer._atomic_write
    calls = []

    def sloppy(path, text):
        calls.append(text)
        if len(calls) == 1:  # the change, plus a stray edit to Landing Gear
            text = text.replace("kb1_lalt+g", "kb1_lalt+h")
        real(path, text)

    monkeypatch.setattr(writer, "_atomic_write", sloppy)
    with pytest.raises(WriteError, match="put back"):
        write_changes(game, CASES["fill_a_cleared_slot"], backups, "x")
    assert game.read_text(encoding="utf-8") == BEFORE


def test_the_check_catches_strays():
    after = _apply(BEFORE, CASES["fill_a_cleared_slot"]).replace("js1_button19", "js1_button20")
    assert check(BEFORE, after, CASES["fill_a_cleared_slot"])
    extra = _apply(BEFORE, CASES["new_action_map"])
    assert check(BEFORE, extra, [])  # a keybind nobody asked for


def test_restore_backs_up_before_restoring(game, backups):
    first = write_changes(game, CASES["new_action_map"], backups, "Added 1 keybind").backup
    changed = game.read_text(encoding="utf-8")
    safety = restore(game, first, backups)
    assert game.read_text(encoding="utf-8") == BEFORE
    assert safety.read_text(encoding="utf-8") == changed  # so the restore can be undone
    assert [b.summary for b in backups.list()][0] == "Before restoring a backup"


def test_restoring_the_only_recent_backup_works(game, backups):
    """With one recent backup kept, restoring it prunes it: it must be read first."""
    write_changes(game, CASES["new_action_map"], backups, "one")
    write_changes(game, CASES["several"], backups, "two")
    [latest] = [b for b in backups.list() if not b.original]
    before = backups.path(latest).read_bytes()
    restore(game, backups.path(latest), backups)
    assert game.read_bytes() == before


def test_backups_keep_the_original_and_the_last(game, tmp_path):
    t = [datetime(2026, 12, 10, tzinfo=UTC)]

    def now():
        t[0] += timedelta(seconds=1)
        return t[0]

    b = Backups(tmp_path / "bk", now=now)
    for i in range(KEEP + 5):
        b.take(game, f"change {i}")
    items = b.list()
    assert len(items) == KEEP + 1
    assert sum(1 for x in items if x.original) == 1
    assert next(x for x in items if x.original).summary == "change 0"
    assert items[0].summary == f"change {KEEP + 4}"
    assert len(list((tmp_path / "bk").glob("actionmaps-*.xml"))) == KEEP + 1


# -- waiting for the game to close --
def test_changes_wait_while_the_game_runs():
    assert not ready_to_apply(True, None, 100.0)
    assert not ready_to_apply(False, 100.0, 100.0 + QUIET_S - 0.1)  # still writing
    assert ready_to_apply(False, 100.0, 100.0 + QUIET_S)
    assert ready_to_apply(False, None, 0.0)


def test_the_queue_survives_a_restart_and_keeps_the_latest_per_slot():
    q = PendingQueue()
    q.add(CASES["several"], "Added 2 keybinds")
    q.add([Change("spaceship_power", "v_power_increase", Combo.parse("rctrl+home"))], "Changed 1")
    cfg: dict = {}
    q.to_config(cfg)
    back = PendingQueue.from_config(cfg)
    assert len(back.changes) == 3
    inc = next(c for c in back.changes if c.action == "v_power_increase")
    assert inc.combo == Combo.parse("rctrl+home")
    assert next(c for c in back.changes if c.action == "v_eject").combo is None
    back.clear()
    back.to_config(cfg)
    assert "pending_binds" not in cfg


def test_only_the_writer_writes_game_files():
    """No other module opens actionmaps.xml (or anything in the game folder) to write."""
    root = Path(__file__).parent.parent / "dudecmd"
    allowed = {
        root / "binds" / "writer.py",
        root / "binds" / "backups.py",
        root / "importer" / "channel.py",  # writes only its own cache (cache_dir / ...)
    }
    pattern = re.compile(r"(write_text|write_bytes|os\.replace|open\([^)]*['\"][wa])")
    offenders = []
    for path in root.rglob("*.py"):
        if path in allowed:
            continue
        src = path.read_text(encoding="utf-8")
        if "ACTIONMAPS_REL" in src or "actionmaps.xml" in src:
            if pattern.search(src):
                offenders.append(path.relative_to(root).as_posix())
    assert offenders == []
