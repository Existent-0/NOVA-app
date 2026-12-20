"""The Linux side of the platform layer. These run on any system: nothing here needs a
real /dev/uinput, keyboard or X server."""

from __future__ import annotations

import struct
import sys
import types
from pathlib import Path

import pytest

from dudecmd.input.keymap import KIND_KEY, known_tokens, lookup, token_for_scan
from dudecmd.system import linux, linux_input
from dudecmd.system.linux_input import (
    EV_KEY,
    EV_REL,
    EV_SYN,
    EVENT,
    EvdevHooks,
    _has_bit,
    input_devices,
    key_code,
    scan_of,
)


def test_every_key_has_a_linux_code_and_comes_back_the_same():
    for token in known_tokens():
        key = lookup(token)
        if key.kind != KIND_KEY:
            continue
        code = key_code(key)
        assert code is not None, token
        if token == "pause":  # shares its scan code with Num Lock
            continue
        assert token_for_scan(*scan_of(code)) == token, token


def test_known_linux_codes():
    # A few from linux/input-event-codes.h
    for token, code in {
        "escape": 1,
        "a": 30,
        "capslock": 58,
        "f12": 88,
        "rctrl": 97,
        "up": 103,
        "delete": 111,
        "lwin": 125,
        "pause": 119,
    }.items():
        assert key_code(lookup(token)) == code, token


def test_capability_bitmaps():
    # Bit 30 (KEY_A) set in the last word; BTN_LEFT (0x110 = 272) is in word 4 from the end.
    assert _has_bit("40000000", 30)
    assert not _has_bit("40000000", 31)
    keyboard = "0 0 0 0 40000000"
    mouse = "10000 0 0 0 0"
    assert _has_bit(keyboard, 30) and not _has_bit(keyboard, 272)
    assert _has_bit(mouse, 272)


def _fake_device(root: Path, n: int, name: str, keys: str) -> None:
    d = root / f"event{n}" / "device"
    (d / "capabilities").mkdir(parents=True)
    (d / "name").write_text(name + "\n")
    (d / "capabilities" / "key").write_text(keys + "\n")


def test_finds_keyboards_and_mice_but_not_our_own_devices(tmp_path):
    _fake_device(tmp_path, 0, "AT Translated Set 2 keyboard", "0 0 0 0 40000000")
    _fake_device(tmp_path, 1, "Logitech USB Receiver Mouse", "10000 0 0 0 0")
    _fake_device(tmp_path, 2, "Power Button", "0 0 0 0 0")
    _fake_device(tmp_path, 3, "NOVA keyboard", "0 0 0 0 40000000")
    found = {name for _path, name in input_devices(tmp_path)}
    assert found == {"AT Translated Set 2 keyboard", "Logitech USB Receiver Mouse"}


def test_device_events_become_the_same_events_windows_hooks_give():
    linux_input.PHYSICAL_DOWN.clear()
    caps = EvdevHooks._event(EV_KEY, 58, 1)
    assert (caps.kind, caps.down, caps.scan, caps.extended) == ("key", True, 0x3A, False)
    assert 58 in linux_input.PHYSICAL_DOWN
    assert EvdevHooks._event(EV_KEY, 58, 2) is None  # auto-repeat
    up = EvdevHooks._event(EV_KEY, 103, 0)
    assert (up.kind, up.down, up.scan, up.extended) == ("key", False, 0x48, True)
    mouse4 = EvdevHooks._event(EV_KEY, 0x113, 1)
    assert (mouse4.kind, mouse4.button) == ("mouse", 4)
    wheel = EvdevHooks._event(EV_REL, 8, -1)
    assert (wheel.kind, wheel.wheel) == ("wheel", -1)
    EvdevHooks._event(EV_KEY, 58, 0)
    assert 58 not in linux_input.PHYSICAL_DOWN


def test_push_to_talk_works_from_linux_events():
    from dudecmd.triggers.base import PushToTalkState, Trigger

    calls = []
    state = PushToTalkState([Trigger.parse("capslock")], lambda: calls.append("down"),
                            lambda: calls.append("up"))  # fmt: skip
    for value in (1, 0):
        e = EvdevHooks._event(EV_KEY, 58, value)
        state.event(("key", e.scan, e.extended), e.down)
    assert calls == ["down", "up"]


