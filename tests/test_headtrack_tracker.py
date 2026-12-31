"""Head tracking's tracker process: finding center, the far-turn model, camera start-up
and the process that runs while the game does. No camera and no models needed: the
pieces are stood in for."""

from __future__ import annotations

import hashlib
import io
import math
import random
import threading
import time

import numpy as np
import pytest

from dudecmd import system
from dudecmd.headtrack import camera as cam
from dudecmd.headtrack import models, shape, trace, tracker, worker
from dudecmd.headtrack.shape import rotation_from_angles as rot

# -- finding center --


def test_center_waits_for_the_readings_to_settle():
    """A camera's first readings wander by degrees while its exposure settles. Center
    comes from the settled ones."""
    rng = random.Random(3)
    c = tracker.Centering()
    found, t = None, 0.0
    for i in range(120):
        wobble = 6.0 if i < 40 else 0.3
        pose = rot(4 + rng.gauss(0, wobble), -7 + rng.gauss(0, wobble))
        found = c.add(t, pose)
        if found:
            break
        t += 1 / 30
    assert found and i >= 40 + 11  # nothing from the noisy start is in it
    center, noise = found
    yaw, pitch, _ = shape.look_angles(center)
    assert (yaw, pitch) == pytest.approx((4, -7), abs=0.5)
    assert 0.1 <= noise < 0.8


def test_center_is_never_taken_in_the_first_second():
    c = tracker.Centering()
    assert all(c.add(i / 30, rot(0, 0)) is None for i in range(29))
    assert c.add(1.0, rot(0, 0)) is not None


def test_a_camera_that_never_settles_still_gets_a_center():
    rng = random.Random(5)
    c = tracker.Centering()
    found, t = None, 0.0
    while found is None and t < 20:
        found = c.add(t, rot(rng.gauss(0, 3), rng.gauss(0, 3)))
        t += 1 / 30
    assert found and 8.0 <= t < 8.2
    assert found[1] == 0.45  # a typical noise figure, not the wild one measured


def test_centering_starts_its_run_again_after_a_lost_face():
    c = tracker.Centering(min_seconds=0.0)
    for i in range(11):
        assert c.add(i / 30, rot(0, 0)) is None
    assert c.add(11 / 30, None) is None
    for i in range(12, 23):
        assert c.add(i / 30, rot(0, 0)) is None
    assert c.add(23 / 30, rot(0, 0)) is not None


# -- the far-turn model --

MESH_LIMIT = 45.0  # where Face Mesh stops seeing a face
DISAGREES = rot(4.0, -3.0, 2.0)  # the far-turn model reads every pose a little differently


def _sweep(far_turns: bool, peak: float = 70.0, pitch: float = 0.0):
    """A head turning out to `peak` degrees and back. Face Mesh sees it up to 45; the
    far-turn model sees all of it, a few degrees off."""
    t = tracker.Tracker(
        shape.Profile(left_right=1.0, drift_seconds=0),
        tracker.FarTurns() if far_turns else None,
        tracker.Centering(min_seconds=0.0),
    )
    out, calls = [], [0]
    for i in range(12 + 240):
        angle = 0.0 if i < 12 else peak * math.sin(math.pi * (i - 12) / 240)
        truth = rot(angle, pitch * angle / peak)

        def read_far(truth=truth):
            calls[0] += 1
            return DISAGREES.T @ truth

        mesh = truth if abs(angle) <= MESH_LIMIT else None
        out.append((angle, t.frame(i / 30, mesh, read_far)))
    return out, calls[0]


def test_the_far_turn_model_takes_over_past_what_face_mesh_sees():
    out, _ = _sweep(far_turns=True)
    past = [r for angle, r in out if angle > MESH_LIMIT]
    assert past and all(r.source == tracker.FAR and r.state == shape.TRACKING for r in past)
    # The raw reading follows the real head through the hand-over, both ways.
    for angle, r in out[12:]:
        assert r.raw[0] == pytest.approx(angle, abs=1.5)
    # And the view never stands still or lurches.
    views = [r.yaw for _, r in out[12:]]
    steps = [abs(b - a) for a, b in zip(views, views[1:], strict=False)]
    assert max(steps) < 4.0


def test_without_it_the_view_freezes_at_the_far_turn():
    out, calls = _sweep(far_turns=False)
    assert calls == 0
    past = [r for angle, r in out if angle > MESH_LIMIT]
    assert sum(r.state == shape.HOLDING for r in past) > 0.8 * len(past)


def test_the_far_turn_model_only_runs_when_the_head_is_turned():
    out, calls = _sweep(far_turns=True)
    past = sum(angle > MESH_LIMIT for angle, _ in out)
    turned = sum(22 <= angle <= MESH_LIMIT for angle, _ in out)
    assert calls <= past + turned / 3 + 2  # every picture past the limit, a third before
    # A head that stays near the middle never pays for it.
    _, calls = _sweep(far_turns=True, peak=15.0)
    assert calls == 0


def test_looking_far_up_is_covered_too():
    f = tracker.FarTurns()
    for i in range(10):
        assert f.update(i / 30, rot(0, 25), lambda: rot(0, 25))[1] == tracker.MESH
    got, source = f.update(10 / 30, None, lambda: rot(0, 32))
    assert source == tracker.FAR and shape.look_angles(got)[1] == pytest.approx(32, abs=0.5)


