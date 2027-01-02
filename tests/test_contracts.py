"""The Contract Board's data (spec Epic D, D2 and D3): the game's objective templates,
place and cargo names, the model's merge rules, the store, and the board's views."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from dudecmd.contracts.board import (
    by_cargo,
    by_stop,
    from_log,
    one_place,
)
from dudecmd.contracts.gamedata import GameData, find, read_objective
from dudecmd.contracts.model import HISTORY, Contract, ContractStore, Leg
from dudecmd.gamelog import ContractTracker, Parser
from dudecmd.importer.localization import parse_global_ini

SAMPLES = Path(__file__).parent / "samples" / "gamelog"

# The game's own template wording (from global.ini), with a few places and cargo names.
INI = (
    "\n".join(
        [
            "HaulCargo_obj_itemspecifics_01,P=Deliver ~mission(amount)/~mission(total) SCU of ~mission(item) to ~mission(Destination|ListAll)",  # noqa: E501
            "hauling_collect_objective=Collect ~mission(item) from ~mission(location).",
            "delivery_pickup_objectivedisplay,P=Pick Up ~mission(item) At ~mission(Location)",
            "HaulCargo_obj_short_01=Collect Shipment",
            "hauling_collect_dropoff_objective,P=Collect package #~mission(item|serialnumber) from ~mission(location) and Dropoff #~mission(item|serialnumber) at ~mission(destination)",  # noqa: E501
            "mission_location_stanton_333=Port Tressler",
            "mission_location_stanton_335=Everus Harbor",
            "mission_location_stanton_615=Seraphim Station",
            "mission_location_pyro_064,P=Carver's Ridge",
            "mission_location_pyro_100=Ruin Station",
            "mission_location_pyro_101=Checkmate",
            "Pyro_Nyx_JPStation=Nyx Gateway",
            "Stanton_Nyx_JPStation=Nyx Gateway",
            "RedWind_HaulCargo_AToB_title_01=~mission(ReputationRank) Hauler Needed for Direct ~mission(CargoGradeToken) Shipment",  # noqa: E501
            "mission_location_stanton1100a=an Abandoned Facility on Hurston",
            "items_commodities_agricium=Agricium",
            "items_commodities_waste=Waste",
            "items_commodities_type_waste=Waste",
            "mission_item_0040=Processed Food",
        ]
    ).encode()
    + b"\n"
)


def game() -> GameData:
    return GameData.from_ini(parse_global_ini(INI))


# -- D3: what the game's text says --
def test_objective_templates_become_patterns():
    g = game()
    o = read_objective("Deliver 0/24 SCU of Agricium to Port Tressler", g.patterns)
    assert (o.kind, o.item, o.place, o.amount, o.total) == (
        "deliver",
        "Agricium",
        "Port Tressler",
        0,
        24,
    )
    o = read_objective("Collect Processed Food from Seraphim Station.", g.patterns)
    assert (o.kind, o.item, o.place) == ("pickup", "Processed Food", "Seraphim Station")
    assert read_objective("Collect Shipment", g.patterns) is None  # names nothing
    assert read_objective("Kill all hostiles", g.patterns) is None
    serial = read_objective(
        "Collect package #7 from Carver's Ridge and Dropoff #7 at X", g.patterns
    )
    assert (serial.kind, serial.item, serial.place) == ("pickup", "7", "Carver's Ridge")


def test_a_reworded_template_still_reads():
    ini = parse_global_ini(INI.replace(b"Deliver ~mission(amount)", b"Bring ~mission(amount)"))
    ini["haulcargo_obj_itemspecifics_01"] = ini["haulcargo_obj_itemspecifics_01"].replace(
        "Bring", "Deliver"
    )  # a patch's new words, still a delivery
    g = GameData.from_ini(ini)
    assert read_objective("Deliver 2/8 SCU of Waste to Everus Harbor.", g.patterns).total == 8


def test_places_and_cargo_come_from_the_games_labels():
    g = game()
    assert g.places["Port Tressler"] == "stanton" and g.places["Carver's Ridge"] == "pyro"
    assert not any(p.startswith("an ") for p in g.places)  # "an Abandoned Facility on…"
    assert {"Agricium", "Waste", "Processed Food"} <= g.cargo
    assert find("Port Tresler", g.places).sure == "sure"
    assert find("Seraph Station", g.places).sure in ("sure", "guess")
    unknown = find("Qqqq", g.places)
    assert unknown.sure == "unknown" and unknown.name == "Qqqq"  # kept as read, marked


# -- D2: the model's rules --
def test_a_hand_set_value_stays_and_a_less_sure_read_doesnt_win():
    leg = Leg("c:1")
    assert leg.put("dropoff", "Port Tressler", "guess", "accept")
    assert leg.put("dropoff", "Everus Harbor", "sure", "hotkey")  # surer wins
    assert not leg.put("dropoff", "Port Tressler", "guess", "accept")  # less sure loses
    assert leg.put("dropoff", "Seraphim Station", "sure", "hand")
    assert not leg.put("dropoff", "Everus Harbor", "sure", "log")  # hand-set stays
    assert leg.dropoff == "Seraphim Station" and leg.source["dropoff"] == "hand"
    assert leg.sureness("pickup") == "unknown"


def test_the_store_keeps_active_and_a_short_history(tmp_path):
    store = ContractStore(tmp_path / "contracts.json")
    for n in range(HISTORY + 3):
        c = Contract(f"id{n}", title=f"Run {n}", accepted_at=f"2026-12-01T20:{n:02d}:00")
        store.active[c.id] = c
        store.end(c, "complete")
    keep = Contract("live", title="Live", accepted_at="2026-12-01T21:00:00")
    keep.add_leg().put("cargo", "Waste")
    store.active[keep.id] = keep
    store.save()
    back = ContractStore(tmp_path / "contracts.json")
    assert list(back.active) == ["live"] and back.active["live"].legs[0].cargo == "Waste"
    assert len(back.history) == HISTORY and back.history[0].title == f"Run {HISTORY + 2}"
    (tmp_path / "broken.json").write_text("{nope", encoding="utf-8")
    assert not ContractStore(tmp_path / "broken.json").active  # a broken file: empty board


def test_the_sample_log_fills_the_board(tmp_path):
    lines = (SAMPLES / "hauling.log").read_text(encoding="utf-8").splitlines()
    tracker = ContractTracker()
    tracker.feed_all(Parser().feed_all(lines[:8]))  # up to the first objective
    store, g = ContractStore(tmp_path / "c.json"), game()
    for logged in tracker.contracts.values():
        from_log(store, logged, g)
    [c] = store.board()
    assert c.title == "Haul Cargo for Covalex" and c.tags == ["300 Rep"]
    [leg] = c.legs
    assert (leg.cargo, leg.dropoff, leg.scu, leg.scu_done) == ("Agricium", "Port Tressler", 24, 0)

    tracker.feed_all(Parser().feed_all(lines[8:]))
    for logged in tracker.contracts.values():
        from_log(store, logged, g)
    assert not store.board()  # both ended
    statuses = {c.title: (c.status, c.shared) for c in store.history}
    assert statuses == {
        "Haul Cargo for Covalex": ("complete", False),
        "Haul Cargo for Red Wind": ("abandoned", True),
    }


# -- the board's views --
def _contract(cid, title, *legs):
    c = Contract(cid, title=title, accepted_at=cid)
    for cargo, scu, pickup, dropoff in legs:
        lg = c.add_leg()
        lg.put("cargo", cargo)
        lg.put("scu", scu)
        lg.put("pickup", pickup)
        lg.put("dropoff", dropoff)
    return c


def test_by_stop_says_what_to_do_where():
    a = _contract("1", "Covalex A", ("Waste", 12, "Brookfield", "Waukesha"))
    b = _contract("2", "Covalex B", ("Potassium", 8, "Milwaukee", "Waukesha"))
    stops = by_stop([a, b])
    assert [s.place for s in stops] == ["Brookfield", "Milwaukee", "Waukesha"]
    drop = stops[-1]
    assert [(s.what, s.cargo, s.scu) for s in drop.steps] == [
        ("dropoff", "Waste", 12),
        ("dropoff", "Potassium", 8),
    ]
    a.legs[0].done = True
    assert by_stop([a, b])[-1].place == "Brookfield"  # finished stops go last
    lines = by_cargo([a, b])
    assert [(x.cargo, x.scu, x.froms, x.tos) for x in lines] == [
        ("Potassium", 8, ["Milwaukee"], ["Waukesha"])
    ]


def test_unsure_fields_show_and_pickups_without_a_place_are_left_out():
    c = Contract("1", title="Red Wind")
    lg = c.add_leg()
    lg.put("cargo", "Agricium", "guess")
    lg.put("dropoff", "Port Tressler")
    [stop] = by_stop([c])
    assert stop.place == "Port Tressler" and stop.steps[0].unsure == ["cargo", "scu"]


def test_one_place_contracts():
    c = _contract(
        "1",
        "Multi",
        ("Waste", 4, "A", "Waukesha"),
        ("Waste", 4, "B", "Waukesha"),
        ("Waste", 4, "C", "Waukesha"),
        ("Waste", 4, "D", "Waukesha"),
    )
    assert one_place(c) == "4 pickups → Waukesha" and c.kind == "MultiToSingle"
    assert one_place(_contract("2", "A to B", ("Waste", 4, "A", "B"))) == ""


# -- the live log --
def test_the_live_reader_follows_the_log_into_the_store(tmp_path):
    from dudecmd.contracts.live import LogWatch, game_data_for

    lines = (SAMPLES / "hauling.log").read_text(encoding="utf-8").splitlines(keepends=True)
    channel = tmp_path / "LIVE"
    channel.mkdir()
    log = channel / "Game.log"
    log.write_text("".join(lines[:8]), encoding="utf-8")
    store = ContractStore(tmp_path / "contracts.json")
    changes = []
    w = LogWatch(channel, store, game(), on_change=lambda: changes.append(1))
    w.poll()
    [c] = store.board()
    assert c.legs[0].dropoff == "Port Tressler" and changes == [1]
    assert (tmp_path / "contracts.json").is_file()
    assert w.poll() == 0 and changes == [1]  # nothing new: nothing done
    with open(log, "a", encoding="utf-8") as f:
        f.write("".join(lines[8:]))
    w.poll()
    assert not store.board() and len(store.history) == 2
    assert not list(channel.glob("*.tmp")) and sorted(p.name for p in channel.iterdir()) == [
        "Game.log"
    ]  # never writes to the log folder

    cache = tmp_path / "cache" / "LIVE"
    cache.mkdir(parents=True)
    (cache / "global.ini").write_bytes(INI)
    assert len(game_data_for(channel, tmp_path / "cache").patterns) >= 3
    assert game_data_for(None).patterns == []
    assert game_data_for(tmp_path / "PTU", tmp_path / "cache").patterns == []


def _accepted(when: str, mid: str, title: str = "Haul Cargo") -> str:
    return (
        f'<{when}> [Notice] <SHUDEvent_OnNotification> Added notification "Contract Accepted:  '
        f'{title}: " [3] to queue. New queue size: 1, MissionId: [{mid}], ObjectiveId: [] '
        "[Team_CoreGameplayFeatures][Missions][Comms]\n"
    )


def test_contracts_not_announced_at_login_go_to_the_history(tmp_path):
    """The game names every contract still held at login, all at once. One from before
    that isn't named is gone; one added by hand stays."""
    from dudecmd.contracts.live import LogWatch
    from dudecmd.contracts.model import local_id

    kept, dropped = "11111111-aaaa-4bbb-8ccc-000000000001", "22222222-aaaa-4bbb-8ccc-000000000002"
    store = ContractStore(tmp_path / "contracts.json")
    hand = local_id()
    for cid in (kept, dropped, hand):
        store.active[cid] = Contract(cid, title=cid[:4])
    channel = tmp_path / "LIVE"
    channel.mkdir()
    log = channel / "Game.log"
    log.write_text("<2026-12-02T20:00:01.000Z> Log started\n", encoding="utf-8")
    w = LogWatch(channel, store, game())
    w.poll()
    w.poll()
    assert len(store.active) == 3  # in the menu: no login yet, nothing decided
    with open(log, "a", encoding="utf-8") as f:
        f.write(_accepted("2026-12-02T20:03:00.000Z", kept))
    w.poll()
    w.poll()
    assert len(store.active) == 3  # just logged in: wait for the burst to settle
    with open(log, "a", encoding="utf-8") as f:
        f.write(_accepted("2026-12-02T20:04:30.000Z", "33333333-aaaa-4bbb-8ccc-000000000003"))
    w.poll()
    assert set(store.active) == {kept, hand, "33333333-aaaa-4bbb-8ccc-000000000003"}
    assert store.history[0].id == dropped and store.history[0].status == "gone"
    assert ContractStore(tmp_path / "contracts.json").history[0].status == "gone"


