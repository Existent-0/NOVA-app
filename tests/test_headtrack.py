"""Head tracking's core: shaping a head pose into a view, writing it where the game's
TrackIR library reads it, and pointing the game at the bundled library."""

from __future__ import annotations

import math
import random
import struct
from pathlib import Path

import numpy as np
import pytest

from dudecmd import system
from dudecmd.headtrack import install, output, shape, trace
from dudecmd.headtrack.shape import Profile, Shaper, rotation_from_angles

MINGW = "x86_64-w64-mingw32-gcc"
FAR_TURNS = Path(__file__).parent / "samples" / "headtrack" / "far-turns.csv"

# A plain fit for the math tests: no sensitivity scaling, no drift.
PLAIN = dict(noise=0.05, left_right=1.0, up=1.0, down=1.0, drift_seconds=0)


def run(shaper: Shaper, poses, fps: float = 30.0, t0: float = 0.0):
    out, t = [], t0
    for pose in poses:
        out.append(shaper.update(pose, t))
        t += 1 / fps
    return out


# -- rotations --


def test_angles_round_trip():
    for yaw, pitch, roll in [(0, 0, 0), (30, 10, 0), (-45, -20, 12), (5, 40, -30)]:
        back = shape.look_angles(rotation_from_angles(yaw, pitch, roll))
        assert back == pytest.approx((yaw, pitch, roll), abs=1e-6)


def test_an_off_center_camera_still_gives_a_level_turn():
    """A camera 25 degrees to the side and 15 above sees a turning head as turning and
    tilting. Measured from the neutral pose, a pure turn is a pure turn."""
    camera = rotation_from_angles(30, -15, 4)
    neutral = camera @ rotation_from_angles(0, 0)
    n_pitch = shape.look_angles(neutral)[1]
    worst, worst_subtracting = 0.0, 0.0
    for turn in range(-40, 41, 5):
        seen = camera @ rotation_from_angles(turn, 0)
        yaw, pitch, roll = shape.look_angles(shape.relative(seen, neutral))
        assert yaw == pytest.approx(turn, abs=1e-6)
        worst = max(worst, abs(pitch), abs(roll))
        worst_subtracting = max(worst_subtracting, abs(shape.look_angles(seen)[1] - n_pitch))
    assert worst < 1e-6
    assert worst_subtracting > 3.0  # subtracting the angles instead tilts the view


# -- the view at rest and in motion --


def test_a_still_head_gives_a_still_view():
    rng = random.Random(1)
    s = Shaper(Profile(noise=0.3))
    poses = [
        rotation_from_angles(rng.gauss(0, 0.3), rng.gauss(0, 0.3), rng.gauss(0, 0.3))
        for _ in range(300)
    ]
    out = run(s, poses)[60:]
    assert max(abs(o.yaw) for o in out) < 0.1
    assert max(abs(o.pitch) for o in out) < 0.1


def test_a_quick_turn_gets_through_quickly():
    s = Shaper(Profile(**PLAIN))
    run(s, [rotation_from_angles(0, 0)] * 30)
    out = run(s, [rotation_from_angles(40, 0)] * 30, t0=1.0)
    full = shape.curve(shape.still_zone(40, s.profile.zone_size()), 45, 120, 1.5)
    assert out[4].yaw > 0.75 * full  # within 150 ms
    assert out[-1].yaw == pytest.approx(full, rel=0.02)


def test_the_tested_defaults_reach_the_tested_view():
    """45 degrees of head for 120 of view, scaled by the left/right sensitivity."""
    p = Profile(noise=0.05, drift_seconds=0)
    s = Shaper(p)
    out = run(s, [rotation_from_angles(45 + p.zone_size(), 0)] * 60)
    assert out[-1].yaw == pytest.approx(120 * 0.8, rel=0.03)


def test_each_direction_has_its_own_range():
    s = Shaper(Profile(**PLAIN, range_left=20, range_right=40, range_up=10, range_down=30))
    right = run(s, [rotation_from_angles(20, 0)] * 60)[-1].yaw
    s = Shaper(Profile(**PLAIN, range_left=20, range_right=40, range_up=10, range_down=30))
    left = run(s, [rotation_from_angles(-20, 0)] * 60)[-1].yaw
    assert abs(left) > 2 * abs(right)  # the same turn goes further on the short side