def test_a_beanie_seen_from_above_isnt_read_as_a_face():
    """Head down, Face Mesh loses the face, and the far-turn model reads one into the
    hat. The view holds, looking down, instead of following it."""
    t = tracker.Tracker(shape.Profile(drift_seconds=0), centering=tracker.Centering(count=4))
    for i in range(40):
        t.frame(i / 30, rot(0, 0))
    for i in range(10):
        r = t.frame((40 + i) / 30, rot(0, -3.0 * i), lambda: rot(0, -27))
    for i in range(30):
        r = t.frame((50 + i) / 30, None, lambda: rot(-25, -30))  # the hat
        assert r.source == tracker.NONE and abs(r.yaw) < 1 and r.pitch < -30
    r = t.frame(80 / 30, rot(0, -27))
    assert r.source == tracker.MESH and r.state == shape.TRACKING


def test_a_cup_in_front_of_a_face_looking_ahead_gets_no_reading():
    """The far-turn model would read something from a cup. It isn't asked."""
    f, asked = tracker.FarTurns(), [0]

    def read_far():
        asked[0] += 1
        return rot(40, 10)

    for i in range(10):
        f.update(i / 30, rot(3, -2), read_far)
    for i in range(10, 40):
        assert f.update(i / 30, None, read_far) == (None, tracker.NONE)
    assert asked[0] == 0


def test_a_far_reading_that_jumps_is_not_believed():
    f = tracker.FarTurns()
    for i in range(10):
        f.update(i / 30, rot(40, 0), lambda: rot(40, 0))
    assert f.update(10 / 30, None, lambda: rot(-50, 20)) == (None, tracker.NONE)
    # and one that says the face is looking at the camera, while Face Mesh sees no face,
    # is something in the way
    for i in range(11, 21):
        f.update(i / 30, rot(40, 0), lambda: rot(40, 0))
    assert f.update(21 / 30, None, lambda: rot(12, 0)) == (None, tracker.NONE)


def test_the_far_turn_model_gives_up_when_the_face_has_been_gone_a_while():
    f = tracker.FarTurns()
    for i in range(10):
        f.update(i / 30, rot(40, 0), lambda: rot(40, 0))
    assert f.update(10 / 30 + 1.0, None, lambda: rot(42, 0)) == (None, tracker.NONE)


# -- the tracker --


def test_recenter_takes_the_next_picture_with_a_face():
    t = tracker.Tracker(shape.Profile(drift_seconds=0), None, tracker.Centering(min_seconds=0))
    for i in range(12):
        r = t.frame(i / 30, rot(0, 0))
    assert r.state == shape.TRACKING and r.said.startswith("Center set")
    for i in range(12, 60):
        r = t.frame(i / 30, rot(20, 5))
    assert r.yaw > 10
    t.recenter()
    assert t.frame(2.0, None).said == ""  # no face: it waits
    assert t.frame(2.03, rot(20, 5)).said == "Recentered."
    for i in range(30):
        r = t.frame(2.1 + i / 30, rot(20, 5))
    assert (r.yaw, r.pitch) == pytest.approx((0, 0), abs=0.05)


def test_the_measured_noise_sets_the_profile():
    rng = random.Random(2)
    t = tracker.Tracker(centering=tracker.Centering(min_seconds=0))
    for i in range(40):
        t.frame(i / 30, rot(rng.gauss(0, 0.25), rng.gauss(0, 0.25)))
    assert t.shaper is not None and 0.1 <= t.profile.noise < 0.5


# -- model files --


def test_rotations_from_both_models_share_one_frame():
    # MediaPipe's matrix carries a scale and has the camera's left and right.
    turned_right = rot(30, 0)
    flip = np.diag([-1.0, 1.0, 1.0])
    matrix = np.eye(4)
    matrix[:3, :3] = 9.0 * (flip @ turned_right @ flip)
    assert models.head_rotation(matrix) == pytest.approx(turned_right)
    # 6DRepNet's output is the inverse, in image axes.
    axes = np.diag([1.0, -1.0, -1.0])
    assert models.far_rotation(axes @ turned_right.T @ axes) == pytest.approx(turned_right)
    mean = models.mean_rotation([rot(10, 0), rot(20, 0)])
    assert shape.look_angles(mean)[0] == pytest.approx(15, abs=0.05)


def test_the_crop_for_the_far_turn_model_stays_inside_the_picture():
    assert models.face_crop((480, 640, 3), (300, 200, 400, 320)) == (278, 188, 422, 332)
    x0, y0, x1, y1 = models.face_crop((480, 640, 3), (560, 400, 700, 520))
    assert (x1, y1) == (640, 480) and x0 >= 0 and y0 >= 0


def test_fetch_checks_each_model_before_putting_it_in_place(tmp_path, monkeypatch):
    good = {models.MESH: b"mesh model", models.FAR: b"far model"}
    monkeypatch.setattr(
        models,
        "FILES",
        {
            n: (f"https://example/{n}", hashlib.sha256(b).hexdigest(), 0.1, "x")
            for n, b in good.items()
        },
    )
    served = dict(good)
    served[models.FAR] = b"something else"

    def open_url(url, timeout=None):
        return io.BytesIO(served[url.rsplit("/", 1)[1]])

    with pytest.raises(system.SystemProblem):
        models.fetch(tmp_path, say=lambda s: None, open_url=open_url)
    assert (tmp_path / models.MESH).read_bytes() == b"mesh model"
    assert not (tmp_path / models.FAR).exists() and not list(tmp_path.glob("*.part"))
    assert models.installed(tmp_path, far_turns=False) and not models.installed(tmp_path)
    served[models.FAR] = good[models.FAR]
    asked = []
    models.fetch(tmp_path, say=asked.append, open_url=open_url)
    assert models.installed(tmp_path) and len(asked) == 1  # only the missing one


def test_low_light_boost_doesnt_flicker():
    b = models.Boost("auto")
    assert [b.wanted(v) for v in (100, 75, 69, 80, 89, 91, 80)] == [
        False, False, True, True, True, False, False,
    ]  # fmt: skip
    assert models.Boost("on").wanted(200) and not models.Boost("off").wanted(5)