@pytest.fixture
def posix_flags(monkeypatch):
    """Linux open() flags, so the Linux code also runs in tests on Windows."""
    monkeypatch.setattr(linux_input.os, "O_NONBLOCK", 0o4000, raising=False)


def test_sender_writes_key_events(tmp_path, monkeypatch, posix_flags):
    ioctls = []
    fake_fcntl = types.SimpleNamespace(ioctl=lambda fd, req, *a: ioctls.append(req))
    monkeypatch.setitem(sys.modules, "fcntl", fake_fcntl)
    files = []
    real_open = linux_input.os.open

    def fake_open(path, flags, *args):
        f = tmp_path / f"dev{len(files)}"
        files.append(f)
        return real_open(
            f,
            linux_input.os.O_WRONLY
            | linux_input.os.O_CREAT
            | getattr(linux_input.os, "O_BINARY", 0),
        )

    monkeypatch.setattr(linux_input.os, "open", fake_open)
    monkeypatch.setattr(linux_input.time, "sleep", lambda s: None)
    sender = linux_input.UInputSender()
    assert linux_input.UI_DEV_CREATE in ioctls
    sender.press(lookup("a"))
    sender.release(lookup("a"))
    sender.close()
    data = files[0].read_bytes()[1116:]  # after the device setup block
    events = [EVENT.unpack_from(data, i)[2:] for i in range(0, len(data), EVENT.size)]
    assert events == [(EV_KEY, 30, 1), (EV_SYN, 0, 0), (EV_KEY, 30, 0), (EV_SYN, 0, 0)]


def test_missing_permissions_say_what_to_do(monkeypatch, posix_flags):
    monkeypatch.setitem(sys.modules, "fcntl", types.SimpleNamespace(ioctl=lambda *a: None))

    def denied(*_a, **_k):
        raise PermissionError

    monkeypatch.setattr(linux_input.os, "open", denied)
    with pytest.raises(linux_input.SystemProblem, match="Linux Setup"):
        linux_input.UInputSender()
    hooks = EvdevHooks(lambda e: None, devices=lambda: [(Path("/dev/input/event0"), "kbd")])
    with pytest.raises(linux_input.SystemProblem, match="Linux Setup"):
        hooks.start()


def test_focus_guard():
    assert linux_input.focus_guard(lambda: True)() is None
    assert linux_input.focus_guard(lambda: None)() is None  # can't tell: don't block
    assert linux_input.focus_guard(lambda: False)() == linux_input.NOT_FOCUSED


def test_documents_folder_follows_user_dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    (tmp_path / "user-dirs.dirs").write_text('XDG_DOCUMENTS_DIR="$HOME/Dokumente"\n')
    assert linux.documents_dir() == tmp_path / "home" / "Dokumente"
    (tmp_path / "user-dirs.dirs").write_text("# nothing here\n")
    assert linux.documents_dir() == tmp_path / "home" / "Documents"


def test_finds_the_game_in_wine_prefixes(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    lug = tmp_path / "Games" / "star-citizen" / linux.RSI_LIVE
    other = tmp_path / "Games" / "sc-ptu" / linux.RSI_LIVE
    proton = tmp_path / ".local/share/Steam/steamapps/compatdata/123/pfx" / linux.RSI_LIVE
    for p in (lug, other, proton):
        p.mkdir(parents=True)
    found = linux.game_folder_candidates()
    assert found[0] == lug and other in found and proton in found
    assert found.count(lug) == 1


def test_start_at_login_writes_an_autostart_file(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPIMAGE", "/home/me/Apps/My Apps/NOVA.AppImage")
    linux.set_start_at_login(True)
    text = (tmp_path / "autostart" / "nova.desktop").read_text()
    assert "Exec='/home/me/Apps/My Apps/NOVA.AppImage' --minimized" in text
    linux.set_start_at_login(False)
    assert not (tmp_path / "autostart" / "nova.desktop").exists()


def test_event_struct_matches_the_kernel_on_64_bit():
    if struct.calcsize("l") == 8:
        assert EVENT.size == 24
