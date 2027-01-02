"""Callouts: what the voice says about the game on its own, and the Macro Pad's live keys."""

from __future__ import annotations

import csv
import json
import subprocess
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_streamdeck import _node
from test_ui import index, qapp, service  # noqa: F401

from dudecmd.feedback.speaker import Speaker
from dudecmd.store.config import DEFAULTS
from dudecmd.streamdeck import link, plugin
from dudecmd.telemetry import gauges
from dudecmd.telemetry.callouts import (
    KINDS,
    MOMENTS,
    NOTICES,
    TIMINGS,
    Callout,
    Callouts,
    said_as,
    time_of_day,
)
from dudecmd.telemetry.schema import api_pb2
from dudecmd.telemetry.schema import types_pb2 as t

WALL = datetime(2026, 12, 28, 19, 0).timestamp()
ROOT = Path(__file__).resolve().parents[1]


from dudecmd.telemetry.status import STATUS_CLIPS  # noqa: E402


class Flight:
    """A made-up session: change the frame, let time pass, and see what's said."""

    def __init__(self, aboard=True):
        self.c = Callouts()
        self.now = 1000.0
        self.said = []
        self.respawns = 0
        self.helmet = None
        self.hangar = False
        self.times = {}
        f = self.f = api_pb2.TelemetryStreamResponse()
        f.game.state = t.GAME_STATE_IN_GAME
        v = f.actor.vitals
        for g, most in ((v.health, 100), (v.oxygen, 1), (v.hunger, 100), (v.thirst, 100)):
            g.current = g.max = most
        self.law("UEE")
        if aboard:
            self.board()

    def law(self, name, stat=0):
        j = self.f.actor.state.location.jurisdiction
        j.id = j.display_name = name
        self.f.actor.state.crime_stat = stat

    def board(self, name="SHIP_A"):
        v = self.v = self.f.vehicle.state
        v.class_name, v.type = name, t.VEHICLE_TYPE_SPACESHIP
        v.flight.state.is_landed = True
        v.flight.instruments.hydrogen_fuel = v.flight.instruments.quantum_fuel = 1.0
        v.power.shield_generators = True
        v.shields.level = v.health = 1.0
        v.annunciators.shld = v.annunciators.misl = v.annunciators.ANNUNCIATOR_STATE_NOMINAL
        v.master_mode.mode = t.VEHICLE_MASTER_MODE_SCM
        v.quantum_travel.state = t.QUANTUM_TRAVEL_STATE_IDLE

    def leave(self):
        self.f.ClearField("vehicle")

    def go(self, seconds=1.0, each=None):
        """Let time pass; returns the clips said meanwhile."""
        got = []
        for _ in range(round(seconds / 0.25)):
            self.now += 0.25
            if each:
                each()
            got += [
                c.clip
                for c in self.c.update(
                    self.f,
                    self.now,
                    respawns=self.respawns,
                    helmet=self.helmet,
                    hangar=self.hangar,
                    times=self.times,
                    wall=WALL + self.now,
                )
            ]
        return got


def flying():
    s = Flight()
    s.v.flight.state.is_landed = False
    assert s.go(15) == ["evening"]
    return s


def _travel(s, seconds, stop_at=0.0):
    q = s.v.quantum_travel
    q.state = t.QUANTUM_TRAVEL_STATE_TRAVELING
    q.eta_seconds = seconds

    def tick():
        q.eta_seconds = max(0.0, q.eta_seconds - 0.25)

    got = s.go(seconds - stop_at, tick)
    q.state = t.QUANTUM_TRAVEL_STATE_COOLDOWN
    q.ClearField("eta_seconds")
    return got + s.go(2)


def _heard(clips, notices=None):
    said = [said_as(c, {}, notices or {}) for c in clips]
    return [c for c in said if c]


def test_a_quantum_trip_gets_its_length_and_its_arrival():
    s = flying()
    assert _travel(s, 12) == _travel(s, 89) == []  # under 90 seconds: silent
    for seconds, clip in (
        (90, "qtundertwo"),
        (125, "qtabouttwo"),
        (160, "qtunderthree"),
        (185, "qtaboutthree"),
        (211, "qtunderfour"),
        (240, "qtaboutfour"),
        (280, "qtunderfive"),
        (299, "qtaboutfive"),
        (340, "qtundersix"),
        (352, "qtaboutsix"),
        (425, "qtaboutseven"),
        (900, "qtaboutfifteen"),
    ):
        assert _heard(_travel(s, seconds)) == [clip, "arrived"], seconds
    assert _heard(_travel(s, 1000)) == ["arrived"]  # longer than any line says
    assert _heard(_travel(s, 160, stop_at=70)) == ["qtunderthree"]  # pulled out: no arrival


def test_a_trip_length_is_never_far_off():
    from dudecmd.telemetry.callouts import QT_LEAVING, QT_SHORTEST_S

    names = "one two three four five six seven eight nine ten eleven twelve thirteen".split()
    minutes = {n: 60 * m for m, n in enumerate([*names, "fourteen", "fifteen"], 1)}
    start = QT_SHORTEST_S
    for end, clip in QT_LEAVING:
        if clip.startswith("qtabout"):
            said = minutes[clip.removeprefix("qtabout")]
            assert said - 30 <= start and end <= said + 30, clip
        else:  # "less than": true, and close
            said = minutes[clip.removeprefix("qtunder")]
            assert said - 35 <= start and end < said, clip
        start = end


def test_quantum_timings_are_the_players():
    s = flying()
    s.times = {"trip": 0}
    assert _travel(s, 12) == ["arrived"]  # too short to say how long
    assert _travel(s, 70) == ["qtaboutone", "arrived"]
    s.times = {"trip": 300}
    assert _travel(s, 250) == []
    assert _heard(_travel(s, 305)) == ["qtaboutfive", "arrived"]
    s.times = {"quantum": 600}
    assert _travel(s, 100) == []  # both were said less than 10 minutes ago
    s.go(600)
    assert _heard(_travel(s, 100)) == ["qtundertwo", "arrived"]
    # The countdown is there for whoever wants it.
    s.times = {}
    on = {"qtone": True, "qtthree": True}
    assert _heard(_travel(s, 205), on) == ["qtaboutthree", "qtone", "arrived"]
    assert _heard(_travel(s, 260), on) == ["qtaboutfour", "qtthree", "qtone", "arrived"]


def test_a_landing_is_said_once_even_if_it_bounces():
    s = Flight()
    assert s.go(10) == ["evening"]  # sitting down in a landed ship isn't landing
    s.v.flight.state.is_landed = False
    assert s.go(12) == []
    for down, secs in ((True, 2), (False, 1), (True, 2.5)):
        s.v.flight.state.is_landed = down
        assert s.go(secs) == []
    assert s.go(5) == ["landed"]
    s.v.flight.state.is_landed = False  # a hop along the pad
    s.go(4)
    s.v.flight.state.is_landed = True
    assert s.go(6) == []


def test_two_landings_close_together_get_one_line():
    s = flying()

    def hop(air, ground):
        s.v.flight.state.is_landed = False
        got = s.go(air)
        s.v.flight.state.is_landed = True
        return got + s.go(ground)

    assert hop(12, 5) == ["landed"]
    assert hop(12, 5) == hop(12, 45) == []  # 74 seconds after the last one
    assert hop(12, 5) == ["landed"]
    s.times = {"landed": 10}
    assert hop(12, 5) == ["landed"]


def test_every_notification_has_its_own_switch():
    kinds = {k for k, *_ in KINDS}
    assert {n.kind for n in NOTICES} == kinds and {x.kind for x in TIMINGS} <= kinds
    for clip, (kind, _u) in MOMENTS.items():
        mine = [n for n in NOTICES if clip in n.clips]
        if clip == "needboth":
            continue
        assert len(mine) == 1 and mine[0].kind == kind, clip
        assert said_as(clip, {}, {mine[0].key: True}) == clip
        assert said_as(clip, {kind: False}, {mine[0].key: True}) is None
        if not clip.startswith("need"):
            assert said_as(clip, {}, {mine[0].key: False}) is None
    # Needing both is said as whichever is on, then as a landing.
    assert said_as("needboth", {}, {}) == "needboth"
    assert said_as("needboth", {}, {"needfuel": False}) == "needrepair"
    off = {"needfuel": False, "needrepair": False}
    assert said_as("needboth", {}, off) == "landedport"
    assert said_as("needboth", {}, {**off, "landedport": False}) is None
    p = Player()
    sp = Speaker(p)
    sp.add([Callout("hullhit"), Callout("shielddown")], {}, 10.0, notices={"shielddown": False})
    for i in range(20):
        sp.tick(10.0 + i)
    assert p.said == ["hullhit"]