# -- the camera --


class FakeCapture:
    """A webcam: which modes deliver pictures, and when it goes quiet."""

    def __init__(self, works=lambda mode: True, opened=True, quiet_after=None):
        self.works, self.opened, self.quiet_after = works, opened, quiet_after
        self.mode, self.reads, self.released = None, 0, False

    def isOpened(self):  # noqa: N802 (OpenCV's name)
        return self.opened

    def read(self):
        time.sleep(0.002)
        if self.mode is None or not self.works(self.mode):
            return False, None
        self.reads += 1
        if self.quiet_after is not None and self.reads > self.quiet_after:
            return False, None
        return True, np.full((4, 4, 3), self.reads % 256, np.uint8)

    def release(self):
        self.released = True


def _camera(capture=None, open_capture=None, **limits):
    limits = {"first_picture_limit": 0.15, "steady_limit": 0.3, "stall_limit": 0.15} | limits
    return cam.Camera(
        open_capture=open_capture or (lambda index: capture),
        apply_mode=lambda c, mode: setattr(c, "mode", mode),
        **limits,
    )


def _wait(check, seconds=3.0):
    end = time.perf_counter() + seconds
    while not check() and time.perf_counter() < end:
        time.sleep(0.01)
    return check()


def test_the_camera_runs_in_its_first_mode_when_that_works():
    capture = FakeCapture()
    c = _camera(capture)
    assert c.state == cam.STOPPED
    c.start()
    assert _wait(lambda: c.state == cam.RUNNING)
    assert c.mode == cam.MODES[0]
    first = c.newest(1.0)
    assert first is not None and first[0].shape == (4, 4, 3)
    time.sleep(0.05)
    newer = c.newest(1.0)
    assert int(newer[0][0, 0, 0]) > int(first[0][0, 0, 0]) + 1  # old pictures were dropped
    c.stop()
    assert capture.released and c.state == cam.STOPPED


def test_a_mode_that_gives_no_pictures_is_given_up_on():
    """The MX Brio hung in a mode it said it supported. The next mode is tried."""
    capture = FakeCapture(works=lambda mode: mode.fps != 60)
    c = _camera(capture)
    c.start()
    assert _wait(lambda: c.state == cam.RUNNING)
    assert c.mode == cam.MODES[1]
    assert any("No picture in 640x480 at 60 fps MJPG" in n for n in c.notes)
    c.stop()


def test_a_camera_no_mode_works_on_fails_with_something_to_tell_the_player():
    c = _camera(FakeCapture(works=lambda mode: False))
    c.start()
    assert _wait(lambda: c.state == cam.FAILED)
    assert "FOIP" in c.problem
    assert c.newest(0.01) is None
    c.stop()


def test_a_camera_that_hangs_while_opening_doesnt_hang_the_tracker():
    release = threading.Event()

    def open_capture(index):
        release.wait(5)
        return FakeCapture()

    c = _camera(open_capture=open_capture, open_limit=0.2)
    started = time.perf_counter()
    c.start()
    assert c.state == cam.STARTING
    assert _wait(lambda: c.state == cam.FAILED)
    assert time.perf_counter() - started < 1.5
    assert any("didn't open within" in n for n in c.notes)
    release.set()
    c.stop()


def test_a_camera_that_goes_quiet_is_started_again():
    captures = [FakeCapture(quiet_after=30), FakeCapture()]
    c = _camera(open_capture=lambda index: captures.pop(0))
    c.start()
    assert _wait(lambda: any("went quiet" in n for n in c.notes))
    assert _wait(lambda: c.state == cam.RUNNING and not captures)
    assert c.newest(1.0) is not None
    c.stop()


def test_the_cameras_way_of_opening_is_named_for_each_system():
    assert system.CAMERA_API in ("CAP_DSHOW", "CAP_ANY")
    assert str(cam.MODES[-1]) == "the camera's own mode"


# -- the loop --


class FakeCamera:
    """Hands out one picture per head pose, as fast as it's asked."""

    def __init__(self, poses, fps=30.0, starting=3):
        self.poses, self.fps, self.starting = list(poses), fps, starting
        self.state, self.problem, self.mode, self.notes = cam.STOPPED, "", None, []
        self.i = 0

    def start(self):
        self.state = cam.STARTING

    def stop(self):
        self.state = cam.STOPPED

    def newest(self, wait):
        if self.starting > 0:
            self.starting -= 1
            if self.starting == 0:
                self.state, self.mode = cam.RUNNING, cam.MODES[0]
                self.notes.append("Using 640x480 at 60 fps MJPG.")
            return None
        if self.i >= len(self.poses):
            return None
        self.i += 1
        # A different head pose is a different picture, as it is from a real camera.
        pose = self.poses[self.i - 1]
        shade = 100 if pose is None else 120 + int(abs(pose).sum() * 40) % 120
        return np.full((4, 4, 3), shade, np.uint8), self.i / self.fps


class FakeMesh:
    def __init__(self, camera):
        self.camera = camera

    def find(self, frame, t):
        pose = self.camera.poses[self.camera.i - 1]
        return None if pose is None else models.Face(pose, (1.0, 1.0, 3.0, 3.0))


class FakeOutput:
    def __init__(self):
        self.views, self.started, self.stopped = [], False, False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def set(self, yaw, pitch, roll=0.0, frame_seconds=0.0, lean=0.0):
        self.views.append((yaw, pitch, roll))
        self.leans = [*getattr(self, "leans", []), lean]

    def game_reading(self):
        return True


