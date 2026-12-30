"""Game Link (dudecmd/telemetry) against a stand-in for the game's telemetry service."""

from __future__ import annotations

import ast
import time
from pathlib import Path

import pytest

from dudecmd.telemetry import capture, client, passphrase, replay, situation
from dudecmd.telemetry.schema import api_pb2, types_pb2

ROOT = Path(__file__).resolve().parents[1]


def wait_for(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def profile(channel: Path, client_dir: str, value: str | None, *, user="USER") -> Path:
    d = channel / user / "Client" / client_dir / "Profiles" / "default"
    d.mkdir(parents=True)
    row = f'<Attr name="GameTelemetryPassphrase" value="{value}"/>' if value is not None else ""
    f = d / "attributes.xml"
    f.write_text(
        f'<Attributes Version="35">\n <Attr name="Other" value="1"/>\n {row}\n</Attributes>',
        encoding="utf-8",
    )
    return f


# The passphrase


def test_passphrase_is_read_from_the_newest_profile(tmp_path):
    live = tmp_path / "LIVE"
    old = profile(live, "0", "old-one")
    new = profile(live, "1", "pilot&amp;vanguard", user="user")  # case and XML escapes
    t = time.time()
    import os

    os.utime(old, (t - 100, t - 100))
    os.utime(new, (t, t))
    found = passphrase.find([live])
    assert isinstance(found, passphrase.Found)
    assert (found.passphrase, found.channel) == ("pilot&vanguard", "LIVE")


def test_passphrase_says_why_there_is_none(tmp_path):
    live = tmp_path / "LIVE"
    assert passphrase.find([live]) == passphrase.NO_GAME
    live.mkdir()
    assert passphrase.find([live]) == passphrase.NO_PROFILE
    profile(live, "0", None)
    assert passphrase.find([live]) == passphrase.NO_PASSPHRASE
    ptu = tmp_path / "PTU"
    profile(ptu, "0", " padded ")
    assert passphrase.find([live, ptu]) == passphrase.INVALID


def test_passphrase_rules_match_the_game():
    assert passphrase.valid("a" * 128) and not passphrase.valid("a" * 129)
    assert not passphrase.valid(" x") and not passphrase.valid("pilot-é")
    assert (
        passphrase.read(
            "<Attributes><Attr name='GameTelemetryPassphrase' value='  '/></Attributes>"
        )
        is None
    )
    assert passphrase.read("not xml") is None


def test_sister_channels_are_searched(tmp_path):
    for name in ("LIVE", "PTU"):
        (tmp_path / name).mkdir()
    chans = passphrase.channels_from_config({"active_channel": str(tmp_path / "LIVE")})
    assert [c.name for c in chans] == ["LIVE", "PTU"]


# Recordings


def test_recording_round_trips_and_leaves_out_who_you_are(tmp_path):
    path = tmp_path / "a.sctelemetry"
    rec = capture.Recorder(path)
    for f in replay.sample_frames(3):
        rec.add(f)
    rec.close()
    frames = capture.read(path)
    assert [f.header.sequence for f in frames] == [1, 2, 3]
    assert frames[0].actor.state.player_name == ""
    assert frames[0].actor.state.uec_balance == 0
    assert frames[0].vehicle.state.name == "Sample Ship"
    path.write_bytes(path.read_bytes()[:-3])
    with pytest.raises(ValueError, match="cut short"):
        capture.read(path)


# The link


@pytest.fixture
def game():
    with replay.FakeGame(interval=0.02) as g:
        yield g


def link_to(game, secret="sample-passphrase", **kw):
    holder = {"secret": secret}
    link = client.Link(lambda: [], port=game.port, secret=lambda: holder["secret"], **kw)
    link.holder = holder
    return link


def test_link_connects_reads_frames_and_lists_actions(game):
    seen = []
    link = link_to(game, on_status=seen.append)
    link.start()
    try:
        assert wait_for(lambda: link.frames >= 5)
        assert link.status == client.CONNECTED
        assert seen[:2] == [client.CONNECTING, client.CONNECTED]
        assert wait_for(lambda: len(link.actions) == len(game.actions))
        assert situation.states(link.frame)["coupled"] is True
    finally:
        link.stop()
    assert link.status == client.OFF


def test_trigger_reports_what_the_game_said(game):
    link = link_to(game)
    assert link.trigger("v_lights").status == "NOT_CONNECTED"
    link.start()
    try:
        assert wait_for(lambda: link.status == client.CONNECTED and link.actions)
        r = link.trigger("v_lights")
        assert r.ok and r.reached_game
        assert link.trigger("v_lights").status == "RATE_LIMITED"  # again within 200 ms
        assert link.trigger("nope").status == "UNKNOWN_ACTION"
        assert link.trigger("v_lights", hold_ms=500).status == "HOLD_NOT_ALLOWED"
        game.filtered = True
        time.sleep(0.21)
        r = link.trigger("v_lights")
        assert r.status == "FILTERED" and r.reached_game  # the game said no: no key fallback
        assert link.can_trigger("v_lights") and not link.can_trigger("nope")
        assert game.triggered[0] == ("v_lights", None)
        assert ("v_lights", 500) in game.triggered
    finally:
        link.stop()


def test_wrong_passphrase_waits_for_a_new_one(game, monkeypatch):
    monkeypatch.setattr(client, "RETRY_S", (0.05,))
    link = link_to(game, secret="wrong")
    link.start()
    try:
        assert wait_for(lambda: link.status == client.WRONG_PASSPHRASE)
        assert link.frames == 0
        link.holder["secret"] = "sample-passphrase"  # the game saved the right one
        assert wait_for(lambda: link.status == client.CONNECTED)
        game.regenerate("fresh")  # the player clicked Regenerate
        assert wait_for(lambda: link.status == client.WRONG_PASSPHRASE)
        link.holder["secret"] = "fresh"
        assert wait_for(lambda: link.status == client.CONNECTED)
    finally:
        link.stop()


def test_link_waits_for_the_game_and_reconnects(monkeypatch):
    monkeypatch.setattr(client, "RETRY_S", (0.05,))
    first = replay.FakeGame(interval=0.02).start()
    port = first.port
    link = link_to(first)
    link.start()
    try:
        assert wait_for(lambda: link.status == client.CONNECTED)
        first.stop()  # the game closed
        assert wait_for(lambda: link.status == client.WAITING)
        again = replay.FakeGame(interval=0.02, port=port).start()  # started again
        try:
            before = link.frames
            assert wait_for(lambda: link.status == client.CONNECTED and link.frames > before)
        finally:
            again.stop()
    finally:
        link.stop()


def test_no_passphrase_is_explained(tmp_path):
    (tmp_path / "LIVE").mkdir()
    link = client.Link(lambda: [tmp_path / "LIVE"], port=1)
    link.start()
    try:
        assert wait_for(lambda: link.status == client.NO_PASSPHRASE)
    finally:
        link.stop()
    assert "Game Telemetry" in client.status_text(client.NO_PASSPHRASE)


# What a frame says


def test_summary_leaves_out_handle_and_balance():
    f = replay.sample_frames(1)[0]
    rows = dict(situation.summary(f))
    assert rows["Location"] == "Stanton › Hurston › Lorville"
    assert rows["Player"] == "Seated: Pilot Seat, flight mode"
    text = repr(situation.summary(f))
    assert "Sample_Pilot" not in text and "125" not in text


def test_states_only_name_what_is_known():
    f = api_pb2.TelemetryStreamResponse()
    f.game.state = types_pb2.GAME_STATE_IN_GAME
    assert situation.states(f) == {"menu_open": False}  # on foot: no ship states
    f = replay.sample_frames(40)[-1]
    s = situation.states(f)
    assert s["lights"] is False and s["gear_down"] is True and s["coupled"] is True
    assert "esp" not in s  # the ship can't toggle it: unknown, not off
    assert s["quantum_on"] and not s["quantum_traveling"]


# The rules CIG's licence sets (Developer Terms §4 and §5)


def _calls(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
    }


def test_nothing_presses_an_action_because_of_a_frame():
    """trigger() is only for the player's own command. No code that reads frames calls it."""
    pkg = ROOT / "dudecmd" / "telemetry"
    for f in ("situation.py", "capture.py", "passphrase.py"):
        calls = _calls(pkg / f)
        assert "trigger" not in calls and "TriggerGameAction" not in calls, f
    # In client.py the only TriggerGameAction call is inside trigger() itself.
    tree = ast.parse((pkg / "client.py").read_text(encoding="utf-8"))
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef) and fn.name != "trigger":
            names = {getattr(c.func, "attr", "") for c in ast.walk(fn) if isinstance(c, ast.Call)}
            assert "TriggerGameAction" not in names and "trigger" not in names, fn.name
    # And in the whole app, only the player's own commands reach it: one caller of trigger(),
    # and only the pipeline calls that.
    for f in (ROOT / "dudecmd").rglob("*.py"):
        name, calls = f.relative_to(ROOT / "dudecmd").as_posix(), _calls(f)
        assert "trigger" not in calls or name == "input/game_action.py", name
        assert "perform" not in calls or name == "pipeline.py", name
        assert "GameActions" not in calls or name == "service.py", name