def test_up_and_down_have_their_own_sensitivity():
    views = {}
    for name, pitch in (("up", 15), ("down", -15)):
        s = Shaper(Profile(noise=0.05, drift_seconds=0, up=1.0, down=0.5))
        views[name] = run(s, [rotation_from_angles(0, pitch)] * 60)[-1].pitch
    assert views["down"] == pytest.approx(-0.5 * views["up"], rel=1e-3)
    s = Shaper(Profile(noise=0.05, drift_seconds=0, left_right=0.5))
    half = run(s, [rotation_from_angles(20, 0)] * 60)[-1].yaw
    s = Shaper(Profile(noise=0.05, drift_seconds=0, left_right=1.0))
    assert half == pytest.approx(0.5 * run(s, [rotation_from_angles(20, 0)] * 60)[-1].yaw)


def test_past_the_range_the_view_slows_to_a_stop():
    assert shape.curve(45, 45, 120, 1.5) == pytest.approx(120)
    assert 120 < shape.curve(60, 45, 120, 1.5) < 120 * 1.16
    assert shape.curve(90, 45, 120, 1.5) < 120 * 1.16
    assert shape.curve(-45, 45, 120, 1.5) == pytest.approx(-120)


# -- roll --


def test_roll_is_off_unless_asked_for():
    s = Shaper(Profile(**PLAIN))
    out = run(s, [rotation_from_angles(10, 5, 20)] * 60)
    assert all(o.roll == 0.0 for o in out)
    assert out[-1].raw[2] == pytest.approx(20, abs=1e-6)


def test_roll_follows_the_head_past_its_still_zone():
    s = Shaper(Profile(**PLAIN, roll=1.0))
    small = run(s, [rotation_from_angles(0, 0, 1.0)] * 60)[-1].roll
    assert abs(small) < 0.3  # a head that isn't quite upright doesn't tip the view
    s = Shaper(Profile(**PLAIN, roll=1.0))
    out = run(s, [rotation_from_angles(0, 0, 20)] * 60)[-1]
    assert out.roll == pytest.approx(shape.still_zone(20, 2.0), rel=0.02)
    assert abs(out.yaw) < 0.01 and abs(out.pitch) < 0.01  # and tilting isn't turning
    s = Shaper(Profile(**PLAIN, roll=0.5))
    assert run(s, [rotation_from_angles(0, 0, 20)] * 60)[-1].roll == pytest.approx(
        0.5 * out.roll, rel=1e-3
    )


# -- recenter and drift --


def test_recenter_makes_the_current_pose_the_middle():
    s = Shaper(Profile(**PLAIN, roll=1.0))
    pose = rotation_from_angles(12, -6, 8)
    run(s, [pose] * 30)
    s.recenter(pose)
    out = run(s, [pose] * 10, t0=1.0)[-1]
    assert (out.yaw, out.pitch, out.roll) == pytest.approx((0, 0, 0), abs=0.01)


def test_center_follows_a_slow_slump_but_not_a_look():
    s = Shaper(Profile(noise=0.05, left_right=1.0, drift_seconds=5))
    # sliding 1 degree down the chair over a minute
    out = run(s, [rotation_from_angles(0, -i / 1800) for i in range(1800)])
    assert abs(out[-1].pitch) < 0.2
    # a deliberate 30 degree look held for 10 seconds stays a look
    held = run(s, [rotation_from_angles(30, -1)] * 300, t0=60.0)
    assert held[-1].yaw == pytest.approx(held[60].yaw, rel=0.01)


# -- losing the face --


def test_a_long_loss_holds_then_eases_back():
    s = Shaper(Profile(**PLAIN))
    before = run(s, [rotation_from_angles(10, 0)] * 30)[-1].yaw
    lost = run(s, [None] * 15, t0=1.0)
    # the head was still, so bridging the first quarter second moves nothing
    assert all(abs(o.yaw - before) < 0.05 for o in lost)
    assert [o.state for o in lost] == [shape.BRIDGING] * 7 + [shape.HOLDING] * 8
    # an untrusted reading doesn't end the hold
    assert s.update(rotation_from_angles(60, 0), 1.5, trust=0.2).state == shape.HOLDING
    # back, somewhere else: no step, then it arrives
    back = run(s, [rotation_from_angles(20, 0)] * 30, t0=1.55)
    assert abs(back[0].yaw - lost[-1].yaw) < 1.0
    steps = [abs(b.yaw - a.yaw) for a, b in zip(back, back[1:], strict=False)]
    assert max(steps) < 0.4 * abs(back[-1].yaw - lost[-1].yaw)
    assert back[-1].yaw > before * 2