def test_shields_draining_for_nav_is_not_an_attack():
    s = flying()
    s.v.annunciators.shld = s.v.annunciators.ANNUNCIATOR_STATE_OFF

    def drain():
        s.v.shields.level = max(0.0, s.v.shields.level - 0.07)

    assert s.go(8, drain) == []
    s.v.annunciators.shld = s.v.annunciators.ANNUNCIATOR_STATE_NOMINAL
    s.v.master_mode.mode = t.VEHICLE_MASTER_MODE_NAVIGATION
    s.v.shields.level = 1.0
    assert s.go(8, drain) == []


def test_shields_speak_at_the_first_hit_and_when_they_fall():
    s = flying()
    s.v.shields.level = 0.9
    assert s.go(1) == ["shieldhit"]
    s.v.shields.level = 0.6
    assert s.go(5) == []  # the same fight
    s.v.shields.level = 0.0
    assert s.go(2) == ["shielddown"]
    s.v.shields.level = 0.3
    s.go(1)
    s.v.shields.level = 0.0
    assert s.go(2) == []  # barely back up
    s.v.shields.level = 1.0
    s.go(40)
    s.v.shields.level = 0.9
    assert s.go(1) == ["shieldhit"]  # a new fight


def test_hull_damage_speaks_at_each_quarter():
    s = flying()
    said = []
    for level in (0.95, 0.9, 0.7, 0.45, 0.2, 0.15):
        s.v.health = level
        said += s.go(2)
    assert said == ["hullhit", "hullthreequarters", "hullhalf", "hullquarter"]
    s.v.health = 1.0  # repaired
    s.go(60)
    s.v.health = 0.7
    assert s.go(1) == ["hullthreequarters"]
    s.leave()
    s.go(5)
    s.board("SHIP_B")
    s.v.health = 0.4  # already damaged when you sat down
    assert s.go(5) == []


def test_a_missile_repeats_while_its_light_is_on():
    s = flying()
    a = s.v.annunciators
    a.misl = a.ANNUNCIATOR_STATE_MAJOR_FLASHING
    assert s.go(5) == ["missile"]
    assert s.go(2) == ["missile"]
    a.misl = a.ANNUNCIATOR_STATE_NOMINAL
    assert s.go(10) == []


def test_a_missile_lock_is_not_a_missile():
    s = flying()
    a = s.v.annunciators
    for light in ("MINOR_ON", "MINOR_FLASHING"):
        a.misl = getattr(a, f"ANNUNCIATOR_STATE_{light}")
        assert s.go(10) == []
    a.misl = a.ANNUNCIATOR_STATE_MAJOR_ON  # steady: only locked on
    assert s.go(20) == ["missilelock"]
    a.misl = a.ANNUNCIATOR_STATE_MAJOR_FLASHING  # now one is in the air
    assert s.go(3) == ["missile"]
    a.misl = a.ANNUNCIATOR_STATE_MAJOR_ON  # it missed, and they still have the lock
    assert s.go(20) == []


def test_a_brief_missile_lock_is_not_said():
    s = flying()
    a = s.v.annunciators
    a.misl = a.ANNUNCIATOR_STATE_MAJOR_ON
    assert s.go(0.5) == []
    a.misl = a.ANNUNCIATOR_STATE_NOMINAL
    assert s.go(10) == []
    a.misl = a.ANNUNCIATOR_STATE_MAJOR_ON
    assert s.go(2) == ["missilelock"]


def test_being_targeted_is_said_once_a_fight():
    s = flying()
    a = s.v.annunciators
    a.radr = a.ANNUNCIATOR_STATE_MINOR_ON  # the radar itself, seen as shields came up
    assert s.go(10) == []
    for n in range(3):  # they lose you and find you again
        a.radr = a.ANNUNCIATOR_STATE_MAJOR_ON
        got = s.go(20)
        assert got == (["targeted"] if n == 0 else [])
        a.radr = a.ANNUNCIATOR_STATE_NOMINAL
        assert s.go(10) == []
    s.go(30)
    a.radr = a.ANNUNCIATOR_STATE_MAJOR_ON
    assert s.go(3) == ["targeted"]


def test_a_missile_lock_says_enough_about_being_targeted():
    s = flying()
    a = s.v.annunciators
    a.radr = a.misl = a.ANNUNCIATOR_STATE_MAJOR_ON
    assert s.go(20) == ["missilelock"]


def test_a_missile_drops_a_lock_still_waiting():
    from dudecmd.feedback.speaker import Speaker

    sp = Speaker(SimpleNamespace(has=lambda clip: True))
    sp.add([Callout("targeted"), Callout("missilelock")], {}, 0.0)
    assert [c.clip for _t, c in sp.waiting] == ["missilelock"]
    sp.add([Callout("missile")], {}, 0.1)
    assert [c.clip for _t, c in sp.waiting] == ["missile"]


def test_fuel_waits_for_power_and_warns_twice():
    s = Flight()
    i = s.v.flight.instruments
    i.hydrogen_fuel = i.quantum_fuel = 0.0  # a cold ship reads zero
    assert s.go(12) == ["evening"]
    i.hydrogen_fuel, i.quantum_fuel = 0.24, 0.8
    assert s.go(5) == ["fuellow"]
    i.hydrogen_fuel = 0.26
    s.go(5)
    i.hydrogen_fuel = 0.24
    assert s.go(5) == []  # hovering at the mark
    i.hydrogen_fuel, i.quantum_fuel = 0.09, 0.08  # straight past 25%
    assert s.go(5) == ["fuelcritical", "qfuelcritical"]
    i.hydrogen_fuel = 1.0  # refueled
    s.go(2)
    i.hydrogen_fuel = 0.2
    assert s.go(5) == ["fuellow"]


def test_food_and_water():
    s = Flight(aboard=False)
    s.f.actor.vitals.hunger.current = 25
    s.f.actor.vitals.thirst.current = 9
    assert sorted(s.go(5)) == ["foodlow", "watercritical"]
    assert s.go(60) == []


def test_oxygen_repeats_while_it_falls_and_stops_once_it_steadies():
    s = Flight(aboard=False)
    o = s.f.actor.vitals.oxygen
    assert s.go(5) == []

    def fall():
        o.current = max(0.0, o.current - 0.0125)  # 5% a second

    got = s.go(10, fall)
    assert got[0] == "oxygen" and got[1:] == ["oxygenfalling"] * 2
    level = o.current
    assert s.go(1.25) == [] and s.go(0.5) == ["oxygenstable"]
    assert s.go(20) == []  # helmet on: it never climbs back, it stops
    assert o.current == level
    assert s.go(60) == []
    assert s.go(3, fall)[0] == "oxygen"  # off again
    assert "oxygencritical" in s.go(8, fall)
    s.f.actor.vitals.health.current = 0  # died: no "stable"
    assert s.go(20) == []


def test_oxygen_that_ticks_down_slowly_still_counts_as_falling():
    s = Flight(aboard=False)
    o = s.f.actor.vitals.oxygen
    ticks = []

    def fall():
        ticks.append(1)
        if len(ticks) % 4 == 0:  # once a second
            o.current -= 0.02

    got = s.go(20, fall)
    assert got[0] == "oxygen" and "oxygenstable" not in got and len(got) >= 4


@pytest.mark.parametrize(
    ("hour", "clip"),
    [(4, "night"), (5, "morning"), (12, "afternoon"), (17, "evening"), (22, "night")],
)
def test_time_of_day(hour, clip):
    assert time_of_day(datetime(2026, 12, 28, hour)) == clip


def test_places_are_known_by_name_and_not_by_armistice():
    from dudecmd.telemetry.callouts import PORT, WILD, kind_of_place

    def kind(*ids, armistice=False):
        loc = t.ActorLocation(armistice_zone=armistice)
        for i in ids:
            loc.hierarchy.add(id=i, display_name=i)
        return kind_of_place(loc)

    assert kind("PyroSolarSystem", "PyroStar", "RR_P2_L4") == PORT  # no armistice on its pads
    for city in ("Area18", "Area 18", "New Babbage", "Orison", "Lorville", "Levski", "GrimHEX"):
        assert kind("StantonSolarSystem", "StantonStar", "Stanton1", city) == PORT
    assert kind("StantonSolarSystem", "StantonStar", "Stanton2", "Stanton2b") == WILD
    assert kind("NyxSolarSystem", "NyxStar", "Nyx1", armistice=True) == WILD
    assert kind("StantonSolarSystem", "StantonStar", "Stanton1", "SomeOutpost") == ""
    assert kind("PyroSolarSystem") == kind() == ""


