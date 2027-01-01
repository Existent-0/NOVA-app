"""Every value the game reports, in words: dudecmd/telemetry/readings.py and its window."""

from __future__ import annotations

import time

import pytest
from test_ui import index, qapp, service  # noqa: F401

from dudecmd.telemetry import client
from dudecmd.telemetry.readings import BY_HAND, DASH, GROUPS, HIDDEN, readings
from dudecmd.telemetry.schema import api_pb2


def frame():
    f = api_pb2.TelemetryStreamResponse()
    f.header.sequence, f.header.game_time_unix_ms = 1234, 1_798_761_600_000
    f.game.state = (
        f.game.DESCRIPTOR.fields_by_name["state"]
        .enum_type.values_by_name["GAME_STATE_IN_GAME"]
        .number
    )
    a = f.actor
    a.vitals.gravity, a.vitals.pressure = 1.0003, 1.0
    a.vitals.health.current, a.vitals.health.max = 99.3, 100
    a.state.player_name, a.state.uec_balance = "Somebody", 123_456
    for n in ("Pyro System", "Pyro", "Bloom"):
        a.state.location.hierarchy.add(id=n, display_name=n)
    a.state.locomotion = 3
    i = f.vehicle.state.flight.instruments
    i.speed, i.radar_altitude, i.vertical_speed_indicator = 210.4, 420, -12
    i.altitude = 850
    return f


def table(f, **kw):
    return {(g, r.name): r.value for g, rows in readings(f, **kw) for r in rows}


def test_every_field_the_game_reports_has_a_row():
    """A game update that adds a field fails here until it has a name."""
    shown = {r.path for _g, rows in GROUPS for r in rows}

    def walk(desc, at=""):
        for f in desc.fields:
            path = at + f.name
            if path in shown or path in BY_HAND:
                continue
            if f.message_type is None:
                missing.append(path)
            elif path == "actor.state.tracked_contract.details":
                walk(f.message_type, "contract.")  # kept by the client, not in every frame
            else:
                walk(f.message_type, path + ".")

    missing: list[str] = []
    walk(api_pb2.TelemetryStreamResponse.DESCRIPTOR)
    assert missing == []


def test_every_reading_has_its_own_name_and_nothing_reads_as_zero_without_a_game():
    for group, rows in readings(None):
        names = [r.name for r in rows]
        assert len(names) == len(set(names)), group
        assert {r.value for r in rows} == {DASH}, group


def test_readings_say_what_the_game_says():
    t = table(frame())
    assert t["Surroundings", "Gravity on You"] == "1.00 G"
    assert t["Surroundings", "Gravity Outside the Ship"] == "You'd fall if you stepped out"
    assert t["Surroundings", "Location"] == "Pyro System › Pyro › Bloom"
    assert t["Flight", "Speed"] == "210 m/s" and t["Flight", "Climb"] == "-12 m/s"
    assert t["Flight", "Height Above Ground"] == "420 m"
    assert t["You", "Health"] == "99%" and t["You", "Moving"] == "Seated"
    assert t["Ship", "Quantum Fuel"] == DASH  # not reported, so not zero
    assert t["Performance", "Frame Rate"] == DASH
    assert t["Game", "Server Clock"].startswith("2027-01-01 00:00:00")


def test_zero_g_only_when_there_is_exactly_none():
    f = frame()
    f.ClearField("vehicle")
    f.actor.state.locomotion = 2  # EVA
    f.actor.vitals.gravity = 0.000009
    t = table(f)
    assert t["Surroundings", "Gravity on You"] == "Under 0.01 G"
    assert t["Surroundings", "Gravity Outside the Ship"] == "Low G"
    f.actor.vitals.gravity = 0
    t = table(f)
    assert t["Surroundings", "Gravity on You"] == "0.00 G"
    assert t["Surroundings", "Gravity Outside the Ship"] == "Zero G"
    f.actor.vitals.pressure = 0.00005
    assert table(f)["Surroundings", "Air Pressure Around You"] == "Under 0.001 atm"


def test_your_name_and_balance_are_hidden_until_you_ask():
    t = table(frame())
    assert t["You", "Player Name"] == t["You", "Balance"] == HIDDEN
    t = table(frame(), show_private=True)
    assert t["You", "Player Name"] == "Somebody" and t["You", "Balance"] == "123,456 aUEC"


def test_the_last_event_is_kept_after_its_frame():
    link = client.Link(list)
    f = frame()
    f.events.events.add(type=4)
    link._take(f)
    link._take(frame())
    assert link.event_text() == "Left a seat, 0 s ago"


@pytest.fixture
def window(service, qapp):  # noqa: F811
    from dudecmd.ui.readings_window import ReadingsWindow

    link = client.Link(list)
    link.status = client.CONNECTED
    link._take(frame())
    service.game_link = link
    w = ReadingsWindow(service)
    yield w
    w.close()
    service.game_link = None


def value(w, name):
    for top in w.groups.values():
        for i in range(top.childCount()):
            if top.child(i).text(0) == name:
                return top.child(i).text(1)
    raise KeyError(name)


def test_the_window_follows_the_game_and_finds_a_reading(window, qapp):  # noqa: F811
    w = window
    assert value(w, "Speed") == "210 m/s" and value(w, "Balance") == HIDDEN
    w.private.setChecked(True)
    assert value(w, "Balance") == "123,456 aUEC"
    w.search.setText("pressure")
    seen = [
        top.child(i).text(0)
        for top in w.groups.values()
        if not top.isHidden()
        for i in range(top.childCount())
        if not top.child(i).isHidden()
    ]
    assert seen == ["Air Pressure Around You"]
    f = frame()
    f.weapons.weapons.add(name="BEHR_BallisticGatling_S4_1019252375410", is_powered=True)
    w.service.game_link._take(f)
    w.refresh()
    assert value(w, "Weapon 1") == "BEHR BallisticGatling S4: Not ready, not in this group"
    w.service.game_link.last_frame_at = time.monotonic() - 10
    w.refresh()
    assert value(w, "Speed") == DASH and "stopped" in w.status.text()
    assert not w.timer.isActive()
    w.show()
    assert w.timer.isActive()
    w.hide()
    assert not w.timer.isActive()