def test_a_quiet_log_settles_by_the_clock(tmp_path, monkeypatch):
    from dudecmd.contracts import live

    now = [1000.0]
    monkeypatch.setattr(live.time, "monotonic", lambda: now[0])
    store = ContractStore(tmp_path / "contracts.json")
    store.active["old"] = Contract("old")
    channel = tmp_path / "LIVE"
    channel.mkdir()
    (channel / "Game.log").write_text(
        _accepted("2026-12-02T20:03:00.000Z", "11111111-aaaa-4bbb-8ccc-000000000001"), "utf-8"
    )
    w = live.LogWatch(channel, store, game())
    w.poll()
    w.poll()
    assert "old" in store.active
    now[0] += live.SETTLE_S
    w.poll()
    assert "old" not in store.active and store.history[0].status == "gone"


def test_settings_says_what_the_log_reader_is_doing(tmp_path):
    from dudecmd.contracts.live import LogWatch, describe

    cfg = {"contracts": {"enabled": False}, "active_channel": ""}
    assert describe(cfg, None)[0].startswith("Off")
    cfg["contracts"]["enabled"] = True
    assert describe(cfg, None) == ("Choose your game folder in Settings › General first.", True)
    channel = tmp_path / "LIVE"
    channel.mkdir()
    cfg["active_channel"] = str(channel)
    w = LogWatch(channel, ContractStore(tmp_path / "c.json"), game())
    assert describe(cfg, w)[0] == "Waiting for Star Citizen to start."
    (channel / "Game.log").write_text("", "utf-8")
    assert describe(cfg, w) == ("Reading the game log. 0 contracts on the board.", False)
    w.warnings.append("contract_accepted")
    assert describe(cfg, w)[1] is True and "1 kind of line" in describe(cfg, w)[0]