def test_landing_and_coming_back_depend_on_the_place():
    def at(s, *ids):
        del s.f.actor.state.location.hierarchy[:]
        for i in ids:
            s.f.actor.state.location.hierarchy.add(id=i, display_name=i)

    def land(s):
        s.v.flight.state.is_landed = False
        s.go(12)
        s.v.flight.state.is_landed = True
        return s.go(5)

    def back(s, minutes=16):
        s.leave()
        s.go(minutes * 60)
        s.board()
        return s.go(5)

    station, moon = ("PyroStar", "RR_P2_L4"), ("Stanton2", "Stanton2b")
    s = Flight()
    s.go(5)
    at(s, *station)
    assert land(s) == ["landedport"] and back(s) == ["backport"]
    assert back(s, 10) == []  # the same fifteen minutes as before
    at(s, *moon)
    assert land(s) == ["landedwild"] and back(s) == ["backwild"]
    s.leave()  # got out on the moon, and back in at the station: neither
    s.go(16 * 60)
    at(s, *station)
    s.board()
    assert s.go(5) == ["welcomeback"]
    s.law("UEE", 2)
    s.go(5)
    assert land(s) == ["landed"]  # wanted: nobody's freshening up


def _place(s, *ids):
    del s.f.actor.state.location.hierarchy[:]
    for i in ids:
        s.f.actor.state.location.hierarchy.add(id=i, display_name=i)


@pytest.mark.parametrize(
    "hull, hydrogen, quantum, clip",
    [
        (1.0, 1.0, 1.0, "landedport"),
        (0.97, 0.5, 0.5, "landedport"),
        (0.9, 1.0, 1.0, "needrepair"),
        (1.0, 0.49, 1.0, "needfuel"),
        (1.0, 1.0, 0.4, "needfuel"),
        (0.6, 0.4, 1.0, "needboth"),
    ],
)
def test_a_port_is_the_place_to_repair_and_refuel(hull, hydrogen, quantum, clip):
    s = Flight()
    _place(s, "PyroStar", "RR_P2_L4")
    s.v.health = hull
    i = s.v.flight.instruments
    i.hydrogen_fuel, i.quantum_fuel = hydrogen, quantum
    s.go(5)
    s.v.flight.state.is_landed = False
    s.go(12)
    s.v.flight.state.is_landed = True
    s.go(1)
    i.hydrogen_fuel = i.quantum_fuel = 0  # switched off straight away: not an empty tank
    assert s.go(5) == [clip]


@pytest.mark.parametrize("town", ["Lorville", "Levski", "GrimHEX", "Orison"])
@pytest.mark.parametrize("stat, clip", [(0, "landedport"), (1, "landed")])
def test_a_town_is_safe_once_landed_and_not_wanted(town, stat, clip):
    s = Flight()
    _place(s, "Stanton1", town)
    s.law("UEE", stat)
    s.go(5)
    s.v.flight.state.is_landed = False
    assert s.go(12) == []
    s.v.flight.state.is_landed = True
    assert s.go(5) == [clip]


def test_no_repairs_are_offered_out_in_the_wild():
    s = Flight()
    _place(s, "Stanton2", "Stanton2b")
    s.v.health = 0.6
    s.v.flight.instruments.hydrogen_fuel = 0.4
    s.go(5)
    s.v.flight.state.is_landed = False
    s.go(12)
    s.v.flight.state.is_landed = True
    assert s.go(5) == ["landedwild"]


def test_extreme_conditions_are_said_on_foot_and_not_again_for_a_while():
    s = Flight(aboard=False)
    a = s.f.actor
    a.state.locomotion = t.ACTOR_LOCOMOTION_STATE_ON_FOOT
    a.vitals.pressure, a.environment.external_temperature = 1.0, 21.0
    assert s.go(5) == []
    a.environment.external_temperature = 85.0
    assert s.go(2) == [] and s.go(3) == ["toohot"]
    a.environment.external_temperature = 21.0
    s.go(60)
    a.environment.external_temperature = 85.0
    assert s.go(10) == []
    a.environment.external_temperature = -90.0
    assert s.go(5) == ["toocold"]
    s.go(16 * 60)
    a.vitals.pressure, a.environment.external_temperature = 0.0, -273.15  # space, or loading
    assert s.go(10) == []
    a.environment.ambient_radiation_rate = 5.0
    assert s.go(5) == ["radiation"]
    s = Flight()
    s.f.actor.vitals.pressure, s.f.actor.environment.external_temperature = 1.0, 85.0
    assert s.go(10) == ["evening"]  # in the seat


def test_docked_is_a_ship_holding_still():
    s = Flight()
    speed = s.v.flight.instruments
    _place(s, "PyroStar", "RR_P2_L4")
    s.go(1)
    assert not s.c.docked
    s.go(4)
    assert s.c.docked  # parked at a station
    _place(s, "Stanton2", "Stanton2b")
    s.go(1)
    assert not s.c.docked  # landed on a moon
    s.v.flight.state.is_landed = False
    speed.speed = 80
    s.go(5)
    assert not s.c.docked
    speed.speed = 0.1
    s.go(5)
    assert s.c.docked
    s.v.quantum_travel.state = t.QUANTUM_TRAVEL_STATE_TRAVELING
    s.go(1)
    assert not s.c.docked
    s.leave()
    s.go(1)
    assert not s.c.docked


def test_undock_has_its_own_answer_only_while_docked():
    from types import SimpleNamespace

    from dudecmd.feedback.packs import VoicePack
    from dudecmd.feedback.player import FeedbackPlayer, FeedbackSettings
    from dudecmd.pipeline import VoicePipeline
    from dudecmd.telemetry.callouts import GUIDE_VOICE

    said = []

    def ask(phrase, *, docked=True, voice=GUIDE_VOICE, recorded=True, on=True, reply=None):
        clips = {"undock": [Path("undock.ogg")]} if recorded else {}
        p = FeedbackPlayer(FeedbackSettings(VoicePack(Path("."), voice, clips=clips)))
        p.settings.confirmed_on, p.docked = on, docked
        p.callout = said.append
        p.acknowledge = lambda r=None: said.append(r or "confirmed")
        said.clear()
        decision = SimpleNamespace(
            match=SimpleNamespace(phrase=phrase),
            sequence=None,
            command=SimpleNamespace(reply=reply),
            action=None,
            then=[],
        )
        VoicePipeline._acknowledge(SimpleNamespace(feedback=p), decision)
        return list(said)

    assert ask("undock") == ask("Un-dock the ship") == ["undock"]
    assert ask("request docking") == ["confirmed"]  # the same key, but not what was asked
    assert ask("undock", docked=False) == ["confirmed"]
    assert ask("undock", voice="Someone Else") == ["undock"]  # any voice with a line for it
    assert ask("undock", recorded=False) == ["confirmed"]
    assert ask("undock", on=False) == ["confirmed"]  # which stays quiet by itself
    assert ask("undock", reply="silent") == ["silent"]  # your own choice comes first


def test_place_lines_mix_with_the_ordinary_ones():
    from dudecmd.feedback.packs import VoicePack
    from dudecmd.feedback.player import FeedbackPlayer, FeedbackSettings
    from dudecmd.telemetry.callouts import ALSO, GUIDE_VOICE, lines_for

    a, b, c = Path("landed.ogg"), Path("landedwild.ogg"), Path("landedwild_2.ogg")
    pack = VoicePack(Path("."), GUIDE_VOICE, clips={"landed": [a], "landedwild": [b, c]})
    p = FeedbackPlayer(FeedbackSettings(pack))
    assert p.has("landedwild") and p.has("landedport")  # not recorded yet: the ordinary line
    assert pack.pick_from("landedport", ALSO["landedport"]) == a
    heard = [pack.pick_from("landedwild", "landed") for _ in range(60)]
    assert set(heard) == {a, b, c}
    assert all(x != y for x, y in zip(heard, heard[1:], strict=False))
    pack.clips["landedport"] = [d := Path("landedport.ogg")]
    assert lines_for("needfuel", pack.clips.get) == ("landedport", "landed")
    pack.clips["needfuel"] = [d]
    assert lines_for("needfuel", pack.clips.get) == ("needfuel",)  # not mixed with the rest
    assert all(also in MOMENTS and clip in MOMENTS for clip, also in ALSO.items())


def test_greetings_leave_you_alone_for_fifteen_minutes():
    s = Flight()
    assert s.go(5) == ["evening"]
    s.leave()
    s.go(14 * 60)
    s.board()
    assert s.go(5) == []
    s.leave()
    s.go(16 * 60)
    s.board()
    assert s.go(5) == ["welcomeback"]
    s.go(30 * 60)  # a long sit counts from when you got up
    s.leave()
    s.go(60)
    s.board()
    assert s.go(5) == []
    s.leave()
    s.go(5 * 3600)
    s.board()
    assert s.go(5)[0] in ("night", "morning")  # another part of the day