def test_a_reading_no_head_could_make_is_ignored():
    s = Shaper(Profile(**PLAIN))
    before = run(s, [rotation_from_angles(5, 0)] * 31)[-1].yaw
    out = s.update(rotation_from_angles(65, 0), 31 / 30)  # 1800 degrees a second
    assert out.state == shape.BRIDGING and abs(out.yaw - before) < 0.5


def _turn(drop: set[int], **profile):
    """A steady 60 degrees a second turn at 30 fps, with some frames missing."""
    s = Shaper(Profile(**PLAIN, **profile))
    poses = [None if i in drop else rotation_from_angles(-20 + 2.0 * i, 0) for i in range(40)]
    return [o.yaw for o in run(s, poses)]


def test_a_dropped_frame_mid_turn_is_bridged():
    """One or two frames with no face while the head is turning: the view keeps moving
    and rejoins without a lurch. Holding instead stops it dead and then jumps."""
    whole = _turn(set())
    for drop in ({25}, {25, 26}):
        bridged = _turn(drop)
        held = _turn(drop, bridge_seconds=0.0)
        worst_bridged = max(abs(a - b) for a, b in zip(bridged, whole, strict=True))
        worst_held = max(abs(a - b) for a, b in zip(held, whole, strict=True))
        assert worst_bridged < 0.4 * worst_held
        assert all(b > a for a, b in zip(bridged[20:], bridged[21:], strict=False))
        assert any(b == a for a, b in zip(held[20:], held[21:], strict=False))


def test_a_bridge_fades_and_then_holds():
    """A face gone for good: the bridged motion dies away within a few frames, then the
    view holds. It doesn't sail off."""
    s = Shaper(Profile(**PLAIN))
    at_loss = run(s, [rotation_from_angles(2.0 * i, 0) for i in range(20)])[-1].yaw
    lost = run(s, [None] * 30, t0=20 / 30)
    states = [o.state for o in lost]
    assert states[0] == shape.BRIDGING and states[-1] == shape.HOLDING
    assert shape.BRIDGING not in states[states.index(shape.HOLDING) :]
    assert 0 < lost[-1].yaw - at_loss < 25  # carried on a little, then stopped
    assert lost[-1].yaw == lost[-5].yaw


# -- a recording from the game test --


def _replay(frames, **profile):
    s = Shaper(Profile(**profile))
    return [s.update(f.rotation(), f.t) for f in frames]


def test_the_recorded_trace_loads():
    frames = trace.load(FAR_TURNS)
    assert len(frames) == 1650
    lost = [f for f in frames if not f.tracked]
    assert 0 < len(lost) < 60 and all(f.rotation() is None for f in lost)
    assert max(abs(f.yaw) for f in frames) > 45  # it has far turns in it


def test_single_lost_pictures_in_the_recording_dont_freeze_the_view():
    """The flaw from the game test: at a far turn the face drops out for a picture, and
    the view stopped dead. Now every such picture is bridged."""
    frames = trace.load(FAR_TURNS)
    new = _replay(frames)
    old = _replay(frames, bridge_seconds=0.0)
    singles = [
        i
        for i in range(1, len(frames) - 1)
        if not frames[i].tracked and frames[i - 1].tracked and frames[i + 1].tracked
    ]
    assert len(singles) >= 3
    for i in singles:
        assert new[i].state == shape.BRIDGING
        assert old[i].state == shape.HOLDING and old[i].yaw == old[i - 1].yaw
    # Where the head was moving, the view moves through the gap too.
    moving = [i for i in singles if abs(old[i - 1].yaw - old[i - 2].yaw) > 0.5]
    assert moving and all(new[i].yaw != new[i - 1].yaw for i in moving)