def _logged(title: str, objectives=()):
    from dudecmd.gamelog.contracts import Contract as Logged

    lg = Logged("m1", title, None)
    lg.objectives.extend(objectives)
    return lg


def test_untracked_contracts_take_their_route_from_the_title(tmp_path):
    store, g = ContractStore(tmp_path / "c.json"), game()
    c = from_log(store, _logged("Senior | Stellar Large Haul | Checkmate > Ruin Station"), g)
    [leg] = c.legs
    assert (leg.pickup, leg.dropoff, leg.source["dropoff"]) == (
        "Checkmate",
        "Ruin Station",
        "title",
    )
    store = ContractStore(tmp_path / "c2.json")
    c = from_log(store, _logged("Member | Stellar Medium Haul | to Port Tressler"), g)
    assert c.legs[0].dropoff == "Port Tressler"
    from dudecmd.contracts.board import route_from_title

    assert route_from_title("Bounty | LRT (Solo Craft, Avg. Support)") == (None, None)
    assert route_from_title("Haul | from Ruin Station") == ("Ruin Station", None)


def test_pyro_red_wind_bug_routes_to_nyx_gateway(tmp_path):
    """A Pyro destination showing the pickup's station again, or a placeholder, is really
    Nyx Gateway. Marked as a guess; a hand-set value stays."""
    g = game()
    assert g.places["Nyx Gateway"] == "pyro"
    assert g.is_red_wind("Senior Hauler Needed for Direct Grade A Shipment")
    assert g.is_red_wind("Red Wind Direct Cargo Haul") and not g.is_red_wind("Covalex Haul")

    store = ContractStore(tmp_path / "c.json")
    c = from_log(store, _logged("Senior | Stellar Large Haul | Ruin Station > Ruin Station"), g)
    [leg] = c.legs
    assert (leg.pickup, leg.dropoff, leg.sureness("dropoff")) == (
        "Ruin Station",
        "Nyx Gateway",
        "guess",
    )

    store = ContractStore(tmp_path / "c2.json")
    lines = ["Deliver 0/12 SCU of Waste to ~mission(Destination)"]
    c = from_log(store, _logged("Senior Hauler Needed for Direct Grade A Shipment", lines), g)
    assert c.legs[0].dropoff == "Nyx Gateway" and c.legs[0].source["dropoff"] == "fix"

    leg = c.legs[0]
    leg.put("dropoff", "Checkmate", "sure", "hand")
    from_log(store, _logged("Senior Hauler Needed for Direct Grade A Shipment", lines), g)
    assert leg.dropoff == "Checkmate"  # the player's word stands

    store = ContractStore(tmp_path / "c3.json")  # Stanton, not Red Wind: left alone
    c = from_log(store, _logged("Haul | Port Tressler > Port Tressler"), g)
    assert c.legs[0].dropoff == "Port Tressler"