def _loop(poses, commands=None, settings=None, **parts):
    camera = FakeCamera(poses)
    output = FakeOutput()
    statuses = []
    asked = list(commands or [])

    def next_command():
        # Stop once every picture has been through.
        if camera.i >= len(camera.poses) and camera.starting == 0:
            return "stop" if not asked else asked.pop(0)
        if asked and camera.i >= asked[0][0]:
            return asked.pop(0)[1]
        return None

    if isinstance(parts.get("far"), type):
        parts["far"] = parts["far"](camera)
    code = worker.run(
        settings or worker.Settings(profile={"drift_seconds": 0}),
        statuses.append,
        next_command,
        worker.Parts(camera=camera, mesh=FakeMesh(camera), output=output, **parts),
        report_every=0.0,
        clock=lambda: camera.i / camera.fps,
    )
    return code, statuses, output, camera


def test_the_loop_goes_from_starting_camera_to_tracking():
    poses = [rot(0, 0)] * 40 + [rot(20, 0)] * 60
    code, statuses, output, camera = _loop(poses)
    assert code == 0
    states = [s["state"] for s in statuses]
    seen = list(dict.fromkeys(states))  # in the order they first appear
    assert seen == [
        worker.STARTING_CAMERA,
        worker.FINDING_CENTER,
        worker.TRACKING,
        worker.STOPPED,
    ]
    said = [line for s in statuses for line in s.get("said", [])]
    assert said[0].startswith("Using 640x480") and said[1].startswith("Center set")
    assert output.started and output.stopped and camera.state == cam.STOPPED
    assert output.views[-1][0] > 15 and abs(output.views[0][0]) < 0.01
    assert statuses[-2]["game_reading"] is True and statuses[-2]["source"] == "mesh"
    # Nothing reaches the game until there's a center.
    assert len(output.views) == 100 - 30  # centered at the 30th picture: one second in


def test_the_loop_says_when_the_face_is_lost_and_takes_a_recenter():
    poses = [rot(0, 0)] * 40 + [None] * 20 + [rot(15, 5)] * 60
    code, statuses, output, _ = _loop(poses, commands=[(90, "recenter")])
    assert worker.FACE_LOST in [s["state"] for s in statuses]
    assert any("Recentered." in s.get("said", []) for s in statuses)
    assert output.views[-1][:2] == pytest.approx((0, 0), abs=0.1)


def test_the_loop_uses_the_far_turn_model_when_its_there():
    class Far:
        """Agrees with Face Mesh while it can see the face, and still reads it after."""

        def __init__(self, camera):
            self.camera = camera

        def read(self, frame, box):
            pose = self.camera.poses[self.camera.i - 1]
            return rot(48, 0) if pose is None else pose

    poses = [rot(0, 0)] * 40 + [rot(a, 0) for a in range(0, 46, 3)] + [None] * 30
    _, statuses, output, _ = _loop(poses, far=Far)
    assert statuses[-2]["source"] == "far" and statuses[-2]["state"] == worker.TRACKING
    _, statuses, _, _ = _loop(poses)
    assert statuses[-2]["source"] == "" and statuses[-2]["state"] == worker.FACE_LOST


def test_the_loop_records_angles_only(tmp_path):
    path = tmp_path / "run.csv"
    poses = [rot(0, 0)] * 40 + [rot(10, -4, 6)] * 20 + [None] * 12
    _loop(poses, settings=worker.Settings(profile={"roll": 1.0}, record=str(path)))
    frames = trace.load(path)
    assert len(frames) == 72 - 30
    assert frames[20].source == "mesh" and frames[20].tracked
    assert (frames[25].yaw, frames[25].pitch, frames[25].roll) == pytest.approx(
        (10, -4, 6), abs=0.01
    )
    assert not frames[-1].tracked
    s = trace.summarize(frames)
    assert (s.unread, s.gaps, s.freezes) == (12, 1, 1)
    assert s.longest_gap == pytest.approx(12 / 30, abs=0.01)


def test_a_camera_that_fails_ends_the_loop_with_the_reason():
    class Dead(FakeCamera):
        def start(self):
            self.state, self.problem = cam.FAILED, cam.NO_CAMERA

    camera, statuses = Dead([]), []
    code = worker.run(
        worker.Settings(),
        statuses.append,
        None,
        worker.Parts(camera=camera, mesh=FakeMesh(camera), output=FakeOutput()),
    )
    assert code == 1
    assert statuses[-2]["state"] == worker.CAMERA_PROBLEM and "FOIP" in statuses[-2]["problem"]


def test_the_summary_counts_what_a_lost_face_cost():
    frames = trace.load(
        __import__("pathlib").Path(__file__).parent / "samples/headtrack/far-turns.csv"
    )
    s = trace.summarize(frames)
    assert s.pictures == 1650 and s.unread == sum(not f.tracked for f in frames)
    assert s.gaps >= 4 and 1 <= s.freezes < s.gaps
    assert s.by_far_model == 0  # recorded before there was one
    assert any("frozen" in line for line in s.lines())


# -- the process that runs while the game does --


class FakeProcess:
    made: list = []

    def __init__(self, settings):
        self.settings, self.sent, self.queue, self.is_alive, self.stopped = (
            settings,
            [],
            [],
            True,
            False,
        )
        FakeProcess.made.append(self)

    def send(self, command):
        self.sent.append(command)

    def statuses(self):
        out, self.queue = self.queue, []
        return out

    def alive(self):
        return self.is_alive

    def stop(self, wait=3.0):
        self.stopped = True


@pytest.fixture
def game():
    FakeProcess.made = []
    return {"running": False}