def test_the_recording_never_makes_the_view_jump():
    frames = trace.load(FAR_TURNS)
    out = _replay(frames)
    assert all(math.isfinite(o.yaw) and math.isfinite(o.pitch) for o in out)
    assert max(abs(o.yaw) for o in out) <= 120 * 0.8 * 1.16
    # After the output's smoothing, what the game is given never moves more than a
    # few degrees between two writes.
    memory = bytearray(output.SIZE)
    po = output.PoseOutput(memory)
    worst, last = 0.0, 0.0
    for f, o, nxt in zip(frames, out, frames[1:], strict=False):
        po.set(o.yaw, o.pitch, o.roll)
        for _ in range(max(1, round((nxt.t - f.t) * 250))):
            po.step(1 / 250)
            worst, last = max(worst, abs(po.view()[0] - last)), po.view()[0]
    assert worst < 2.5


# -- the shared memory --


def test_the_block_is_laid_out_the_way_opentracks_dll_reads_it():
    memory = bytearray(output.SIZE)
    output.prepare(memory)
    assert bytes(memory[96:104]) == bytes.fromhex("344ecef4a2b4c63e")
    assert struct.unpack_from("<i", memory, 104)[0] == 3450
    output.write_pose(memory, 30.0, -10.0, 5.0, count=7)
    yaw, pitch, roll = struct.unpack_from("<3f", memory, 12)
    # radians, and the other way round from NOVA's own sense
    assert (yaw, pitch, roll) == pytest.approx(
        (-math.radians(30), math.radians(10), -math.radians(5))
    )
    assert struct.unpack_from("<I", memory, 0)[0] == 7
    assert not output.game_reading(memory)
    struct.pack_into("<i", memory, 92, 3450)  # what the DLL does when the game registers
    assert output.game_reading(memory)


def test_a_centered_head_is_never_written_as_exactly_zero():
    """The DLL reads an all-zero pose as 'not tracking'."""
    memory = bytearray(output.SIZE)
    output.write_pose(memory, 0.0, 0.0, 0.0)
    assert struct.unpack_from("<3f", memory, 12)[0] != 0.0
    output.clear(memory)
    assert struct.unpack_from("<3f", memory, 12) == (0.0, 0.0, 0.0)


def test_the_output_smooths_between_camera_frames():
    memory = bytearray(output.SIZE)
    po = output.PoseOutput(memory)
    po.set(40.0, 0.0, 0.0)
    seen = []
    for _ in range(250):
        po.step(1 / 250)
        seen.append(po.view()[0])
    assert seen[0] < 0.5  # starts gently
    assert max(b - a for a, b in zip(seen, seen[1:], strict=False)) < 2.0
    assert seen[-1] == pytest.approx(40.0, abs=0.1)  # and gets there
    # A slow camera gets more smoothing than the setting, so its frames don't show.
    fast, slow = (
        output.PoseOutput(bytearray(output.SIZE)),
        output.PoseOutput(bytearray(output.SIZE)),
    )
    fast.set(40.0, 0.0, 0.0, frame_seconds=1 / 30)
    slow.set(40.0, 0.0, 0.0, frame_seconds=1 / 8)
    for _ in range(25):
        fast.step(1 / 250)
        slow.step(1 / 250)
    assert slow.view()[0] < fast.view()[0]


def test_the_output_thread_writes_and_centers_when_stopped():
    memory = bytearray(output.SIZE)
    with output.PoseOutput(memory, smoothing=0.01) as po:
        po.set(20.0, 5.0, 0.0)
        import time

        time.sleep(0.25)
        assert po.writes > 10
        assert po.view()[0] == pytest.approx(20.0, abs=1.0)
        assert struct.unpack_from("<i", memory, 104)[0] == 3450
    assert struct.unpack_from("<3f", memory, 12) == (0.0, 0.0, 0.0)


def test_the_system_gives_a_block_of_the_right_size():
    memory = system.head_pose_memory()
    try:
        assert len(memory) == output.SIZE
    finally:
        memory.close()