def test_dying_and_waking_up():
    s = Flight(aboard=False)
    s.go(2)
    s.f.actor.vitals.health.current = 0
    assert s.go(5) == []
    s.f.actor.vitals.health.current = 100
    s.respawns = 1  # the game's own event, for the same death
    assert s.go(20) == ["respawn"]
    s.respawns = 2  # dying between two looks
    assert s.go(20) == ["respawn"]


def test_crimestat_is_kept_per_jurisdiction():
    s = Flight(aboard=False)
    assert s.go(5) == []
    s.law("UEE", 1)
    assert s.go(5) == ["crimeone"]
    s.law("UEE", 3)
    assert s.go(5) == ["crimethree"]
    s.law("Ungoverned", 0)  # over the border it's gone, and back it's not news
    assert s.go(5) == []
    s.law("UEE", 3)
    assert s.go(5) == []
    s.law("UEE", 0)
    assert s.go(5) == ["crimeclear"]


def test_nothing_is_said_from_the_menu():
    s = flying()
    s.f.game.state = t.GAME_STATE_FRONT_END
    s.v.shields.level = 0.0
    s.v.health = 0.1
    assert s.go(10) == []
    assert s.c.update(None, s.now) == []


def in_seat(helmet):
    s = Flight()
    s.f.actor.state.locomotion = t.ACTOR_LOCOMOTION_STATE_SEATED
    s.f.actor.environment.breathable_atmosphere = True
    s.f.actor.vitals.pressure = 1.0
    s.f.actor.environment.external_temperature = 20
    s.helmet = helmet
    s.go(5)
    return s


def stand(s, how=t.ACTOR_LOCOMOTION_STATE_ON_FOOT):
    s.leave()
    s.f.actor.state.locomotion = how


def sit(s):
    s.board()
    s.f.actor.state.locomotion = t.ACTOR_LOCOMOTION_STATE_SEATED


def test_leaving_the_seat_without_a_helmet_is_said_every_time():
    s = in_seat(False)
    for _ in range(3):
        stand(s)
        assert s.go(20) == ["helmetoff"]
        sit(s)
        assert s.go(5) == ["helmetboard"]


def test_nothing_about_a_helmet_that_is_on_or_not_known():
    for helmet in (True, None):
        s = in_seat(helmet)
        stand(s)
        assert s.go(20) == []
        s.f.actor.environment.breathable_atmosphere = False
        assert s.go(20) == []
    s = in_seat(None)  # in your hand as you get up
    stand(s)
    s.go(3)
    s.helmet = True  # and on
    assert s.go(20) == []
    s = in_seat(None)
    stand(s)
    s.go(3)
    s.helmet = False  # known a little late
    assert s.go(20) == ["helmetoff"]
    s = in_seat(False)
    stand(s)  # just changing seats
    assert s.go(0.5) == []
    sit(s)
    assert s.go(10) == ["helmetboard"]


def test_a_bench_in_a_station_is_no_ship_seat():
    s = in_seat(False)
    stand(s)
    s.go(5)
    s.f.actor.state.locomotion = t.ACTOR_LOCOMOTION_STATE_SEATED
    s.go(5)
    s.f.actor.state.locomotion = t.ACTOR_LOCOMOTION_STATE_ON_FOOT
    assert s.go(20) == []


def test_no_helmet_where_there_is_no_air():
    s = in_seat(False)
    stand(s, t.ACTOR_LOCOMOTION_STATE_EVA)  # straight out into space
    s.f.actor.environment.breathable_atmosphere = False
    assert s.go(30) == ["helmetair"]  # one line, not both
    s.helmet = True
    assert s.go(5) == []
    s.helmet = False  # took it off out there
    assert s.go(5) == ["helmetair"]
    s.f.actor.environment.breathable_atmosphere = True
    assert s.go(20) == []
    s.f.actor.environment.breathable_atmosphere = False
    assert s.go(20) == ["helmetair"]


def test_dying_in_the_seat_says_nothing_about_a_helmet():
    s = in_seat(False)
    s.f.actor.vitals.health.current = 0
    s.go(2)
    stand(s)
    s.go(2)
    s.f.actor.vitals.health.current = 100
    assert s.go(20) == ["respawn"]


def parked_at(place, air, helmet=False):
    """In the seat of a landed ship. air: the density around it, in kg/m³."""
    s = Flight()
    s.helmet = helmet
    s.f.actor.state.location.hierarchy.add(id=place, display_name=place)
    s.f.actor.state.locomotion = t.ACTOR_LOCOMOTION_STATE_SEATED
    s.f.actor.environment.breathable_atmosphere = True  # in the cockpit
    s.v.flight.instruments.atmospheric_density = air
    s.go(5)
    return s


def test_leaving_the_seat_in_a_hangar_says_nothing_about_a_helmet():
    s = parked_at("RR_P2_L4", 1.2)  # Checkmate, as recorded there
    stand(s)
    assert s.go(20) == []
    s.f.actor.environment.breathable_atmosphere = False  # but no air is still no air
    assert s.go(5) == ["helmetair"]
    s = parked_at("RR_P2_L4", 0.01)  # an open pad: nothing to breathe past the door
    stand(s)
    assert s.go(20) == ["helmetoff"]
    for place in ("Pyro5_Outpost", "Nyx1"):  # air, but no hangar
        s = parked_at(place, 1.2)
        stand(s)
        assert "helmetoff" in s.go(20)
    s = parked_at("RR_P2_L4", 1.2)
    s.v.flight.state.is_landed = False  # up and flying, still inside
    s.go(5)
    stand(s)
    assert "helmetoff" in s.go(20)


def test_boarding_without_a_helmet_is_said_after_the_greeting():
    s = Flight()
    s.helmet = False
    assert s.go(5) == ["evening", "helmetboard"]
    s.leave()
    s.go(5)
    s.board()  # straight back in
    assert s.go(20) == ["helmetboard"]
    s.leave()
    s.go(60)
    s.board()  # too soon for a greeting, not for this
    assert s.go(20) == ["helmetboard"]
    s.leave()
    s.go(60)
    s.board()
    s.v.flight.state.is_landed = False  # back to the controls in flight
    assert s.go(20) == ["helmetboard"]
    s.f.game.state = t.GAME_STATE_LOADING  # a gap in the reports, still in the seat
    s.go(5)
    s.f.game.state = t.GAME_STATE_IN_GAME
    assert s.go(20) == []
    s.leave()
    s.go(5)
    s.board()
    s.v.flight.state.is_landed = False
    s.go(1)
    s.f.game.state = t.GAME_STATE_LOADING  # a gap before it was said
    s.go(1)
    s.f.game.state = t.GAME_STATE_IN_GAME
    assert s.go(20) == ["helmetboard"]
    for helmet in (True, None):
        s = Flight()
        s.helmet = helmet
        assert s.go(20) == ["evening"]
    s = Flight()
    s.helmet = None
    assert s.go(4) == ["evening"]
    s.helmet = False  # known a little late
    assert s.go(5) == ["helmetboard"]


def test_the_helmet_reminder_follows_the_greeting_and_gives_up_once_its_on():
    p = Player()
    s = Speaker(p)
    p.ends = 9.0  # something just played, so the greeting has to wait
    s.add([Callout("evening"), Callout("helmetboard")], {}, 10.0)
    s.tick(10.0, helmet=False)
    assert p.said == []
    s.tick(15.5, helmet=False)
    assert p.said == ["evening"]
    p.ends = 18.0
    s.tick(17.0, helmet=False)
    assert p.said == ["evening"]
    s.tick(18.5, helmet=False)
    assert p.said == ["evening", "helmetboard"]
    s = Speaker(p := Player())
    s.add([Callout("evening"), Callout("helmetboard")], {}, 10.0)
    for now in (10.0, 11.0):
        s.tick(now, helmet=True)
    assert p.said == ["evening"]
    s = Speaker(p := Player())  # no greeting with its switch off: the reminder still comes
    s.add([Callout("evening"), Callout("helmetboard")], {"greeting": False}, 10.0)
    s.tick(10.0, helmet=False)
    assert p.said == ["helmetboard"]


def test_the_boarding_reminder_has_its_own_switch():
    from dudecmd.telemetry.callouts import said_as

    assert said_as("helmetboard", {}, {"helmetboard": False}) is None
    assert said_as("helmetboard", {}, {"helmetoff": False}) == "helmetboard"