def test_the_tracker_runs_only_while_the_game_does(game):
    ht = worker.HeadTracking(game_running=lambda: game["running"], spawn=FakeProcess)
    assert ht.tick() == {"state": worker.STOPPED} and not FakeProcess.made
    game["running"] = True
    assert ht.tick()["state"] == worker.STARTING_CAMERA and ht.running
    process = FakeProcess.made[0]
    process.queue = [{"state": worker.TRACKING, "said": ["Center set."], "view": (1, 2, 0)}]
    assert ht.tick()["state"] == worker.TRACKING and ht.said == ["Center set."]
    ht.tick()
    assert len(FakeProcess.made) == 1  # one process, however often it's asked
    ht.recenter()
    ht.set_profile(roll=1.0)
    assert process.sent == ["recenter", ("profile", {"roll": 1.0})]
    game["running"] = False
    assert ht.tick() == {"state": worker.STOPPED}
    assert process.stopped and not ht.running
    game["running"] = True
    ht.tick()
    assert len(FakeProcess.made) == 2 and FakeProcess.made[1].settings.profile == {"roll": 1.0}


def test_a_tracker_that_fails_isnt_restarted_until_the_game_is(game):
    ht = worker.HeadTracking(game_running=lambda: game["running"], spawn=FakeProcess)
    game["running"] = True
    ht.tick()
    process = FakeProcess.made[0]
    process.queue = [
        {"state": worker.CAMERA_PROBLEM, "problem": cam.NO_CAMERA},
        {"state": worker.STOPPED},
    ]
    process.is_alive = False
    status = ht.tick()
    assert status["state"] == worker.CAMERA_PROBLEM and "FOIP" in status["problem"]
    for _ in range(5):
        ht.tick()
    assert len(FakeProcess.made) == 1 and ht.status["state"] == worker.CAMERA_PROBLEM
    game["running"] = False
    ht.tick()
    game["running"] = True
    ht.tick()
    assert len(FakeProcess.made) == 2


def test_the_real_process_starts_reports_and_stops():
    """The loop in a process of its own. With no models downloaded it says so and ends;
    that's enough to show the pipe and the process work."""
    if models.installed(far_turns=False):
        pytest.skip("the models are here, so this would open a camera")
    process = worker._Process(worker.Settings())
    got = []
    assert _wait(lambda: got.extend(process.statuses()) or not process.alive(), 30)
    got += process.statuses()
    process.stop()
    assert got and got[0]["state"] == worker.CAMERA_PROBLEM and "fetch" in got[0]["problem"]


def test_the_page_can_run_the_camera_without_the_game(game):
    ht = worker.HeadTracking(game_running=lambda: game["running"], spawn=FakeProcess)
    ht.set_preview(True)
    ht.tick()
    assert ht.running and FakeProcess.made[0].settings.preview
    ht.find_center()
    assert FakeProcess.made[0].sent == ["find center"]
    ht.set_preview(False)
    assert FakeProcess.made[0].sent[-1] == ("preview", False)
    ht.tick()
    assert not ht.running  # no game and no page: the camera goes off
    game["running"] = True
    ht.tick()
    ht.set_preview(True)
    assert FakeProcess.made[1].sent == [("preview", True)]  # same process, pictures on
    ht.restart()
    ht.tick()
    assert len(FakeProcess.made) == 3


def test_a_preview_carries_a_small_picture_and_the_faces_points():
    cv2 = pytest.importorskip("cv2")
    del cv2

    class Point:
        x, y = 0.25, 0.75

    frame = np.full((480, 640, 3), 90, np.uint8)
    jpeg, points = worker._picture(frame, models.Face(rot(0, 0), (0, 0, 1, 1), [Point()] * 3))
    assert jpeg[:2] == b"\xff\xd8" and len(jpeg) < 20_000
    assert np.frombuffer(points, np.float32).tolist() == [0.25, 0.75] * 3
    assert worker._picture(frame, None)[1] == b""


def test_find_center_measures_again():
    t = tracker.Tracker(centering=tracker.Centering(min_seconds=0))
    for i in range(12):
        t.frame(i / 30, rot(0, 0))
    assert t.shaper is not None
    t.find_center()
    assert t.frame(1.0, rot(9, 0)).state == tracker.FINDING_CENTER
    for i in range(20):
        r = t.frame(1.0 + i / 30, rot(9, 0))
    assert r.state == shape.TRACKING and abs(r.yaw) < 0.01  # the new pose is center


# -- a covered face, a still head, learning --


def _face_picture(turn: int = 0, cup: float = 0.0, light: int = 0):
    """A drawn face 200 pixels wide in a 320 by 240 picture: eyes, brows, a mouth.
    turn shifts it sideways; cup raises a pale block over the lower face (0 to 1)."""
    gray = np.full((240, 320), 150 + light, np.float32)
    x = 60 + turn
    gray[20:220, x : x + 200] = 120 + light  # skin
    for ex in (x + 55, x + 125):
        gray[70:74, ex - 14 : ex + 34] = 50  # brow
        gray[88:100, ex - 8 : ex + 28] = 40  # eye
    gray[165:175, x + 70 : x + 130] = 70  # mouth
    if cup > 0:
        top = int(225 - cup * 100)
        gray[top:230, x + 40 : x + 160] = 215
    return gray


BOX = (60, 20, 260, 220)