# -- your star system (F6) ----------------------------------------------------------------
def test_location_keys_name_their_star_system():
    from dudecmd.gamelog.places import system_of

    assert system_of("RR_P2_L4") == "Pyro"
    assert system_of("RR_HUR_LEO") == "Stanton"
    assert system_of("RR_ARC_L1") == "Stanton"
    assert system_of("RR_JP_PyroStanton") == "Pyro"  # Stanton Gateway is in Pyro
    assert system_of("RR_JP_StantonPyro") == "Stanton"
    assert system_of("RR_JP_NyxCastra") == "Nyx"
    assert system_of("Stanton4_NewBabbage") == "Stanton"
    assert system_of("Pyro5a_Outpost_col_m_trdpst_001") == "Pyro"
    assert system_of("Nyx_Levski") == "Nyx"
    assert system_of("Outpost_OLP_Stanton2b_Lamina") == "Stanton"
    assert system_of("AsteroidClusterBase_Nyx_Social_Keeger") == "Nyx"
    assert system_of("GrimHEX") == "Stanton"
    assert system_of("INVALID_LOCATION_ID") == ""
    assert system_of("Somewhere_Else") == ""


def test_the_log_says_which_star_system_you_are_in(tmp_path):
    from dudecmd.contracts.live import LogWatch

    channel = tmp_path / "LIVE"
    channel.mkdir()
    line = (
        "<2026-12-01T06:03:52.080Z> [Notice] <RequestLocationInventory> Player[test_player] "
        "requested inventory for Location[{}] [Team_CoreGameplayFeatures][Inventory]\n"
    )
    (channel / "Game.log").write_text(line.format("RR_HUR_LEO"), encoding="utf-8")
    store = ContractStore(tmp_path / "contracts.json")
    places = []
    w = LogWatch(channel, store, game(), contracts=False, on_place=places.append)
    w.poll()
    assert places == ["Stanton"] and w.system == "Stanton"
    with open(channel / "Game.log", "a", encoding="utf-8") as f:
        f.write(line.format("RR_ARC_L1") + line.format("RR_JP_StantonPyro"))
        f.write(line.format("RR_P2_L4") + line.format("INVALID_LOCATION_ID"))
    w.poll()
    assert places == ["Stanton", "Pyro"]  # only changes, and never a blank
    assert not (tmp_path / "contracts.json").exists()  # the board is off: nothing kept