def test_lines_that_mention_a_helmet_have_to_be_true():
    from dudecmd.feedback.packs import discover_packs
    from dudecmd.telemetry.callouts import helmet_fits

    s = in_seat(True)
    s.f.actor.vitals.oxygen.current = 0.9
    s.now += 0.25
    (c,) = s.c.update(s.f, s.now, wall=WALL + s.now, helmet=True)
    assert c.clip == "oxygen" and c.helmet is True

    voices = [p for p in discover_packs() if p.clips.get("oxygen")]
    assert len(voices) == 11

    def about(pack, clip, helmet):
        """The lines about a helmet that this moment can play."""
        fits = [
            text for f in pack.clips[clip] if helmet_fits(text := pack.caption(f, clip), helmet)
        ]
        assert fits, f"{pack.name}: {clip} has nothing to say with the helmet {helmet}"
        return [t for t in fits if "helmet" in t.lower() or "mask" in t.lower()]

    for pack in voices:
        for clip in MOMENTS:
            if MOMENTS[clip][0] == "helmet" or clip not in pack.clips:
                continue
            assert about(pack, clip, None) == [], pack.name  # not sure: not a word about it
            on = about(pack, clip, True)
            assert on in ([], ["May I take your helmet, sir?"]), pack.name
            assert "May I take your helmet, sir?" not in about(pack, clip, False)
        assert about(pack, "landedwild", False)  # off for sure: the reminder can play
        for clip in ("helmetoff", "helmetair"):
            assert all(helmet_fits(pack.caption(f, clip), False) for f in pack.clips[clip])


def test_the_helmet_warning_stands_in_for_the_first_oxygen_one():
    p = Player()
    s = Speaker(p)
    s.add([Callout("helmetair"), Callout("oxygen")], {}, 10.0)
    s.tick(10.0)
    s.tick(11.0)
    assert p.said == ["helmetair"]
    s.add([Callout("oxygenfalling")], {}, 14.0)
    s.tick(14.0)
    assert p.said == ["helmetair", "oxygenfalling"]
    s = Speaker(p := Player())  # with the helmet switch off, oxygen still speaks
    s.add([Callout("helmetair"), Callout("oxygen")], {"helmet": False}, 10.0)
    s.tick(10.0)
    assert p.said == ["oxygen"]


# -- saying them ---------------------------------------------------------------------------


class Player:
    def __init__(self, clips=tuple(MOMENTS)):
        self.clips, self.ends, self.danger, self.said = clips, 0.0, 0.0, []

    def has(self, clip):
        return clip in self.clips

    def quiet_for(self, now):
        return now - self.ends

    def in_danger(self, now):
        return now < self.danger

    def asked_lately(self, _clip, _now):
        return False

    def callout(self, clip, danger=False, helmet=None):
        self.said.append(clip)


def test_danger_cuts_in_and_the_rest_waits():
    p = Player()
    s = Speaker(p)
    p.ends = 12.0  # something is playing
    s.add([Callout("landed"), Callout("shielddown")], {}, 10.0)
    s.tick(10.0, listening=True)
    assert p.said == ["shielddown"]
    p.ends = 13.0
    s.tick(14.0)
    assert p.said == ["shielddown"]  # a routine line keeps its distance
    s.tick(19.5)
    assert p.said == ["shielddown", "landed"]
    s.add([Callout("fuellow")], {}, 30.0)
    s.tick(31.0, listening=True)  # you're talking
    s.tick(39.0)  # and by now it's old news
    assert p.said == ["shielddown", "landed"]


def test_newer_news_replaces_older_and_switches_work():
    p = Player()
    s = Speaker(p)
    s.add([Callout("hullhit"), Callout("hullhalf")], {}, 10.0)
    s.add([Callout("fuellow")], {"fuel": False}, 10.0)
    for i in range(20):
        s.tick(10.0 + i)
    assert p.said == ["hullhalf"]
    p = Player(clips=("confirmed",))  # any other voice stays quiet
    s = Speaker(p)
    s.add([Callout("missile")], {}, 10.0)
    assert s.tick(10.0) is None and not s.waiting


class Talking(Player):
    """Every line takes three seconds to say."""

    now = 0.0

    def callout(self, clip, danger=False, helmet=None):
        super().callout(clip, danger)
        self.ends = self.now + 3.0
        self.danger = self.ends if danger else 0.0


def fight(*hits, until=20.0):
    """What's said, and when, as damage comes in: (seconds, clip)."""
    p = Talking()
    s = Speaker(p)
    said = []
    for i in range(int(until * 20)):
        p.now = now = 10.0 + i / 20
        s.add([Callout(c) for at, c in hits if round(at * 20) == i], {}, now)
        c = s.tick(now)
        if c:
            said.append((round(now - 10.0, 2), c.clip))
    return said


def test_fast_damage_skips_to_the_worst_of_it():
    # The loss of the shields goes first, and "shields are holding" is never said.
    burst = ((0, "shieldhit"), (0.2, "shielddown"), (0.3, "hullthreequarters"))
    said = fight(*burst)
    assert said[0] == (0.2, "shielddown") and [c for _t, c in said[1:]] == ["hullthreequarters"]
    # Full hull to 25% in under half a second: one line, straight away.
    said = fight((0, "hullthreequarters"), (0.2, "hullhalf"), (0.4, "hullquarter"))
    assert said == [(0.4, "hullquarter")]
    # Worse news cuts off the line it replaces...
    said = fight((0, "shieldhit"), (1.5, "shielddown"), (2.5, "hullquarter"))
    assert said == [(0.8, "shieldhit"), (1.5, "shielddown"), (2.5, "hullquarter")]
    # ...unless that line is nearly done, and lesser news never does.
    assert fight((0, "shielddown"), (2.8, "hullquarter"))[1][0] >= 3.0
    assert fight((0, "hullquarter"), (1.0, "shielddown"))[1][0] >= 3.0
    # A missile isn't damage: neither cuts off the other.
    said = fight((0, "missile"), (1.0, "hullquarter"))
    assert said[0] == (0.0, "missile") and said[1][0] >= 3.0


def test_slow_damage_still_gets_every_line():
    hits = ((0, "shieldhit"), (5, "shielddown"), (10, "hullhit"), (15, "hullhalf"))
    assert [c for _t, c in fight(*hits)] == [c for _t, c in hits]


def test_a_take_with_long_pauses_inside_lines_is_cut_by_its_words(monkeypatch):
    import sys

    import numpy as np
    from test_voice import _voice

    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    sys.modules.pop("voice_lines", None)
    import voice_lines as vl

    from dudecmd.feedback import postprocess as pp

    assert vl.spoken("At 25%, Captain.") == vl.spoken("at twenty-five percent captain")
    # "Landed. Nothing fell off." pauses longer inside the line than after it.
    pieces, words, at = [], [], 0.0
    for word, pause in (("landed", 0.9), ("nothing fell off", 0.4), ("missile", 0.0)):
        for w in word.split():
            words.append((w, at, at + 0.3))
        pieces += [_voice(0.3), np.zeros(int(pause * pp.RATE), np.float32)]
        at += 0.3 + pause
    parts = vl.split_on_words(
        np.concatenate(pieces), ["Landed. Nothing fell off.", "Missile."], words, pp.RATE
    )
    lengths = [len(p) / pp.RATE for p in parts]
    assert abs(lengths[0] - 1.5) < 0.12 and abs(lengths[1] - 0.3) < 0.12
    # The word times can be off: a one-word line still gets a pause on each side.
    gaps = [(1.0, 1.5), (2.0, 2.6), (3.2, 3.8)]
    assert vl.pick_gaps(gaps, [2.4, 2.6], ["Landed.", "Touchdown."]) == gaps[1:]
    # A faint crackle before the voice goes; a short first word at full volume stays.
    voice, gap = _voice(1.0), np.zeros(int(0.3 * pp.RATE), np.float32)
    crackle = np.concatenate([_voice(0.1) * 0.03, gap, voice])
    assert abs(len(vl.drop_lead_noise(crackle, pp.RATE)) / pp.RATE - 1.05) < 0.1
    word = np.concatenate([_voice(0.1), gap, voice])
    assert len(vl.drop_lead_noise(word, pp.RATE)) == len(word)


def test_a_reply_never_cuts_off_a_danger_callout(monkeypatch):
    import sys
    from types import SimpleNamespace

    import numpy as np

    from dudecmd.feedback.output import OUTPUT
    from dudecmd.feedback.packs import Clip
    from dudecmd.feedback.player import FeedbackPlayer, FeedbackSettings

    played = []
    fake = SimpleNamespace(play=lambda samples, *a, **k: played.append(len(samples)))
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    p = FeedbackPlayer(FeedbackSettings(None))
    p._play_clip(Clip(np.zeros(500, np.float32), 1000), "landed")
    assert OUTPUT.wait()
    p._play_clip(Clip(np.zeros(2000, np.float32), 1000), "missile", danger=True)
    p._play_clip(Clip(np.zeros(300, np.float32), 1000), "confirmed")
    assert OUTPUT.wait()
    assert played == [500, 2000]
    now = time.monotonic()
    assert p.in_danger(now) and p.quiet_for(now) < 0