def test_telemetry_never_leaves_the_pc():
    pkg = ROOT / "dudecmd" / "telemetry"
    for f in pkg.glob("*.py"):
        text = f.read_text(encoding="utf-8")
        for banned in ("urllib", "requests", "http.client", "socket.", "0.0.0.0"):
            assert banned not in text, (f.name, banned)
    from dudecmd.telemetry import HOST

    assert HOST == "127.0.0.1"


def test_game_link_is_on_by_default():
    from dudecmd.store.config import DEFAULTS

    assert DEFAULTS["game_link"] == {"enabled": True, "actions": True, "actions_told": False}


def test_schema_is_cigs_with_its_licence():
    schema = ROOT / "dudecmd" / "telemetry" / "schema"
    assert (schema / "api.proto").is_file() and (schema / "types.proto").is_file()
    assert "Developer Terms" in (schema / "LICENSE.txt").read_text(encoding="utf-8")
    assert (schema / "VERSION.txt").read_text(encoding="utf-8").startswith("SDK sc-")


# What players are told first (Developer Terms §4: before installation, what it does, its
# limits, how it uses data, and a support and privacy contact)


def test_installer_explains_before_installing():
    iss = (ROOT / "packaging" / "installer.iss").read_text(encoding="utf-8")
    assert "InfoBeforeFile=before_install.txt" in iss
    text = (ROOT / "packaging" / "before_install.txt").read_text(encoding="utf-8")
    for part in ("WHAT NOVA DOES", "ITS LIMITS", "HOW IT USES YOUR DATA", "Game Link"):
        assert part in text
    assert "SUPPORT AND PRIVACY QUESTIONS" in text and "/issues" in text
    assert "PRIVACY_POLICY.md" in text