def test_the_title_stop_and_the_objective_stop_are_one_stop(tmp_path):
    """The title names the drop-off before the objective arrives. When it does, it fills
    that stop: there's no second line with "?" cargo."""
    store, g = ContractStore(tmp_path / "c.json"), game()
    title = "Junior | Extra Small Haul | Everus Harbor > Port Tressler"
    c = from_log(store, _logged(title), g)
    assert len(c.legs) == 1 and not c.legs[0].cargo
    c = from_log(store, _logged(title, ["Deliver 0/7 SCU of Waste to Port Tressler"]), g)
    [leg] = c.legs
    assert (leg.cargo, leg.scu, leg.dropoff) == ("Waste", 7, "Port Tressler")


def test_a_saved_title_echo_is_dropped(tmp_path):
    """Boards saved with the extra "?" line lose it at the contract's next update."""
    store, g = ContractStore(tmp_path / "c.json"), game()
    title = "Junior | Extra Small Haul | to Port Tressler"
    c = from_log(store, _logged(title), g)
    extra = c.add_leg()  # the old way: the objective got a stop of its own
    extra.put("cargo", "Waste")
    extra.put("scu", 7)
    extra.put("dropoff", "Port Tressler")
    c = from_log(store, _logged(title, ["Deliver 0/7 SCU of Waste to Port Tressler"]), g)
    assert [(lg.cargo, lg.dropoff) for lg in c.legs] == [("Waste", "Port Tressler")]