def test_the_voice_line_record_is_up_to_date(monkeypatch):
    """docs/VOICE_LINES.md lists every line type. Update it: tools/voice_lines.py record."""
    import sys

    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    sys.modules.pop("voice_lines", None)
    import voice_lines as vl

    try:
        assert list(vl.WHEN) == list(vl.CLIPS)  # a new type needs its "when it plays"
        text = vl.RECORD_PATH.read_text("utf-8")
        assert text == vl.record_text(text.partition(vl.IDEAS)[2])
        assert "kept by hand" in vl.record_text("kept by hand")
    finally:
        sys.modules.pop("voice_lines", None)


def test_new_lines_are_the_ones_without_a_clip(monkeypatch, tmp_path):
    import sys

    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    sys.modules.pop("voice_lines", None)
    import voice_lines as vl

    try:
        monkeypatch.setattr(vl, "PACKS_DIR", tmp_path)
        (tmp_path / "c-h4l").mkdir()
        (tmp_path / "c-h4l" / "landed.ogg").touch()
        clips = {"landed": [(1, "Down."), (2, "Landed.")], "qtfive": [(1, "Five minutes.")]}
        fresh = vl.not_recorded("C-H4L", clips)
        assert sorted(fresh) == [("landed", 2, "Landed."), ("qtfive", 1, "Five minutes.")]
    finally:
        sys.modules.pop("voice_lines", None)


def test_any_voice_with_callouts_makes_them():
    from types import SimpleNamespace

    from dudecmd.feedback.player import FeedbackPlayer, FeedbackSettings
    from dudecmd.telemetry.callouts import makes_callouts

    voice = SimpleNamespace(name="Joe", clips={"arrived": [Path("arrived.ogg")]})
    p = FeedbackPlayer(FeedbackSettings(voice))
    assert makes_callouts(voice) and p.has("arrived") and not p.has("missile")
    beeps = SimpleNamespace(name="Beeps", clips={"confirmed": [Path("confirmed.ogg")]})
    assert not makes_callouts(beeps) and not makes_callouts(None)
    assert not FeedbackPlayer(FeedbackSettings(beeps)).has("arrived")


def test_every_character_has_every_callout():
    from dudecmd.feedback.packs import discover_packs
    from dudecmd.telemetry.callouts import UNDOCK

    voices = [p for p in discover_packs() if p.captions and p.clips.get("morning")]
    names = {p.name for p in voices}
    assert names >= {"C-H4L", "Burnout", "Driftwood", "Haze", "Jeeves", "Officer", "Vanguard"}
    assert names >= {"Joe", "Duchess", "Tactical", "Heckle"}
    for p in voices:
        for clip in (*MOMENTS, UNDOCK, *STATUS_CLIPS):
            assert p.clips.get(clip), f"{p.name}: {clip}"
            assert all(p.captions.get(f.name) for f in p.clips[clip]), f"{p.name}: {clip}"


def test_callout_settings_unlock_with_a_character_voice(service, qapp):  # noqa: F811
    from dudecmd.telemetry.callouts import GUIDE_VOICE
    from dudecmd.ui.settings import SettingsDialog

    service.config["feedback"]["pack"] = "Beeps"
    d = SettingsDialog(service)
    d.nav_to("Sound")
    g = d.callouts_group
    assert g.title == "Callouts (Experimental)"
    assert g.is_dim() and not g.is_open() and not d.guide_use.isHidden()
    d.show_row(g.rows[1])  # found by searching: it opens to look, still grayed out
    assert g.is_open() and not g.body.isEnabled()
    d.guide_use.click()
    assert d.pack.current() == GUIDE_VOICE
    assert g.is_open() and not g.is_dim() and g.body.isEnabled() and d.guide_use.isHidden()
    assert d.result_config()["feedback"]["pack"] == GUIDE_VOICE
    d.pack.set_current("Beeps")
    assert g.is_dim() and not g.body.isEnabled()
    d.pack.set_current("Joe")
    assert not g.is_dim() and g.body.isEnabled() and d.guide_use.isHidden()
    kept = d.result_config()["feedback"]["callouts"]
    assert kept == DEFAULTS["feedback"]["callouts"]  # your switches are kept
    assert all(kept.values())  # every callout starts on
    d.close()


@pytest.mark.parametrize("saved", [None, {"feedback": {"pack": "Joe"}}])
def test_telemetry_starts_on_for_new_and_updating_players(saved, tmp_path):
    """The game has its own switch, off until the player turns it on. Ours never adds another."""
    from dudecmd.store.config import load_config

    path = tmp_path / "config.json"
    if saved:
        path.write_text(json.dumps(saved), "utf-8")
    c = load_config(path)
    assert c["feedback"]["pack"] == ("Joe" if saved else "Jeeves")  # a voice with callouts
    assert c["game_link"]["enabled"] and c["game_link"]["actions"] and c["flight_log"]["enabled"]
    assert all(c["feedback"]["callouts"].values())


def test_armistice_zones_turn_on_once_and_then_stay_as_set(tmp_path):
    from dudecmd.store.config import load_config, save_config

    path = tmp_path / "config.json"
    path.write_text(json.dumps({"feedback": {"callouts": {"armistice": False}}}), "utf-8")
    c = load_config(path)  # saved by 0.18.0, where it started off
    assert c["feedback"]["callouts"]["armistice"]
    c["feedback"]["callouts"]["armistice"] = False  # the player turns it off
    save_config(c, path)
    assert not load_config(path)["feedback"]["callouts"]["armistice"]


def test_every_callout_has_a_switch_and_lines():
    kinds = [k for k, _n, _h in KINDS]
    assert list(DEFAULTS["feedback"]["callouts"]) == kinds
    assert {k for k, _u in MOMENTS.values()} == set(kinds)
    with open(ROOT / "voice-lines" / "cast3" / "lines.csv", encoding="utf-8", newline="") as f:
        lines = [r for r in csv.DictReader(f) if r["clip"] in MOMENTS]
    for clip in MOMENTS:
        mine = [r for r in lines if r["clip"] == clip]
        assert len(mine) >= 3, clip
        assert [int(r["n"]) for r in mine] == list(range(1, len(mine) + 1)), clip


def test_callouts_are_recorded_in_takes_of_their_own(monkeypatch, tmp_path):
    import sys
    from types import SimpleNamespace

    import numpy as np
    from test_voice import _voice

    from dudecmd.feedback import postprocess as pp

    monkeypatch.syspath_prepend("tools")
    import voice_lines as vl

    try:
        vl.use_cast("cast3")
        clips = vl.read_lines()["C-H4L"]
        parts = vl.callout_parts(clips)
        assert len(parts) > 1
        flat = [line for part in parts for line in part]
        assert flat == vl.in_order(clips, vl.CALLOUTS)
        assert not {c for c, *_ in vl.in_order(clips)} & set(MOMENTS)  # all.txt stays the same
        # Every take cuts into its own lines, pauses inside a line and all.
        monkeypatch.setattr(vl, "REC_DIR", tmp_path / "rec")
        for i, part in enumerate(parts, 1):
            pieces = []
            for _clip, n, _text in part:
                half = _voice(0.3 + 0.01 * n)
                pieces += [half, np.zeros(int(0.45 * 48_000), np.float32), half]
                pieces.append(np.zeros(int(0.8 * 48_000), np.float32))
            take = tmp_path / f"callouts_{i}.wav"
            pp.write_wav(take, np.concatenate(pieces[:-1]))
            vl.cmd_split(SimpleNamespace(file=str(take), pack="C-H4L", callouts=i))
        made = {p.stem for p in (tmp_path / "rec" / "C-H4L").iterdir()}
        assert made == {f"{clip}_{n}" for clip, n, _t in flat}
    finally:
        sys.modules.pop("voice_lines", None)


