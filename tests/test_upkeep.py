"""Gear, doors, ship trouble, countermeasures, contracts, the status report, the flight log."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from test_callouts import Flight

from dudecmd.feedback.packs import Clip
from dudecmd.feedback.player import FeedbackPlayer
from dudecmd.feedback.speaker import Speaker
from dudecmd.telemetry import flightlog, status
from dudecmd.telemetry import readings as _readings  # noqa: F401 - the schema loads first
from dudecmd.telemetry.schema import types_pb2 as t

MINE = {"gear", "doors", "trouble", "pods", "contract"}
UP = t.VEHICLE_COMPONENT_DEPLOYMENT_STATE_RETRACTED
DOWN = t.VEHICLE_COMPONENT_DEPLOYMENT_STATE_DEPLOYED


@pytest.fixture
def s():
    f = Flight()
    f.v.flight.state.is_landed = False
    f.v.flight.state.gear = UP
    f.v.flight.instruments.radar_altitude = 3.4e38
    f.v.flight.instruments.speed = 50
    f.v.power.powerplants = f.v.power.engines = f.v.power.weapons = True
    f.v.power.coolers = f.v.power.life_support = True
    f.v.master_mode.spooled = True
    return f


def go(s, seconds, **kw):
    from dudecmd.telemetry.callouts import MOMENTS

    return [c for c in s.go(seconds, **kw) if MOMENTS[c][0] in MINE]


def at(s, height, speed=20):
    i = s.v.flight.instruments
    i.radar_altitude, i.speed = height, speed


def test_gear_is_mentioned_once_after_a_good_while_away(s):
    assert go(s, 70) == []
    at(s, 45, speed=250)
    assert go(s, 5) == []  # passing over
    at(s, 60)
    assert go(s, 5) == []  # there's still time
    at(s, 45)
    assert go(s, 5) == ["gearup"]
    at(s, 400)
    go(s, 90)
    at(s, 40)
    assert go(s, 5) == []  # never got well clear
    at(s, 3000)
    go(s, 61)
    at(s, 40)
    assert go(s, 5) == ["gearup"]


def test_gear_that_is_down_or_missing_is_no_news(s):
    go(s, 70)
    s.v.flight.state.gear = DOWN
    at(s, 40)
    assert go(s, 5) == []
    s.v.flight.state.ClearField("gear")
    at(s, 3000)
    go(s, 70)
    at(s, 40)
    assert go(s, 5) == []


def test_flying_with_a_door_open(s):
    s.v.doors.open_state = s.v.doors.DOOR_OPEN_STATE_OPENED
    s.v.flight.instruments.speed = 2
    assert go(s, 20) == []  # hovering with the ramp down
    s.v.flight.instruments.speed = 40
    assert go(s, 60) == ["doorsopen"]


@pytest.mark.parametrize(("place", "said"), [("Pyro3", ["unlocked"]), ("RR_P3_L1", [])])
def test_leaving_it_unlocked_in_the_wild(s, place, said):
    for n in ("PyroSolarSystem", "PyroStar", place):
        s.f.actor.state.location.hierarchy.add(id=n, display_name=n)
    s.v.flight.state.is_landed = True
    s.v.doors.lock_state = s.v.doors.DOOR_LOCK_STATE_UNLOCKED
    go(s, 5)
    s.leave()
    s.f.actor.state.locomotion = t.ACTOR_LOCOMOTION_STATE_ON_FOOT
    assert go(s, 15) == []
    assert go(s, 15) == said


def test_trouble_waits_out_start_up_and_quantum_travel(s):
    a = s.v.annunciators
    a.thr = a.cool = a.ANNUNCIATOR_STATE_MAJOR_ON
    assert go(s, 8) == []
    a.thr = a.cool = a.ANNUNCIATOR_STATE_NOMINAL
    go(s, 5)
    s.v.quantum_travel.state = t.QUANTUM_TRAVEL_STATE_ALIGNING
    a.thr = a.ANNUNCIATOR_STATE_MAJOR_ON
    assert go(s, 30) == []
    a.thr = a.ANNUNCIATOR_STATE_NOMINAL
    s.v.quantum_travel.state = t.QUANTUM_TRAVEL_STATE_IDLE
    go(s, 10)
    a.thr = a.ANNUNCIATOR_STATE_MAJOR_FLASHING
    assert go(s, 30) == ["thrustertrouble"]


def test_countermeasures_low_then_gone(s):
    pod = s.f.weapons.countermeasures.add(type=1, amount=0)
    go(s, 0.5)  # the game counts them up as you sit down
    pod.amount = 48
    assert go(s, 5) == []
    pod.amount = 12
    assert go(s, 5) == ["decoyslow"]
    pod.amount = 11
    assert go(s, 5) == []
    pod.amount = 0
    assert go(s, 5) == ["decoysout"]
    pod.amount = 48
    assert go(s, 5) == []


def test_contract_progress_and_time():
    from dudecmd.telemetry.callouts import Callouts

    c = t.ContractDetails(contract_id="a", title="Haul", objectives_total=3)
    f, calls, got = Flight(), Callouts(), []

    def look(now):
        got.extend(x.clip for x in calls.update(f.f, now, wall=now, contract=c))
        got[:] = [x for x in got if x.startswith(("objective", "contract"))]

    look(1000)
    c.objectives_completed = 1
    look(1001)
    assert got == ["objectivedone"]
    c.ends_at_unix_ms = (1002 + 601) * 1000
    look(1002)
    look(1004)
    assert got == ["objectivedone", "contractten"]
    c.contract_id, c.objectives_completed = "b", 2  # another contract: no news
    look(1005)
    assert got == ["objectivedone", "contractten"]


def test_status_report_names_only_what_is_wrong(s):
    assert status.text(status.report(s.f)) == status.GOOD_TEXT
    assert status.clips(status.report(s.f)) == [("statusgood",)]
    s.v.health, s.v.shields.level = 0.72, 0.0
    s.v.flight.instruments.hydrogen_fuel = 0.18
    found = status.report(s.f)
    assert status.text(found) == "Shields: Down\nHull: Damaged (72%)\nHydrogen: Low (18%)"
    assert status.clips(found)[0] == ("partshields", "isdown")
    s.v.master_mode.mode = t.VEHICLE_MASTER_MODE_NAVIGATION
    s.v.power.shield_generators = False
    assert "Shields" not in status.text(status.report(s.f))  # always off in NAV
    s.v.power.powerplants = False
    assert "Power plant: Offline" in status.text(status.report(s.f))
    assert status.text(status.report(None)) == status.NO_GAME
    assert status.clips(None) == []


def test_a_long_report_stops_at_the_worst_few():
    many = [status.Problem(p, "isoffline") for p in list(status.PARTS)[:9]]
    lines = status.text(many).split("\n")
    assert len(lines) == status.MOST + 1 and lines[-1] == "And 3 more"
    assert len(status.clips(many)) == status.MOST


def test_the_report_is_one_clip_and_skips_what_the_voice_cannot_say():
    class Pack:
        clips = {c: [Path(f"{c}.ogg")] for c in ("partshields", "isdown", "parthull")}

        def pick_from(self, *clips):
            return Path(f"{clips[0]}.ogg")

        def caption(self, _path, clip):
            return {"partshields": "Shields:", "isdown": "Down."}.get(clip, clip)

    p = FeedbackPlayer.__new__(FeedbackPlayer)
    p.settings = type("S", (), {"pack": Pack()})()
    p.on_played, played = [].append, []
    texts = []
    p.on_played = texts.append
    p._load = lambda _p: Clip(np.ones(1000, dtype=np.float32), 1000)
    p._play_clip = lambda clip, name, **_k: played.append(clip)
    assert p.say_together([("partshields", "isdown"), ("parthull", "isdamaged")])
    assert texts == ["Shields: Down."] and len(played) == 1
    assert len(played[0].samples) == 2080
    assert not p.say_together([("parthull", "isdamaged")])


def test_the_report_waits_for_its_turn_and_not_for_long():
    class P:
        quiet, said = -1.0, []

        def quiet_for(self, _now):
            return self.quiet

        def say_together(self, groups):
            self.said.append(groups)

    p = P()
    sp = Speaker(p)
    sp.add_report([("statusgood",)], 10.0)
    sp.tick(10.5)
    assert p.said == []
    p.quiet = 1.0
    sp.tick(11.0)
    sp.tick(11.5)
    assert p.said == [[("statusgood",)]]
    sp.add_report([("statusgood",)], 20.0)
    sp.tick(30.0)
    assert len(p.said) == 1


def _log(s, log, now, seconds):
    for _ in range(round(seconds / 0.25)):
        now += 0.25
        log.update(s.f, now, now)
    return now


def test_flight_log_keeps_a_session(s, tmp_path):
    log = flightlog.FlightLog(tmp_path)
    a, i = s.f.actor.state, s.v.flight.instruments
    a.player_name, s.v.name = "Somebody", "Perseus"
    for n in ("Pyro System", "Pyro", "Bloom"):
        a.location.hierarchy.add(id=n, display_name=n)
    a.uec_balance = 0  # not sent yet
    now = _log(s, log, 1_800_000_000.0, 5)
    a.uec_balance = 1000
    now = _log(s, log, now, 5)
    a.uec_balance = 1500
    now = _log(s, log, now, 5)
    a.uec_balance = 1200
    i.speed = 300
    now = _log(s, log, now, 5)
    s.v.flight.state.is_landed = True
    now = _log(s, log, now, 1)
    s.leave()
    now = _log(s, log, now, 5)  # straight out of the seat still counts as a landing
    s.f.actor.vitals.health.current = 0
    now = _log(s, log, now, 5)
    log.save()
    d = flightlog.sessions(tmp_path)[0]
    tot = d["totals"]
    assert (tot["earned"], tot["spent"], d["balance"]) == (500, 300, 1200)
    assert (tot["landings"], tot["deaths"], tot["top_speed"]) == (1, 1, 300)
    assert d["ships"]["Perseus"]["landings"] == 1
    assert {"kind": "landed", "ship": "Perseus", "place": "Bloom"}.items() <= next(
        e for e in d["events"] if e["kind"] == "landed"
    ).items()
    assert "Somebody" not in next(tmp_path.glob("*.json")).read_text("utf-8")

    log.close()  # NOVA restarts soon after: the same session
    again = flightlog.FlightLog(tmp_path)
    s.f.actor.vitals.health.current = 100
    now = _log(s, again, now + 60, 5)
    again.close()
    assert len(flightlog.sessions(tmp_path)) == 1
    later = flightlog.FlightLog(tmp_path)
    _log(s, later, now + 3600, 5)
    later.close()
    assert len(flightlog.sessions(tmp_path)) == 2
    assert flightlog.sessions(tmp_path)[0]["totals"]["deaths"] == 0


def test_contract_time_calls_start_off():
    """Contracts don't run out in the game yet, so only objectives speak up on their own."""
    from dudecmd.telemetry.callouts import said_as

    assert said_as("objectivedone", {}, {}) == "objectivedone"
    for clip in ("contractten", "contracttwo"):
        assert said_as(clip, {}, {}) is None
        assert said_as(clip, {}, {clip: True}) == clip


@pytest.mark.parametrize(
    ("asked", "clip", "said"),
    [
        ("v_deploy_landing_system", "gearup", False),
        ("v_toggle_landing_system", "gearup", False),
        ("v_open_all_doors", "doorsopen", False),
        ("v_toggle_all_portlocks", "unlocked", False),
        ("v_open_all_doors", "gearup", True),  # about something else
        ("v_deploy_landing_system", "pullup", True),  # danger always speaks
    ],
)
def test_a_voice_command_gets_one_reply(asked, clip, said):
    import time

    from dudecmd.feedback.player import ASKED_S, FeedbackSettings
    from dudecmd.telemetry.callouts import Callout

    p = FeedbackPlayer(FeedbackSettings(pack=None, silent=True))
    heard = []
    p.has = lambda _clip: True
    p.callout = lambda c, **_kw: heard.append(c)
    sp, now = Speaker(p), time.monotonic()
    p.answered({asked})
    sp.add([Callout(clip)], {}, now)
    sp.tick(now + 0.1)
    assert heard == ([clip] if said else [])
    later = now + ASKED_S + 1  # it isn't quiet for good
    sp.add([Callout(clip)], {}, later)
    sp.tick(later + 0.1)
    assert heard[-1:] == [clip]