def test_privacy_policy_covers_game_link():
    text = (ROOT / "docs" / "PRIVACY_POLICY.md").read_text(encoding="utf-8")
    assert "## Game Link" in text
    for part in ("purpose", "recipients", "retention", "delet"):
        assert part in text.lower(), part


@pytest.fixture
def qapp():
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


# What the rest of the app reads (situation.live) and where it goes


class _Link:
    def __init__(self, frame, status=client.CONNECTED, age=0.0, contract=None):
        self.status, self.frame, self.contract = status, frame, contract
        self.last_frame_at = time.monotonic() - age


def _scanning_frame(scanning=True, armistice=False):
    f = replay.sample_frames(1)[0]
    if scanning:
        f.actor.state.operator_mode = types_pb2.ACTOR_OPERATOR_MODE_SCANNING
    f.actor.state.location.armistice_zone = armistice
    return f


def test_live_is_none_unless_the_game_is_telling():
    f = _scanning_frame()
    assert situation.live(None) is None
    assert situation.live(_Link(f, status=client.WAITING)) is None
    assert situation.live(_Link(f, age=client.STALE_S + 1)) is None
    menu = api_pb2.TelemetryStreamResponse()
    menu.CopyFrom(f)
    menu.game.state = types_pb2.GAME_STATE_LOADING
    assert situation.live(_Link(menu)) is None
    now = situation.live(_Link(f))
    assert now.scanning and now.system == "Stanton" and now.armistice is False
    assert not situation.live(_Link(_scanning_frame(False))).scanning
    on_foot = _scanning_frame()
    on_foot.actor.state.locomotion = types_pb2.ACTOR_LOCOMOTION_STATE_ON_FOOT
    assert not situation.live(_Link(on_foot)).scanning