def test_settings_switches(service, qapp):  # noqa: F811
    from PySide6.QtWidgets import QSpinBox

    from dudecmd.ui.settings import SettingsDialog
    from dudecmd.ui.widgets.settings_rows import Switch

    service.config["feedback"]["pack"] = "Joe"
    d = SettingsDialog(service)
    d.nav_to("Sound")
    assert set(d.callout_switches) == {k for k, *_ in KINDS}
    assert all(s.isChecked() for s in d.callout_switches.values())
    # A callout's own page is only made when it's opened.
    assert not {n for _k, n, _h in KINDS} & set(d.subs)
    d.callouts_group.rows[1].chevron.click()
    assert "Quantum travel" in d.subs and "Landing" not in d.subs
    w = d.subs["Quantum travel"].widget()
    switches = {s.accessibleName(): s for s in w.findChildren(Switch)}
    assert [n for n, s in switches.items() if not s.isChecked()] == [
        "5 minutes left",
        "3 minutes left",
        "1 minute left",
    ]
    fb = d.result_config()["feedback"]
    assert fb["callout_notices"] == fb["callout_times"] == {}  # only what's changed is kept
    switches["Arrival"].setChecked(False)
    switches["1 minute left"].setChecked(True)
    trip, again = w.findChildren(QSpinBox)
    assert (trip.value(), again.value()) == (90, 0)
    trip.setValue(120)
    assert d.save_now()
    fb = service.config["feedback"]
    assert fb["callout_notices"] == {"arrived": False, "qtone": True}
    assert fb["callout_times"] == {"trip": 120}
    d._open_callout("greeting")  # shown in minutes, kept in seconds
    d.subs["Greetings"].widget().findChildren(QSpinBox)[0].setValue(30)
    assert d.result_config()["feedback"]["callout_times"] == {"trip": 120, "away": 1800}
    d._open_callout("quantum")
    d.reset_page()  # only this callout
    fb = d.result_config()["feedback"]
    assert fb["callout_notices"] == {} and fb["callout_times"] == {"away": 1800}
    for kind, *_ in KINDS:
        d._open_callout(kind)
    d.close()


# -- gravity and the ground ----------------------------------------------------------------


def at(s, body="Pyro3", altitude=None, air=0.0, fall=0.0, radar=3.4e38):
    """Put the ship somewhere. altitude None: out of every planet's reach."""
    h = s.f.actor.state.location.hierarchy
    del h[:]
    for i in ("PyroSolarSystem", "PyroStar", body):
        if i:
            h.add(id=i, display_name=i)
    i = s.v.flight.instruments
    i.ClearField("altitude")
    if altitude is not None:
        i.altitude = altitude
    i.atmospheric_density, i.vertical_speed_indicator, i.radar_altitude = air, -fall, radar
    s.f.actor.vitals.gravity = 1.0003  # always, in a seat


def in_air(body="Pyro3", air=(0.5, 0.3)):
    s = flying()
    for density, said in zip(air, (1, 0), strict=True):
        at(s, body, 9000, density)
        assert len(s.go(20)) == said  # entering it
    return s


def get_up(s, gravity=0.0, seconds=4.0):
    """As recorded: the ship's reports stop, and you're out a few seconds later."""
    s.leave()
    s.f.actor.state.locomotion = t.ACTOR_LOCOMOTION_STATE_SEATED
    got = s.go(seconds)
    s.f.actor.state.locomotion = t.ACTOR_LOCOMOTION_STATE_EVA
    s.f.actor.vitals.gravity = gravity
    return got, s.go(3)


@pytest.mark.parametrize("altitude", [9000, 47880, 47999.9])
def test_leaving_the_seat_in_gravity_warns_before_youre_out(altitude):
    s = in_air()
    at(s, altitude=altitude)  # however little gravity there is
    s.go(1)
    assert get_up(s, gravity=0.000009) == (["fall"], [])


def test_no_fall_warning_when_landed_jumping_or_clear_of_gravity():
    s = in_air()
    s.v.flight.state.is_landed = True
    s.go(5)
    s.v.flight.state.is_landed = False  # rocks off its gear for a moment
    s.go(0.5)
    assert get_up(s) == ([], [])
    s = in_air()
    _travel_now(s)
    assert get_up(s) == ([], [])
    s = in_air()
    at(s)
    assert s.go(4) == ["gravityoutplanet"]
    assert get_up(s) == ([], [])


def _travel_now(s):
    s.v.quantum_travel.state = t.QUANTUM_TRAVEL_STATE_TRAVELING
    s.go(3)


def test_gravity_outside_still_warns_where_altitude_said_nothing():
    """If altitude ends below where the gravity does, the pull you feel outside gives it away."""
    s = flying()
    at(s, "Stanton2b")
    s.go(5)
    assert get_up(s, gravity=0.02) == ([], ["fall"])


def test_leaving_gravity_waits_to_be_sure():
    s = in_air()
    at(s)
    assert s.go(2.5) == []
    at(s, altitude=47999)  # back over the line
    assert s.go(5) == []
    at(s)
    assert s.go(4) == ["gravityoutplanet"]
    at(s, altitude=47990)
    assert s.go(2) == ["gravityinplanet"]  # never held back: it's the one that matters
    at(s)
    assert s.go(20) == []  # too soon to say again
    assert s.go(15) == ["gravityoutplanet"]


def test_a_moon_without_air_works_the_same():
    s = in_air("Stanton2b", air=(0.0, 0.0))
    at(s, "Stanton2b")
    assert s.go(4) == ["gravityoutmoon"]
    at(s, "Stanton2b", 9000)
    assert s.go(1) == ["gravityinmoon"]
    assert get_up(s, gravity=0.02) == (["fall"], [])


def test_gravity_and_quantum_travel():
    def jump(s, body, altitude):
        q = s.v.quantum_travel
        q.state = t.QUANTUM_TRAVEL_STATE_TRAVELING
        at(s, body)  # altitude goes as you leave
        got = s.go(10)
        q.state = t.QUANTUM_TRAVEL_STATE_IDLE
        got += s.go(0.5)
        at(s, body, altitude)  # and comes back a little late
        return got + s.go(5)

    s = in_air()
    assert jump(s, "Pyro3", 20000) == []  # around the same planet
    assert jump(s, "", None) == []  # out: the trip says it
    assert jump(s, "Pyro2", 20000) == ["gravityinplanet"]
    assert jump(s, "Stanton2b", 9000) == ["gravityinmoon"]


def test_pull_up_and_dropping_fast():
    s = in_air()
    at(s, altitude=7000, radar=7000, fall=285)
    assert s.go(1) == []  # a light ship has room
    at(s, altitude=4000, radar=4000, fall=285)
    assert s.go(1) == ["sinking"]
    at(s, altitude=900, radar=300, fall=90)
    assert s.go(1) == ["pullup"]
    at(s, altitude=900, radar=300, fall=-50)
    assert s.go(5) == []
    at(s, altitude=900, radar=300, fall=90)
    assert s.go(1) == ["pullup"]


def test_an_ordinary_landing_is_left_alone():
    s = in_air()
    at(s, altitude=3286, radar=3286, fall=26)
    assert s.go(1) == []
    got = []
    for height, fall in ((329, 25), (263, 22), (120, 13), (98, 25), (58, 14), (22, 8), (2, 1)):
        at(s, altitude=2933 + height, radar=height, fall=fall)
        got += s.go(1)
    assert got == ["heightfivehundred", "heightthreehundred", "heighthundred"]


def test_which_heights_are_said_to_start_with():
    clips = ("heightkilometer", "heightfivehundred", "heightthreehundred", "heighthundred")
    assert [bool(said_as(c, {}, {})) for c in clips] == [True, True, False, True]
    assert said_as("heightthreehundred", {}, {"heightthreehundred": True})


def test_heights_are_said_once_on_the_way_down():
    s = in_air()
    at(s, altitude=1010, radar=1010, fall=50)
    s.go(1)
    at(s, altitude=990, radar=990, fall=50)
    assert s.go(1) == ["heightkilometer"]
    at(s, altitude=520, radar=520, fall=10)
    s.go(1)
    at(s, altitude=495, radar=495, fall=10)
    assert s.go(1) == ["heightfivehundred"]
    at(s, altitude=520, radar=520, fall=-10)
    assert s.go(1) == []
    at(s, altitude=490, radar=490, fall=10)
    assert s.go(1) == []  # too soon
    at(s, altitude=3000, radar=3000, fall=0)
    s.go(40)
    at(s, altitude=3000, radar=90, fall=10)  # the ground turns up late
    assert s.go(1) == ["heighthundred"]


def test_the_braking_warning_learns_what_the_ship_can_do():
    def dive(s):
        at(s, altitude=4000, radar=4000, fall=230)  # needs 0.7 G
        return s.go(1)

    assert dive(in_air()) == ["sinking"]
    s = in_air()
    for fall in (200, 190, 180, 170, 160, 150, 140):  # 4 G, seen well clear of the ground
        at(s, altitude=40000, radar=40000, fall=fall)
        s.go(0.25)
    assert dive(s) == []


def test_armistice_zones_are_said_from_the_ship():
    s = flying()
    at(s, "")
    s.go(5)
    zone = s.f.actor.state.location
    zone.armistice_zone = True
    assert s.go(2) == ["armisticein"]
    zone.armistice_zone = False
    assert s.go(5) == []  # too soon
    zone.armistice_zone = True
    assert s.go(60) == []  # and back in: no news
    zone.armistice_zone = False
    s.v.flight.instruments.speed = 200
    assert s.go(4) == ["armisticeout"]
    s.go(40)
    zone.armistice_zone = True
    _travel_now(s)  # a jump makes it old news
    s.v.quantum_travel.state = t.QUANTUM_TRAVEL_STATE_IDLE
    assert s.go(60) == []