def test_holding_nothing_at_login_clears_the_board(tmp_path, monkeypatch):
    """Holding no contracts, the game announces none at login. Two minutes in game with
    no announce, the old ones are gone; before then, nothing is decided."""
    from dudecmd.contracts import live

    now = [1000.0]
    monkeypatch.setattr(live.time, "monotonic", lambda: now[0])
    store = ContractStore(tmp_path / "contracts.json")
    old = "11111111-aaaa-4bbb-8ccc-000000000001"
    store.active[old] = Contract(old, title="Old")
    channel = tmp_path / "LIVE"
    channel.mkdir()
    (channel / "Game.log").write_text(
        "<2026-12-12T07:05:15.640Z> [Notice] <SHUDEvent_OnNotification> Added notification "
        '"Entered Monitored Space: " [0] to queue. New queue size: 1, MissionId: '
        "[00000000-0000-0000-0000-000000000000], ObjectiveId: []\n",
        "utf-8",
    )
    w = live.LogWatch(channel, store, game())
    w.poll()
    w.poll()
    assert store.active  # just in game: the burst may still come
    now[0] += live.NO_BURST_S
    w.poll()
    assert not store.active and store.history[0].status == "gone"


def test_the_contract_name_gives_a_cargo_guess(tmp_path):
    """The game's own name for a hauling contract names its cargo: a guess for a stop
    the log said nothing about. A mixed load, or a name with no cargo, gives none. The
    objective, when it comes, still lands on that same stop."""
    from dudecmd.contracts.board import template_cargo
    from dudecmd.gamelog import ContractTracker, Parser

    cargo = {"Stims", "Waste", "Carbon", "Quantum Fuel"}
    assert template_cargo("HaulCargo_AToB_Processed_Stims_Stanton1_SmallGrade2", cargo) == "Stims"
    assert template_cargo("HaulCargo_AToB_Waste_Waste_Stanton1_SmallGrade", cargo) == "Waste"
    mixed = "HaulCargo_AToB_Processed_Mixed_QTFuelHydroFuelShipAmmo_Stanton1_SmallGrade"
    assert template_cargo(mixed, cargo) == ""
    assert template_cargo("HH_Pyro_RegionC_LRT_Criminals_KillShip", cargo) == ""
    mid = "2ba5510f-1111-4222-8333-444455556666"
    lines = [
        f"<2026-12-12T06:30:08.700Z> [Notice] <CLocalMissionPhaseMarker::CreateMarker> "
        f"Creating objective marker: missionId [{mid}], generator name [HaulCargo], contract "
        "[HaulCargo_AToB_Processed_Stims_Stanton1_SmallGrade2], contractDefinitionId[x]\n",
        _accepted(
            "2026-12-12T06:30:08.754Z", mid, "Junior | Small Haul | Everus Harbor > Port Tressler"
        ),
    ]
    parser, tracker = Parser(), ContractTracker()
    for e in parser.feed_all(lines):
        tracker.feed(e)
    logged = tracker.contracts[mid]
    assert logged.template.endswith("Stims_Stanton1_SmallGrade2")
    store = ContractStore(tmp_path / "contracts.json")
    g = game()
    g.cargo |= {"Stims"}
    c = from_log(store, logged, g)
    lg = c.legs[0]
    assert (lg.cargo, lg.sureness("cargo"), lg.scu) == ("Stims", "guess", None)