def test_opentracks_real_dll_reads_back_the_pose_nova_writes(tmp_path):
    """Plays the game's part against the bundled DLL under Wine: fill the shared memory
    with the bytes NOVA writes, load the DLL, register as Star Citizen, ask for poses.
    Runs where Wine and mingw-w64 are installed."""
    import os
    import shutil
    import subprocess

    if system.IS_WINDOWS or not (shutil.which("wine") and shutil.which(MINGW)):
        pytest.skip("needs Wine and mingw-w64")
    exe = tmp_path / "npclient_test.exe"
    source = Path(__file__).parents[1] / "native" / "npclient" / "test_client.c"
    subprocess.run([MINGW, "-O2", "-o", str(exe), str(source), "-lwinmm"], check=True)
    memory = bytearray(output.SIZE)
    output.prepare(memory)
    output.write_pose(memory, 30.0, -10.0, 5.0, count=1)
    (tmp_path / "block.bin").write_bytes(memory)

    def windows_path(p):
        return "Z:" + str(p).replace("/", "\\")

    # Wine wants a bare environment here.
    env = {k: os.environ[k] for k in ("HOME", "PATH", "WINEPREFIX") if k in os.environ}
    env["WINEDEBUG"] = "-all"
    dll = install.dll_folder() / install.DLL_NAME
    cmd = ["wine", str(exe), windows_path(dll), "3", "100", windows_path(tmp_path / "block.bin")]
    said = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=180).stdout
    poses = [line.split() for line in said.splitlines() if line.startswith("P ")]
    assert len(poses) == 3, said
    for _, _clock, _status, yaw, pitch, roll, checksum_ok in poses:
        assert (float(yaw), float(pitch), float(roll)) == pytest.approx((30, -10, 5), abs=0.02)
        assert checksum_ok == "1"


# -- the bundled library --


def test_the_bundled_dll_is_opentracks_unchanged():
    assert install.dll_ok()
    folder = install.dll_folder()
    for name in ("LINUXTRACK-LICENSE.md", "OPENTRACK-LICENSING.txt", "README-CREDIT.txt"):
        assert (folder / name).is_file(), f"{name} ships beside the DLL"


@pytest.fixture
def registry(monkeypatch, tmp_path):
    """The registry value, as a dict, and NOVA's settings folder somewhere empty."""
    value = {"path": None}
    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(system, "trackir_library_folder", lambda: value["path"])
    monkeypatch.setattr(
        system, "set_trackir_library_folder", lambda v: value.__setitem__("path", v)
    )
    return value


def test_install_points_the_game_at_novas_folder_and_remove_puts_it_back(registry):
    registry["path"] = "C:/Program Files/opentrack/modules/"
    assert not install.installed()
    assert install.install() == "C:/Program Files/opentrack/modules/"
    assert registry["path"].endswith("/headtrack/") and "\\" not in registry["path"]
    assert install.dll_ok(install.game_folder())  # the folder the game is sent to has it
    assert install.installed()
    # Installing again doesn't forget what was there first.
    assert install.install() == "C:/Program Files/opentrack/modules/"
    assert install.remove() == "C:/Program Files/opentrack/modules/"
    assert registry["path"] == "C:/Program Files/opentrack/modules/"
    assert not install.installed()


def test_remove_on_a_pc_with_no_tracker_leaves_nothing_behind(registry):
    assert install.install() is None
    assert install.installed()
    assert install.remove() is None
    assert registry["path"] is None
    # and a later install doesn't dig up the old record
    registry["path"] = "D:/TrackIR/"
    assert install.install() == "D:/TrackIR/"


def test_remove_leaves_alone_a_value_something_else_set_since(registry):
    install.install()
    registry["path"] = "D:/TrackIR/"  # the player installed a TrackIR afterwards
    assert install.remove() == "D:/TrackIR/"
    assert registry["path"] == "D:/TrackIR/"


def test_a_changed_dll_is_never_installed(registry, tmp_path):
    (tmp_path / install.DLL_NAME).write_bytes(b"not the file")
    with pytest.raises(system.SystemProblem):
        install.install(tmp_path)
    assert registry["path"] is None


def test_the_command_line_replays_a_trace(registry, monkeypatch, capsys):
    from dudecmd.headtrack import __main__ as cli

    memory = bytearray(output.SIZE)
    monkeypatch.setattr(system, "head_pose_memory", lambda: memory)
    assert cli.main(["replay", str(FAR_TURNS), "--speed", "40"]) == 0
    said = capsys.readouterr().out
    assert "1650 pictures" in said and "run install first" in said.lower()
    assert struct.unpack_from("<i", memory, 104)[0] == 3450
    assert struct.unpack_from("<3f", memory, 12) == (0.0, 0.0, 0.0)  # centered at the end
    assert cli.main(["status"]) == 0
    assert np.isfinite(struct.unpack_from("<3f", memory, 12)).all()


# -- Linux: through the game's Wine --