def _at_port(s, air=0.0):
    at(s, "RR_P2_L4", air=air)
    s.v.flight.state.gear = t.VEHICLE_COMPONENT_DEPLOYMENT_STATE_RETRACTED


def test_the_armistice_zone_ending_at_your_hangar_door_is_not_news():
    s = flying()
    zone, i = s.f.actor.state.location, s.v.flight.instruments
    _at_port(s)
    s.go(5)
    zone.armistice_zone = True
    assert s.go(2) == ["armisticein"]
    s.go(60)
    zone.armistice_zone = False  # through the door
    i.atmospheric_density, i.speed = 1.2, 20
    assert s.go(15) == []
    i.speed, s.v.flight.state.is_landed = 0, True
    assert _heard(s.go(60)) == ["landedport"]
    s.v.flight.state.is_landed = False  # and back out of it
    i.speed = 20
    assert s.go(10) == []
    zone.armistice_zone = True
    assert s.go(60) == []
    zone.armistice_zone = False
    i.atmospheric_density, i.speed = 0, 300
    assert s.go(5) == ["armisticeout"]  # gone for real


def test_taking_off_from_the_hangar_you_woke_up_in_is_not_entering_a_zone():
    s = Flight()
    _at_port(s, air=1.2)
    s.go(20)
    s.v.flight.state.is_landed = False
    s.v.flight.instruments.speed = 20
    s.go(5)
    s.f.actor.state.location.armistice_zone = True
    assert "armisticein" not in s.go(60)


def test_coming_in_to_a_hangar_only_a_crash_is_worth_a_warning():
    def fall_from(s, *steps):
        got = []
        for height, fall in steps:
            at(s, "Area18", altitude=2000 + height, radar=height, fall=fall)
            got += s.go(0.5)
        return got

    normal = ((520, 60), (340, 60), (90, 32), (60, 25))
    gear = t.VEHICLE_COMPONENT_DEPLOYMENT_STATE_DEPLOYED
    s = in_air()
    assert "pullup" in fall_from(s, *normal)  # nothing says you're landing
    s = in_air()
    s.hangar = True
    assert fall_from(s, *normal) == []
    assert fall_from(s, (100, 90)) == ["pullup"]
    s = in_air()
    s.v.flight.state.gear = gear
    assert fall_from(s, *normal) == []
    # Once you've landed, the hangar is used up: the next flight is warned as usual.
    s = in_air()
    s.hangar = True
    at(s, "Area18", altitude=2000, radar=2)
    s.v.flight.state.is_landed = True
    s.go(5)
    s.v.flight.state.is_landed = False
    s.go(5)
    assert "pullup" in fall_from(s, *normal)


def test_the_gravity_key_never_calls_a_small_pull_zero():
    s = in_air()
    read = lambda: gauges.read("gravity", s.f).value  # noqa: E731
    assert read() == "Gravity"
    at(s)
    assert read() == "Unsure"  # by a planet, with no altitude
    at(s, "")
    assert read() == "Zero G"
    s.v.flight.state.is_landed = True
    assert read() == "Landed"
    s.leave()
    a = s.f.actor
    a.state.locomotion = t.ACTOR_LOCOMOTION_STATE_EVA
    for g, shown in ((0.0, "Zero G"), (0.000009, "Low G"), (0.45, "0.45 G"), (1.0003, "–")):
        a.vitals.gravity = g
        assert read() == shown


# -- live keys -----------------------------------------------------------------------------


def test_readings():
    s = Flight()
    f, v = s.f, s.v

    def read(i, **k):
        g = gauges.read(i, f, **k)
        return g.value, g.look

    assert read("quantum") == ("Ready", "good")
    v.quantum_travel.state = t.QUANTUM_TRAVEL_STATE_TRAVELING
    v.quantum_travel.eta_seconds = 150.2
    v.quantum_travel.destination.display_name = "Nyx I"
    assert gauges.read("quantum", f) == gauges.Gauge("2:31", "Nyx I")
    v.quantum_travel.eta_seconds = 48
    assert read("quantum") == ("0:48", "caution")
    assert read("shields") == ("100%", "good")
    v.shields.level = 0.996
    assert read("shields") == ("99%", "good")
    v.annunciators.shld = v.annunciators.ANNUNCIATOR_STATE_OFF
    assert read("shields") == ("Off", "off")
    v.flight.instruments.hydrogen_fuel = 0.2
    v.flight.instruments.quantum_fuel = 0.0
    assert read("fuel") == ("20%", "caution") and read("qfuel") == ("–", "off")
    f.actor.vitals.oxygen.current = 0.08
    assert read("oxygen") == ("8%", "danger")
    assert read("decoys") == ("–", "off")
    for kind, n in ((1, 40), (1, 8), (2, 0)):
        f.weapons.countermeasures.add(type=kind, amount=n)
    assert read("decoys") == ("48", "ready") and read("noise") == ("0", "danger")
    c = t.ContractDetails(title="x")
    assert read("contract", contract=c)[0] == "No limit"
    c.ends_at_unix_ms = 3_864_000
    assert read("contract", contract=c, wall=0) == ("1:04:24", "ready")
    s.leave()
    assert read("hull") == ("–", "off")
    assert all(gauges.read(i, None) == gauges.NONE for i in gauges.NAMES)


def test_a_live_key_is_served_and_only_sent_when_it_changes(
    service,  # noqa: F811
    qapp,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    s = Flight()
    monkeypatch.setattr(service, "game_frame", lambda: s.f)
    lk = link.StreamDeckLink(service, path=tmp_path / "link.json")
    assert lk.start() is None
    try:

        def get(q):
            r = urllib.request.Request(  # noqa: S310
                f"http://127.0.0.1:{lk.port}/v1/live?{q}",
                headers={"Authorization": f"Bearer {lk.token}"},
            )
            with urllib.request.urlopen(r, timeout=5) as a:  # noqa: S310
                return json.loads(a.read())

        first = get("id=hull")
        assert first["image"].startswith("data:image/png;base64,")
        assert get(f"id=hull&rev={first['rev']}") == {"rev": first["rev"], "same": True}
        s.v.health = 0.5
        assert get(f"id=hull&rev={first['rev']}")["image"] != first["image"]
        with pytest.raises(urllib.error.HTTPError):
            get("id=nope")
    finally:
        lk.stop()
    listed = link.catalog(service)["live"]
    assert set(listed["items"]) == {i for g in listed["groups"] for i in g["ids"]}


LIVE_JS = r"""
const { Plugin } = require(process.argv[1]);
const sent = [], asked = [];
const p = new Plugin({});
p.send = (m) => sent.push(m);
p.link.status = "ready";
p.link.catalog = { live: { items: { quantum: { name: "Quantum Time Left" } } }, art: "" };
let reply = { rev: "a", image: "data:one" };
p.link.live = async (id, _c, _t, _n, rev) => {
  asked.push([id, rev]);
  return reply && reply.rev === rev ? { rev, same: true } : reply;
};
p.link.run = async () => { throw new Error("a live key was pressed"); };
const last = () => sent.filter((m) => m.event === "setImage").pop().payload.image || "";
(async () => {
  const action = "io.github.existent-0.voidcommand.live";
  const payload = { settings: { id: "quantum", name: "Quantum Time Left" } };
  await p.handle({ event: "willAppear", context: "c", action, payload });
  const out = [];
  await p.tick(); out.push(last());
  const n = sent.length;
  await p.tick(); out.push(sent.length - n);
  reply = { rev: "b", image: "data:two" };
  await p.tick(); out.push(last());
  await p.handle({ event: "keyDown", context: "c", action, payload });
  out.push(sent.filter((m) => m.event === "showAlert").length);
  reply = null;
  await p.tick(); out.push(last().slice(0, 14));
  out.push(asked);
  console.log(JSON.stringify(out));
  process.exit(0);
})();
"""


def test_the_plug_in_keeps_a_live_key_up_to_date():
    out = subprocess.run(  # noqa: S603
        [_node(), "-e", LIVE_JS, str(plugin.source_dir() / "bin" / "plugin.js")],
        capture_output=True,
        text=True,
        timeout=20,
    )
    one, sends, two, alerts, gone, asked = json.loads(out.stdout or out.stderr)
    assert (one, sends, two, alerts) == ("data:one", 0, "data:two", 0)
    assert gone == "data:image/svg"  # NOVA closed: not a countdown that has stopped
    assert asked[:3] == [["quantum", ""], ["quantum", "a"], ["quantum", "a"]]