def test_scan_reader_takes_scanning_mode_from_the_game(monkeypatch):
    from dudecmd.ocr import reader as reader_mod

    def no_grab(*_a, **_k):
        raise AssertionError("read the screen for the mode label")

    monkeypatch.setattr(reader_mod.system, "grab_game_window", no_grab)
    told = {"now": situation.live(_Link(_scanning_frame()))}
    r = reader_mod.ScreenReader(lambda _s: None, game=lambda: told["now"])
    assert r.scanning_mode(100.0) is True and r.mode_source == "game"
    r.calm = lambda: True  # in armistice, a long while after the last scan
    assert r.search_every(100.0 + reader_mod.QUIET_AFTER_S) == reader_mod.GAME_SEARCH_EVERY_S
    told["now"] = situation.live(_Link(_scanning_frame(False)))
    assert r.scanning_mode(101.0) is False
    assert r.read_once() is True  # not scanning: nothing read at all
    told["now"] = None  # Game Link off: back to reading the HUD
    calls = []
    monkeypatch.setattr(reader_mod.system, "grab_game_window", lambda *a: calls.append(a))
    assert r.scanning_mode(102.0) is None and calls and r.mode_source == "hud"


def test_system_names_match_uex():
    """Real 5.0 data: the game says "Pyro System" (id "PyroSolarSystem"); UEX says "Pyro"."""
    from dudecmd.telemetry import situation
    from dudecmd.telemetry.schema import types_pb2 as t

    def node(ident, name):
        return t.LocationName(id=ident, display_name=name)

    assert situation.system_name(node("PyroSolarSystem", "Pyro System")) == "Pyro"
    assert situation.system_name(node("StantonSolarSystem", "Stanton System")) == "Stanton"
    assert situation.system_name(node("NyxSolarSystem", "")) == "Nyx"
    assert situation.system_name(node("", "Castra")) == "Castra"


def test_a_seat_with_no_mode_told_leaves_it_to_the_hud(monkeypatch):
    from dudecmd.ocr import reader as reader_mod

    f = _scanning_frame()
    for mode in (types_pb2.ACTOR_OPERATOR_MODE_UNSPECIFIED, 99):  # 99: newer than NOVA's list
        f.actor.state.operator_mode = mode
        assert situation.live(_Link(f)).scanning is None
        assert situation.summary(f)
    calls = []
    monkeypatch.setattr(reader_mod.system, "grab_game_window", lambda *a: calls.append(a))
    r = reader_mod.ScreenReader(lambda _s: None, game=lambda: situation.live(_Link(f)))
    r.scanning_mode(100.0)
    assert calls and r.mode_source == "hud"


def test_a_game_that_goes_quiet_is_noticed_once_and_with_one_watcher(monkeypatch):
    import threading

    monkeypatch.setattr(client, "STALE_S", 0.4)
    monkeypatch.setattr(client, "RETRY_S", (0.1,))
    with replay.FakeGame(interval=0.02) as g:
        link = client.Link(lambda: [], port=g.port, secret=lambda: g.passphrase)
        link.start()
        try:
            assert wait_for(lambda: link.frames > 40)  # well past STALE_S: still connected
            assert link.status == client.CONNECTED and g.streams == 1
            names = [t.name for t in threading.enumerate()]
            assert names.count("game-link-watch") == 1
            g.interval = 1.0  # stalled: the connection is open, and nothing comes
            assert wait_for(lambda: link.status == client.WAITING)
            g.interval = 0.02
            assert wait_for(lambda: link.status == client.CONNECTED and g.streams > 1)
        finally:
            link.stop()
    assert wait_for(lambda: "game-link-watch" not in [t.name for t in threading.enumerate()])