def test_linux_reads_the_registry_value_from_the_prefix():
    from dudecmd.system import linux

    text = (
        "WINE REGISTRY Version 2\n\n"
        "[Software\\\\Other] 1700000000\n"
        '"Path"="C:\\\\wrong\\\\"\n\n'
        "[Software\\\\NaturalPoint\\\\NATURALPOINT\\\\NPClient Location] 1700000000\n"
        "#time=1da\n"
        '"Path"="Z:/home/pilot/.config/NOVA/headtrack/"\n'
    )
    assert (
        linux._read_user_reg(text, linux.TRACKIR_KEY, "Path")
        == "Z:/home/pilot/.config/NOVA/headtrack/"
    )
    assert linux._read_user_reg("WINE REGISTRY Version 2\n", linux.TRACKIR_KEY, "Path") is None
    assert linux.wine_path("/dev/shm/nova-headtrack") == "Z:\\dev\\shm\\nova-headtrack"
    assert linux.head_tracking_folder_text("/home/p/x/") == "Z:/home/p/x/"


def test_linux_uses_the_running_games_own_wine(tmp_path):
    from dudecmd.system import linux

    game = tmp_path / "4242"
    game.mkdir()
    (game / "environ").write_bytes(
        b"WINEPREFIX=/home/p/Games/star-citizen\x00WINELOADER=/opt/runner/bin/wine\x00X=1\x00"
    )
    loader, env = linux._game_wine(4242, proc=tmp_path)
    assert loader == "/opt/runner/bin/wine"
    assert env["WINEPREFIX"] == "/home/p/Games/star-citizen" and env["X"] == "1"
    (game / "environ").write_bytes(b"HOME=/home/p\x00")  # not a Wine process after all
    assert linux._game_wine(4242, proc=tmp_path) is None
    assert linux._game_wine(1, proc=tmp_path) is None


def test_the_linux_bridge_carries_poses_to_opentracks_dll(tmp_path):
    """The whole Linux chain under Wine: NOVA writes to /dev/shm, the bridge copies it
    into Wine's shared memory, and the real DLL hands it to a stand-in for the game."""
    import os
    import shutil
    import subprocess

    from dudecmd.system import linux

    if system.IS_WINDOWS or not (shutil.which("wine") and shutil.which(MINGW)):
        pytest.skip("needs Wine and mingw-w64")
    root = Path(__file__).parents[1]
    exe = tmp_path / "npclient_test.exe"
    source = root / "native" / "npclient" / "test_client.c"
    subprocess.run([MINGW, "-O2", "-o", str(exe), str(source), "-lwinmm"], check=True)
    env = {k: os.environ[k] for k in ("HOME", "PATH", "WINEPREFIX") if k in os.environ}
    env["WINEDEBUG"] = "-all"
    folder = install.dll_folder()
    memory = system.head_pose_memory()
    with output.PoseOutput(memory, smoothing=0.01) as out:
        out.set(25.0, -8.0, 3.0)
        bridge = subprocess.Popen(
            [
                "wine",
                linux.wine_path(folder / linux.BRIDGE_EXE),
                linux.wine_path(linux.HEAD_POSE_FILE),
            ],
            env=env,
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            assert bridge.stdout.readline().strip() == "bridging"
            cmd = ["wine", str(exe), linux.wine_path(folder / install.DLL_NAME), "3", "20"]
            said = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=180).stdout
            poses = [line.split() for line in said.splitlines() if line.startswith("P ")]
            assert len(poses) == 3, said
            for pose in poses:
                assert [float(v) for v in pose[3:6]] == pytest.approx([25, -8, 3], abs=0.05)
            assert out.game_reading()  # the game's ID came back through the bridge
        finally:
            pass
    assert bridge.wait(timeout=15) == 0  # it ends by itself once NOVA stops writing


def test_leaning_in_is_written_where_opentracks_dll_reads_forward_and_back():
    """Millimeters, and nearer is negative, the way opentrack's own trackers send it."""
    memory = bytearray(output.SIZE)
    output.write_pose(memory, 0.0, 0.0, 0.0, lean=8.0)
    assert struct.unpack_from("<3f", memory, 24) == (0.0, 0.0, -80.0)
    output.clear(memory)
    assert struct.unpack_from("<3f", memory, 24) == (0.0, 0.0, 0.0)