def test_an_hour_with_the_game_closed_empties_the_board(tmp_path):
    """The game closed over an hour: the server dropped what the player held. Reading
    the old log again doesn't bring contracts back; the game naming one after the player
    is back does."""
    from datetime import UTC, datetime, timedelta

    from dudecmd.contracts import live

    held, other = "11111111-aaaa-4bbb-8ccc-000000000001", "22222222-aaaa-4bbb-8ccc-000000000002"
    store = ContractStore(tmp_path / "contracts.json")
    for cid in (held, other):
        store.active[cid] = Contract(cid, title=cid[:4])
    seen = datetime.now(UTC) - timedelta(hours=2)
    store.game_seen = seen.isoformat()
    store.save()
    channel = tmp_path / "LIVE"
    channel.mkdir()
    old = (seen - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    (channel / "Game.log").write_text(_accepted(old, held), "utf-8")
    w = live.LogWatch(channel, store, game())
    w.poll()
    assert not store.active  # the old log's accept doesn't count
    assert {c.status for c in store.history} == {"away"}
    back = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    with open(channel / "Game.log", "a", encoding="utf-8") as f:
        f.write(_accepted(back, held))
    w.poll()
    assert set(store.active) == {held}  # named again now: still held


def test_under_an_hour_away_keeps_the_board(tmp_path):
    from datetime import UTC, datetime, timedelta

    from dudecmd.contracts import live

    store = ContractStore(tmp_path / "contracts.json")
    store.active["11111111-aaaa-4bbb-8ccc-000000000001"] = Contract(
        "11111111-aaaa-4bbb-8ccc-000000000001"
    )
    store.game_seen = (datetime.now(UTC) - timedelta(minutes=20)).isoformat()
    channel = tmp_path / "LIVE"
    channel.mkdir()
    (channel / "Game.log").write_text("<2026-12-02T20:00:01.000Z> Log started\n", "utf-8")
    live.LogWatch(channel, store, game()).poll()
    assert store.active


def test_armistice_zones_from_the_log(tmp_path):
    """Entering and leaving an armistice zone, only on a change; a new session starts
    out of one again (the game doesn't always say so for the zone you spawn in)."""
    channel = tmp_path / "LIVE"
    from dudecmd.contracts.live import LogWatch

    channel.mkdir()
    line = (
        "<2026-12-01T06:0{}:00.000Z> [Notice] <SHUDEvent_OnNotification> Added notification "
        '"{} Armistice Zone - Combat Prohibited: " [1] to queue. New queue size: 1, '
        "MissionId: [00000000-0000-0000-0000-000000000000], ObjectiveId: [] "
        "[Team_CoreGameplayFeatures][Missions][Comms]\n"
    )
    log = channel / "Game.log"
    log.write_text(line.format(1, "Entering") + line.format(2, "Entering"), encoding="utf-8")
    seen = []
    w = LogWatch(channel, ContractStore(tmp_path / "c.json"), game(), on_armistice=seen.append)
    w.poll()
    assert seen == [True] and w.armistice
    with open(log, "a", encoding="utf-8") as f:
        f.write(line.format(3, "Leaving"))
    w.poll()
    assert seen == [True, False]
    with open(log, "a", encoding="utf-8") as f:
        f.write(line.format(4, "Entering"))
    w.poll()
    log.write_text("", encoding="utf-8")  # the game started again: a new log
    w.poll()
    assert seen == [True, False, True, False] and not w.armistice


def test_a_hangar_you_were_just_given(tmp_path):
    """By the log's own time, so an old one isn't taken for news when NOVA opens."""
    from dudecmd.contracts.live import LogWatch

    channel = tmp_path / "LIVE"
    channel.mkdir()
    (channel / "Game.log").write_text(
        "<2026-12-01T06:01:00.000Z> [Notice] <SHUDEvent_OnNotification> Added notification "
        '"Hangar Request Completed: " [1] to queue. New queue size: 1\n',
        "utf-8",
    )
    w = LogWatch(channel, ContractStore(tmp_path / "c.json"), game())
    given = datetime(2026, 12, 1, 6, 1, tzinfo=UTC)
    assert not w.hangar_given(given)
    w.poll()
    assert w.hangar_given(given + timedelta(seconds=60))
    assert not w.hangar_given(given + timedelta(minutes=10))
    assert not w.hangar_given()


def test_a_cargo_total_with_an_unknown_leg_is_unknown():
    """12 SCU known plus one leg the game didn't log is not "12 SCU": a part never
    passes for the whole. A guessed cargo stays a guess."""
    a = _contract("1", "Covalex A", ("Quartz", 12, "Brookfield", "Waukesha"))
    b = _contract("2", "Covalex B", ("Quartz", None, "Milwaukee", "Waukesha"))
    c = _contract("3", "Covalex C", ("Waste", 4, "Milwaukee", "Waukesha"))
    c.legs[0].sure["cargo"] = "guess"
    lines = by_cargo([a, b, c])
    assert [(x.cargo, x.scu, x.guess) for x in lines] == [
        ("Waste", 4, True),
        ("Quartz", None, False),
    ]
    assert lines[1].leg_ids == [a.legs[0].id, b.legs[0].id]