def test_a_cup_over_the_lower_face_reads_as_covered_and_a_turn_doesnt():
    from dudecmd.headtrack import gate

    cover = gate.Cover()
    t = 0.0

    def see(**how):
        nonlocal t
        t += 1 / 30
        return cover.check(t, gate.bands(_face_picture(**how), BOX))

    for _ in range(30):
        assert not see()
    # The cup comes up over a third of a second, stays two seconds, and goes.
    states = [see(cup=min(1.0, i / 10)) for i in range(70)]
    assert states[0] is False and all(states[6:])  # covered before it's half way up
    assert cover.changed[0] < 1 and cover.changed[1] > 20  # eyes the same, lower face not
    states = [see(cup=max(0.0, 1 - i / 10)) for i in range(20)]
    assert not states[-1] and not any(states[10:])
    # Talking: the mouth opens. Not a cover.
    talking = _face_picture()
    talking[160:185, 150:190] = 40
    assert not cover.check(t + 0.03, gate.bands(talking, BOX))
    # The room gets a little dimmer, slowly. Not a cover.
    assert not any(see(light=-i // 10) for i in range(100))
    # A head turn moves the eyes too: never covered, and the caller is asked to look
    # for the face's new place.
    asked = []
    for i in range(1, 8):
        assert not see(turn=i * 6)
        asked.append(cover.retake)
    assert any(asked)


def test_a_cover_ends_the_moment_the_head_moves_and_gives_in_after_a_long_time():
    from dudecmd.headtrack import gate

    cover = gate.Cover(give_in=20.0)
    cover.check(0.0, gate.bands(_face_picture(), BOX))
    assert cover.check(0.1, gate.bands(_face_picture(cup=1.0), BOX))
    # Still drinking, and the head turns: follow the head.
    assert not cover.check(0.2, gate.bands(_face_picture(cup=1.0, turn=30), BOX))
    # A microphone swung in front of the mouth and stayed there.
    cover = gate.Cover(give_in=20.0)
    cover.check(0.0, gate.bands(_face_picture(), BOX))
    t, held = 0.0, 0
    while t < 25.0:
        t += 0.1
        held += cover.check(t, gate.bands(_face_picture(cup=0.6), BOX))
    assert 195 <= held <= 201 and not cover.covered


def test_the_bands_need_a_face_big_enough_to_cut():
    from dudecmd.headtrack import gate

    upper, lower = gate.bands(_face_picture(), BOX)
    assert upper.shape == (4, 12) and lower.shape == (5, 12)
    assert gate.bands(np.zeros((4, 4), np.uint8), (1.0, 1.0, 3.0, 3.0)) is None


def test_a_covered_face_holds_the_view_through_the_tracker():
    t = tracker.Tracker(centering=tracker.Centering(min_seconds=0))
    now = 0.0
    for _ in range(40):
        r = t.frame(now, rot(10, 0))
        now += 1 / 30
    held_at = r.yaw
    assert r.state == shape.TRACKING and not r.covered
    for _ in range(90):  # a cup: Face Mesh swings 12 degrees, and isn't believed
        r = t.frame(now, rot(22, 4), covered=True)
        now += 1 / 30
        assert r.covered and r.state == shape.HOLDING
        assert abs(r.yaw - held_at) < 0.01  # not one step of the false turn got out
    for _ in range(30):
        r = t.frame(now, rot(10, 0))
        now += 1 / 30
    assert r.state == shape.TRACKING and not r.covered and abs(r.yaw - held_at) < 0.5


def test_an_empty_chair_eases_the_view_to_center():
    s = shape.Shaper(shape.Profile(noise=0.1))
    t = 0.0
    for _ in range(30):
        out = s.update(rot(30, 10), t)
        t += 1 / 30
    assert abs(out.yaw) > 20
    for _ in range(int(2.9 * 30)):
        held = s.update(None, t)
        t += 1 / 30
    assert held.state == shape.HOLDING and abs(held.yaw - out.yaw) < 3  # bridged, then held
    for _ in range(90):
        gone = s.update(None, t)
        t += 1 / 30
    assert abs(gone.yaw) < 0.5 and abs(gone.pitch) < 0.5
    # Something over the face is not an empty chair: that holds for as long as it takes.
    s2 = shape.Shaper(shape.Profile(noise=0.1))
    for i in range(30):
        s2.update(rot(30, 0), i / 30)
    kept = s2.update(rot(30, 0), 1.0).yaw
    for i in range(300):
        covered = s2.update(rot(45, 0), 1.0 + i / 30, trust=0.0)
    assert covered.state == shape.HOLDING and abs(covered.yaw - kept) < 0.01


def test_the_models_rest_while_the_head_is_still_and_wake_when_the_picture_changes():
    from dudecmd.headtrack import gate

    idle = gate.Idle()
    picture = np.full((30, 40), 100, np.uint8)
    ran, t = 0, 0.0
    for _ in range(90):  # three seconds of sitting still
        if not idle.skip(t, picture):
            ran += 1
            idle.pose(t, (0.1, 0.0, 0.0), noise=0.2)
        t += 1 / 30
    assert ran <= 30 + 21 and idle.resting  # a second of every frame, then 10 a second
    moved = picture.copy()
    moved[10:25, 10:30] = 180  # a hand comes up
    assert not idle.skip(t, moved) and not idle.resting  # the very next picture
    idle.pose(t, (0.1, 0.0, 0.0), noise=0.2)
    assert not idle.skip(t + 1 / 30, moved)  # and it stays awake until still again
    # A moving head never rests.
    idle = gate.Idle()
    skipped = 0
    for i in range(60):
        skipped += idle.skip(i / 30, picture)
        idle.pose(i / 30, (i * 1.0, 0.0, 0.0), noise=0.2)
    assert skipped == 0


def test_steadiness_follows_a_noisier_picture():
    from dudecmd.headtrack import gate

    profile = shape.Profile(noise=0.2)
    learner = gate.Learner(profile)
    rng = np.random.default_rng(1)
    said, t = [], 0.0
    for _ in range(30 * 120):  # two minutes of a dim, jittery picture
        note = learner.add(t, (rng.normal(0, 0.6), rng.normal(0, 0.3), 0.0))
        if note:
            said.append(note)
        t += 1 / 30
    assert 0.5 < profile.noise <= 0.8
    assert (
        said
        and "smoothing" in said[0]
        and learner.learned["noise"] == pytest.approx(profile.noise, abs=0.1)
    )
    # A turning head isn't noise.
    profile = shape.Profile(noise=0.2)
    learner = gate.Learner(profile)
    for i in range(30 * 60):
        learner.add(i / 30, (30 * math.sin(i / 20), 0.0, 0.0))
    assert profile.noise == 0.2 and "noise" not in learner.learned


def test_a_range_the_player_keeps_running_past_is_widened_and_an_unused_one_narrowed():
    from dudecmd.headtrack import gate

    profile = shape.Profile(range_left=36.0)  # a measured full turn of 40
    learner = gate.Learner(profile)
    t, said = 0.0, []
    for _ in range(5):  # five separate turns well past it
        for yaw in (0.0, -30.0, -46.0, -46.0, -30.0, 0.0):
            said.append(learner.add(t, (yaw, 0.0, 0.0)))
            t += 0.1
    assert profile.range_left == 37.0 and learner.learned == {"range_left": 37.0}
    assert "widened your left range" in "".join(said)
    assert profile.range_right == 45.0
    # Ten minutes in which the player never turned right past 20 of a measured 50.
    for i in range(6100):
        learner.add(t + i * 0.1, (20.0 if i % 50 == 0 else 0.0, 0.0, 0.0))
    learned = learner.finish()
    assert learned["range_right"] == 44.0 and "range_up" not in learned


def test_the_loop_rests_the_models_while_the_head_is_still():
    runs = []

    class CountingMesh(FakeMesh):
        def find(self, frame, t):
            runs.append(t)
            return super().find(frame, t)

    camera_poses = [rot(0, 0)] * 150 + [rot(20, 0)] * 30  # five seconds still, then a turn
    camera = FakeCamera(camera_poses)
    output = FakeOutput()
    statuses = []
    worker.run(
        worker.Settings(profile={"drift_seconds": 0}),
        statuses.append,
        lambda: "stop" if camera.i >= len(camera.poses) else None,
        worker.Parts(camera=camera, mesh=CountingMesh(camera), output=output),
        report_every=0.0,
    )
    still = [t for t in runs if t <= 5.0]
    assert len(still) < 150 * 0.6  # one second awake, then a third of them
    assert any(s.get("resting") for s in statuses)
    turn = [t for t in runs if t > 5.0]
    assert turn[0] == pytest.approx(151 / 30)  # awake on its first picture
    assert len(turn) >= 15  # every picture until the head has been still again
    assert output.views[-1][0] > 5  # and the view followed
    assert len(output.views) == 180 - 30  # the output is fed every picture, resting or not


def test_the_loop_looks_less_often_for_a_face_thats_been_gone_a_while():
    runs = []

    class CountingMesh(FakeMesh):
        def find(self, frame, t):
            runs.append(t)
            return super().find(frame, t)

    camera = FakeCamera([rot(0, 0)] * 40 + [None] * 240 + [rot(0, 0)] * 30)
    statuses = []
    worker.run(
        worker.Settings(profile={"drift_seconds": 0}),
        statuses.append,
        lambda: "stop" if camera.i >= len(camera.poses) else None,
        worker.Parts(camera=camera, mesh=CountingMesh(camera), output=FakeOutput()),
        report_every=0.0,
    )
    first_three = [t for t in runs if 1.4 < t <= 4.3]
    later = [t for t in runs if 4.5 < t <= 9.3]
    assert len(first_three) >= 85  # every picture at first
    assert len(later) <= 4.8 * 5 + 2  # then about five looks a second
    assert statuses[-2]["state"] == worker.TRACKING  # and it's found again


def test_a_pause_centers_the_view_rests_the_models_and_ends_at_once():
    runs = []

    class CountingMesh(FakeMesh):
        def find(self, frame, t):
            runs.append(self.camera.i)
            return super().find(frame, t)

    camera, output, statuses = FakeCamera([rot(20, 0)] * 40 + [rot(40, 0)] * 80), FakeOutput(), []
    asked = {60: ("paused", True), 90: ("paused", False)}
    worker.run(
        worker.Settings(profile={"drift_seconds": 0}),
        statuses.append,
        lambda: "stop" if camera.i >= len(camera.poses) else asked.pop(camera.i, None),
        worker.Parts(camera=camera, mesh=CountingMesh(camera), output=output),
        report_every=0.0,
    )
    assert not [i for i in runs if 61 <= i <= 90]  # nothing looks at the picture
    assert 91 in runs  # and the first picture after it is read
    assert any(s["state"] == worker.PAUSED for s in statuses)
    assert output.views.count((0.0, 0.0, 0.0)) >= 30 and output.views[-1][0] > 5


def test_the_smoothing_slider_reaches_the_output():
    camera, output = FakeCamera([rot(0, 0)] * 40), FakeOutput()
    output.smoothing = 0.04
    asked = [("profile", {"steadiness": 0.5})]
    worker.run(
        worker.Settings(profile={"steadiness": 2.0}),
        None,
        lambda: "stop" if camera.i >= 40 else asked.pop() if camera.i == 20 and asked else None,
        worker.Parts(camera=camera, mesh=FakeMesh(camera), output=output),
    )
    assert output.smoothing == pytest.approx(0.02)


def test_the_players_camera_is_found_again_when_its_number_changes(monkeypatch):
    here = [("Cam A", "id-a"), ("Cam B", "id-b")]
    monkeypatch.setattr(system, "list_cameras", lambda: here)
    assert cam.find(0) == 0  # never saved by name: the number stands
    assert cam.find(0, "Cam B", "id-b") == 1
    assert cam.find(0, "Cam B", "another port") == 1
    here[:] = [("Cam A", "id-1"), ("Cam A", "id-2")]
    assert cam.find(1, "Cam A", "gone") == 1 and cam.find(0, "Cam A", "id-2") == 1
    with pytest.raises(system.SystemProblem, match="Cam B isn't connected"):
        cam.find(1, "Cam B", "id-b")  # never some other camera instead
    here.clear()
    assert cam.find(1, "Cam B", "id-b") == 1  # a system that can't name them


@pytest.mark.skipif(not system.IS_WINDOWS, reason="consoles are a Windows thing")
def test_the_tracker_process_has_no_console():
    import sys
    from types import SimpleNamespace

    seen = []
    before = sys._base_executable
    worker._start_quietly(SimpleNamespace(start=lambda: seen.append(sys._base_executable)))
    assert seen[0].lower().endswith("pythonw.exe") and sys._base_executable == before


def test_a_connection_that_is_already_closed_doesnt_stop_the_shutdown(game):
    class Gone:
        def close(self):
            raise OSError(6, "The handle is invalid")

        def send(self, command):
            raise OSError

        poll = send

    import threading
    from types import SimpleNamespace

    process = worker._Process.__new__(worker._Process)
    process._conn, process._lock = Gone(), threading.Lock()
    process._conn.poll = lambda: False
    process._process = SimpleNamespace(join=lambda wait: None, is_alive=lambda: False)
    ht = worker.HeadTracking(game_running=lambda: True, spawn=lambda settings: process)
    ht._process = process
    ht.stop()
    assert not ht.running


def test_the_picture_library_leaves_the_cores_to_the_game():
    cv2 = pytest.importorskip("cv2")
    before = cv2.getNumThreads()
    try:
        worker._spare_the_cores()
        assert cv2.getNumThreads() == worker.PICTURE_THREADS == 2
    finally:
        cv2.setNumThreads(before)


def test_the_self_test_starts_head_tracking_in_its_own_process():
    pytest.importorskip("mediapipe")
    from dudecmd.headtrack.worker import check

    works, said = check()
    assert works, said
    assert "camera library loaded" in said


@pytest.mark.parametrize("fps", [15, 24, 30, 60])
def test_every_report_brings_a_picture_while_the_page_shows_the_camera(fps):
    """Pictures had a clock of their own, and at 24 fps every one could fall between two
    reports: the head moved and the camera picture never came."""
    pytest.importorskip("cv2")  # makes the pictures
    camera, statuses = FakeCamera([shape.rotation_from_angles(0, 0)] * fps * 3, fps), []
    worker.run(
        worker.Settings(preview=True),
        statuses.append,
        lambda: "stop" if camera.i >= len(camera.poses) else None,
        worker.Parts(camera=camera, mesh=FakeMesh(camera), output=FakeOutput()),
        clock=lambda: camera.i / fps,
    )
    live = [s for s in statuses if s["state"] in (worker.FINDING_CENTER, worker.TRACKING)]
    assert len(live) > 20 and all(s.get("picture") for s in live)


# -- lean to zoom --


def _leaned(amount, distances, yaw=0.0):
    """Centers at 60 cm, then sits at each of the distances for a second in turn."""
    track = tracker.Tracker(shape.Profile(lean=amount), far_turns=None)
    ahead, turned = shape.rotation_from_angles(0, 0), shape.rotation_from_angles(yaw, 0)
    out, t = [], 0.0
    for i, d in enumerate([60.0, *distances]):
        for _ in range(90 if i == 0 else 30):
            t += 1 / 30
            r = track.frame(t, turned if i else ahead, distance=d)
        out.append(r.lean)
    return out[1:]


def test_leaning_does_nothing_until_the_slider_is_up():
    assert shape.Profile().lean == 0.0
    assert _leaned(0.0, [40.0, 80.0]) == [0.0, 0.0]


def test_leaning_in_moves_the_view_closer_and_sitting_back_moves_it_away():
    near, back, far = _leaned(1.0, [48.0, 60.0, 70.0])
    assert 6.0 < near < 12.0
    assert abs(back) < 1.0
    assert -shape.LEAN_BACK < far < -3.0


def test_leaning_right_up_to_the_camera_has_a_limit():
    assert _leaned(2.0, [10.0])[0] <= shape.LEAN_IN


def test_a_turned_head_never_zooms_by_itself():
    assert abs(_leaned(1.0, [45.0], yaw=40.0)[0]) < 0.5


def test_recentering_makes_the_place_you_sit_the_new_middle():
    track = tracker.Tracker(shape.Profile(lean=1.0), far_turns=None)
    ahead, t = shape.rotation_from_angles(0, 0), 0.0
    for i in range(240):
        t += 1 / 30
        if i == 150:
            assert track.frame(t, ahead, distance=48.0).lean > 5.0
            track.recenter()
        r = track.frame(t, ahead, distance=60.0 if i < 90 else 48.0)
    assert abs(r.lean) < 0.5


def test_a_slow_lean_keeps_the_models_awake():
    from dudecmd.headtrack import gate

    idle = gate.Idle()
    for i in range(90):
        t = i / 30
        idle.pose(t, (0.0, 0.0, 0.0), 0.1, 60.0 - 4.0 * t)
        assert not idle.skip(t, np.full((4, 4), 100))


def test_settings_saved_by_a_newer_version_still_load():
    """A field this version doesn't know stopped the tracker and emptied the Settings page."""
    p = shape.Profile.saved({"lean": 0.5, "from_the_future": 3})
    assert p.lean == 0.5 and not hasattr(p, "from_the_future")
    code, statuses, _out, _camera = _loop(
        [shape.rotation_from_angles(0, 0)] * 60,
        settings=worker.Settings(profile={"drift_seconds": 0, "from_the_future": 3}),
    )
    assert code == 0 and statuses[-1]["state"] == worker.STOPPED
