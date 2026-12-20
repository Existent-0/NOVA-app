"""Keybind Builder (spec Epic B, B1): answers, the plan, and the pages (Qt offscreen)."""

from __future__ import annotations

import copy
import os

import pytest

from dudecmd.binds import builder as B
from dudecmd.binds.combo import Combo
from dudecmd.binds.session import BindSession
from dudecmd.binds.situations import Situations
from dudecmd.importer.model import STATUS_READY, STATUS_UNBOUND, Action, Bind

FLIGHT = "spaceship_movement"


def _kb(text: str) -> Bind:
    c = Combo.parse(text)
    return Bind("keyboard", 1, c.key, sorted(c.modifiers))


def _act(aid: str, *binds: Bind, label: str = "") -> Action:
    amap, _, name = aid.partition("/")
    return Action(
        id=aid,
        action_map=amap,
        name=name,
        category="Flight",
        category_group="FLIGHT",
        label=label or name.replace("_", " ").title(),
        label_key="@" + name,
        description="",
        activation_mode="press",
        binds=list(binds),
        status=STATUS_READY if binds else STATUS_UNBOUND,
    )


DEFAULTS = {
    f"{FLIGHT}/v_strafe_forward": "w",
    f"{FLIGHT}/v_strafe_back": "s",
    f"{FLIGHT}/v_toggle_landing_system": "n",
    f"{FLIGHT}/v_space_brake": "x",
    "spaceship_general/v_flightready": "ralt+r",
}
UNBOUND = [
    f"{FLIGHT}/v_deploy_landing_system",
    f"{FLIGHT}/v_retract_landing_system",
    f"{FLIGHT}/v_vtol_on",
    f"{FLIGHT}/v_vtol_off",
    "spaceship_general/v_open_all_doors",
]


def _game(mine: dict[str, str]) -> tuple[list[Action], list[Action]]:
    base = [_act(aid, _kb(k)) for aid, k in DEFAULTS.items()]
    base.append(_act("spaceship_quantum/v_toggle_qdrive_engagement", Bind("mouse", 1, "mouse1")))
    base += [_act(aid) for aid in UNBOUND]
    base.append(_act("debug/hidden_thing"))
    base[-1].label_key = ""  # hidden in the game's menu: never bound
    actions = copy.deepcopy(base)
    for a in actions:
        if a.id in mine:
            a.binds = [_kb(mine[a.id])] if mine[a.id] else []
    return actions, base


@pytest.fixture
def make_session(tmp_path):
    def make(mine: dict[str, str] | None = None, extra: tuple = ()) -> BindSession:
        actions, base = _game(mine or {})
        actions += copy.deepcopy(list(extra))
        base += list(extra)
        config = {"push_to_talk": {"triggers": ["capslock"]}, "behavior": {"abort_hotkeys": []}}
        return BindSession(tmp_path / "LIVE", actions, base, config)

    return make


@pytest.fixture(scope="module")
def data():
    return Situations.load()


def _answers(goal, situations=("ship_flight",), **kw) -> B.Answers:
    return B.Answers(goal=goal, setup=B.KBM, situations=list(situations), **kw)


def test_answers_round_trip_through_the_config():
    a = _answers(B.IMPROVE, choices={"x/y": B.BOTH}, rest={"ship_flight": B.SUGGEST_REST})
    a.set_pick("a/b", B.OWN, Combo.parse("lalt+k"))
    a.page = "RestPage"
    cfg = {}
    a.to_config(cfg)
    back = B.Answers.from_config(cfg)
    assert back == a
    assert back.pick("a/b") == (B.OWN, Combo.parse("lalt+k"))
    B.clear(cfg)
    assert B.Answers.from_config(cfg).empty()


def test_essentials_show_now_and_default(make_session, data):
    s = make_session({f"{FLIGHT}/v_space_brake": "b"})
    es = {e.action.id: e for e in B.essentials(s, data.get("ship_flight"))}
    brake = es[f"{FLIGHT}/v_space_brake"]
    assert (brake.now, brake.default, brake.same_as_default) == ("B", "X", False)
    qt = es["spaceship_quantum/v_toggle_qdrive_engagement"]
    assert qt.now == "Left Mouse" and not qt.can_change


def test_fresh_puts_changed_keys_back_and_improve_keeps_them(make_session, data):
    s = make_session({f"{FLIGHT}/v_space_brake": "b"})
    fresh = B.plan(s, data, _answers(B.FRESH))
    assert [(p.action.name, p.old, p.new, p.why) for p in fresh] == [
        ("v_space_brake", "B", "X", "Default")
    ]
    assert B.plan(s, data, _answers(B.IMPROVE)) == []


def test_an_unbound_essential_gets_a_free_key(make_session, data):
    s = make_session({f"{FLIGHT}/v_space_brake": ""})
    planned = B.plan(s, data, _answers(B.IMPROVE))
    assert len(planned) == 1 and planned[0].why == "Suggested"
    assert planned[0].combo is not None and s.reserved.suggestable(planned[0].combo)


def test_your_own_key_and_its_clash(make_session, data):
    s = make_session()
    a = _answers(B.IMPROVE)
    a.set_pick(f"{FLIGHT}/v_space_brake", B.OWN, Combo.parse("n"))  # landing gear has N
    planned = B.plan(s, data, a)
    assert planned[0].new == "N"
    assert B.check(s, planned) == {}  # sharing a key is allowed: a warning, not a block
    assert B.shared(s, planned) == {f"{FLIGHT}/v_space_brake": ["V Toggle Landing System"]}
    # Moving landing gear off N in the same plan frees it.
    a.set_pick(f"{FLIGHT}/v_toggle_landing_system", B.OWN, Combo.parse("j"))
    assert B.shared(s, B.plan(s, data, a)) == {}


def test_both_puts_the_on_and_off_pair_on_the_voice_layer(make_session, data):
    s = make_session()
    a = _answers(B.IMPROVE, choices={f"{FLIGHT}/v_vtol_toggle": B.BOTH})
    planned = B.plan(s, data, a)
    names = {p.action.name: p for p in planned}
    deploy, retract = names["v_vtol_on"], names["v_vtol_off"]
    assert deploy.why == retract.why == "Voice & Macro Pad"
    assert deploy.combo != retract.combo
    assert deploy.combo.modifiers and retract.combo.modifiers
    assert B.check(s, planned) == {}


def test_separate_is_for_hands_and_one_button_adds_nothing(make_session, data):
    s = make_session()
    sep = B.plan(s, data, _answers(B.IMPROVE, choices={f"{FLIGHT}/v_vtol_toggle": B.SEPARATE}))
    assert {p.action.name for p in sep} == {"v_vtol_on", "v_vtol_off"}
    assert all(p.why == "Suggested" for p in sep)
    one = B.plan(s, data, _answers(B.IMPROVE, choices={f"{FLIGHT}/v_vtol_toggle": B.TOGGLE}))
    assert one == []


def test_suggest_the_rest_binds_shown_actions_only_and_never_twice(make_session, data):
    s = make_session()
    planned = B.plan(s, data, _answers(B.IMPROVE, rest={"ship_flight": B.SUGGEST_REST}))
    names = {p.action.name for p in planned}
    assert names == {a.rpartition("/")[2] for a in UNBOUND}
    assert "hidden_thing" not in names
    combos = [p.combo for p in planned]
    assert len(set(combos)) == len(combos)
    # The plan leaves the session as it was: nothing counts as taken until it's applied.
    assert all(s.occupancy.is_free(c, FLIGHT, s.contexts) for c in combos)


def test_a_voice_set_skips_the_essentials_and_binds_every_gap(make_session, data):
    s = make_session({f"{FLIGHT}/v_space_brake": "b"})
    planned = B.plan(s, data, _answers(B.VOICE_SET))
    assert {p.why for p in planned} == {"Voice & Macro Pad"}
    assert "v_space_brake" not in {p.action.name for p in planned}
    assert len(planned) == len(UNBOUND)


def test_changes_are_keyboard_rebinds(make_session, data):
    s = make_session({f"{FLIGHT}/v_space_brake": "b"})
    (p,) = B.plan(s, data, _answers(B.FRESH))
    c = p.change()
    assert (c.action_map, c.action, c.combo, c.device) == (
        FLIGHT,
        "v_space_brake",
        Combo.parse("x"),
        "keyboard",
    )


# -- the pages --
@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _builder(session, config=None):
    from dudecmd.ui.keybind_builder import KeybindBuilder

    return KeybindBuilder(session, config if config is not None else {})


def _start(w, goal: str) -> None:
    """Picks how to start on the first page and goes on."""
    from dudecmd.ui.keybind_builder import GOALS
    from dudecmd.ui.widgets.builder import ChoiceCard

    i = [g for g, _t, _d in GOALS].index(goal)
    w.page().findChildren(ChoiceCard)[i].click()
    w.next()


def _past_file(w) -> None:
    """Your Keybinds asks which: the ones you use now, as they are."""
    from dudecmd.ui.keybind_builder import FilePage

    if isinstance(w.page(), FilePage):
        w.next()


def _menu(items: list) -> dict:
    """A stick row's menu, by its words."""
    return {item[0]: item[1] for item in items if item is not None}


def _only(w, title: str) -> None:
    """Ticks just the one part of the game on the Situations page."""
    from dudecmd.ui.widgets.builder import ChoiceCard

    for c in w.page().findChildren(ChoiceCard):
        if c.isChecked() != (c.title.text() == title):
            c.click()


def _to_review(w) -> None:
    from dudecmd.ui.keybind_builder import ReviewPage

    for _ in range(80):
        if isinstance(w.page(), ReviewPage):
            return
        assert w.next_btn.isEnabled(), type(w.page()).__name__
        w.next()
    raise AssertionError("never reached the review")


def test_builder_footer_order(qapp, make_session):
    w = _builder(make_session())
    foot = w.layout().itemAt(w.layout().count() - 1).layout()
    buttons = [foot.itemAt(i).widget() for i in range(foot.count()) if foot.itemAt(i).widget()]
    assert [b.text() for b in buttons] == ["Skip", "Back", "Next", "Cancel"]


def test_builder_next_waits_for_an_answer(qapp, make_session):
    from dudecmd.ui.keybind_builder import GoalPage

    w = _builder(make_session())
    assert (
        isinstance(w.page(), GoalPage) and w.step.text() == "Step 1"
    )  # the route comes later: no total yet
    assert not w.next_btn.isEnabled()
    from dudecmd.ui.widgets.builder import ChoiceCard

    cards = w.page().findChildren(ChoiceCard)
    assert len(cards) == 3  # the defaults, a blank slate, or your keybinds
    cards[2].click()
    assert w.answers.goal == B.BASE and w.next_btn.isEnabled()


def test_builder_has_one_primary_per_page(qapp, make_session):
    from PySide6.QtWidgets import QPushButton

    w = _builder(make_session())
    for page in w.pages:
        assert not [b for b in page.findChildren(QPushButton) if b.objectName() == "primary"]
    assert w.next_btn.objectName() == "primary"


def test_builder_walks_to_the_review_and_remembers(qapp, make_session, data):
    from dudecmd.ui.keybind_builder import (
        EssentialsPage,
        ReviewPage,
        SetupPage,
        SituationsPage,
    )
    from dudecmd.ui.widgets.builder import ChoiceCard

    config = {}
    s = make_session({f"{FLIGHT}/v_space_brake": "b"})
    w = _builder(s, config)
    w.page().findChildren(ChoiceCard)[0].click()  # The Game's Defaults
    w.next()
    assert isinstance(w.page(), SetupPage)
    setup = w.page().findChildren(ChoiceCard)
    assert all(c.isEnabled() for c in setup[:5]) and not setup[5].isEnabled()  # gamepad later
    setup[0].click()
    w.next()
    assert isinstance(w.page(), SituationsPage)
    _only(w, "Ship Flight")
    w.next()
    assert isinstance(w.page(), EssentialsPage)
    assert config["builder"]["page"] == "essentials:ship_flight"
    titles = [p.title for p in w.pages]
    assert titles[-1] == "Review" and "Toggle or Separate Keys?" not in titles  # on the rows
    while not isinstance(w.page(), ReviewPage):
        w.next()
    assert w.next_btn.text() == "Apply" and w.next_btn.isEnabled()
    assert ("v_space_brake", Combo.parse("x")) in [(c.action, c.combo) for c in w.changes()]
    # Closed and opened again: back where it was.
    again = _builder(s, config)
    assert isinstance(again.page(), ReviewPage)
    assert again.answers.goal == B.TOTAL


def test_esc_asks_only_with_answers(qapp, make_session, monkeypatch):
    import dudecmd.ui.widgets.confirm as confirm

    asked = []
    monkeypatch.setattr(confirm, "confirm", lambda *a, **k: asked.append(a) or False)
    w = _builder(make_session())
    w.show()
    w.reject()
    assert not asked and not w.isVisible()
    w = _builder(make_session(), {"builder": {"goal": B.BASE}})
    w.show()
    w.reject()
    assert asked and w.isVisible()
    w.hide()


def test_apply_writes_exactly_what_the_review_showed(make_channel, tmp_path, monkeypatch):
    """End to end on the sample channel: plan, apply directly, read the file back."""
    import json
    import xml.etree.ElementTree as ET

    from dudecmd.binds.session import DIRECT
    from dudecmd.importer.actionmaps import parse_actionmaps

    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    folder = tmp_path / "data"
    folder.mkdir()
    (folder / "situations.json").write_text(
        json.dumps(
            {
                "situations": [
                    {"id": "ship", "name": "Ship", "maps": ["ship_general"]},
                    {"id": "foot", "name": "On Foot", "maps": ["on_foot"]},
                ],
                "left_out": ["debug"],
            }
        )
    )
    (folder / "essentials.json").write_text(
        json.dumps({"essentials": {"ship": ["ship_general/v_toggle_gear"]}, "choices": []})
    )
    data = Situations.load(folder)
    config = {"push_to_talk": {"triggers": ["capslock"]}, "behavior": {"abort_hotkeys": []}}
    s = BindSession.build(make_channel(), config, cache_root=tmp_path / "cache")
    a = _answers(B.IMPROVE, situations=["ship"], rest={"ship": B.SUGGEST_REST})
    a.set_pick("ship_general/v_toggle_gear", B.OWN, Combo.parse("lalt+np_7"))
    planned = B.plan(s, data, a)
    assert planned and B.check(s, planned) == {}
    shown = {(p.action.action_map, p.action.name): p.combo for p in planned}

    out = s.apply([p.change() for p in planned], DIRECT, "Builder", game_running=False)
    assert out.how == DIRECT and out.result.backup.exists()
    after = parse_actionmaps(ET.fromstring(s.actionmaps.read_bytes()))
    written = {
        slot: Combo.from_bind(r.bind)
        for slot, rebinds in after.rebinds.items()
        if slot in shown
        for r in rebinds
        if r.device == "keyboard" and r.bind is not None
    }
    assert written == shown
    assert s.undo(out, [p.change() for p in planned], game_running=False)


# -- B2: a whole group on one layer --
EMOTES = ["player_emotes/emote_wave", "player_emotes/emote_salute", "player_emotes/emote_dance"]


@pytest.fixture
def emote_session(tmp_path):
    actions, base = _game({})
    extra = [_act(aid, label=aid.rsplit("_", 1)[1].title()) for aid in EMOTES]
    extra.append(_act("player_emotes/emote_cs_yes", _kb("np_4"), label="Yes"))
    config = {"push_to_talk": {"triggers": ["capslock"]}, "behavior": {"abort_hotkeys": []}}
    return BindSession(tmp_path / "LIVE", actions + copy.deepcopy(extra), base + extra, config)


def test_a_group_goes_on_one_layer_in_key_order(emote_session, data):
    s = emote_session
    acts = B.group_actions(s, data, "emotes")
    assert [a.id for a in acts] == EMOTES  # the one with a key keeps it
    layers = B.layers_for(s, acts)
    assert layers and all(len(x.modifiers) >= 2 for x in layers)
    assert all(m.startswith("r") for m in layers[0].modifiers)  # right-hand first
    a = B.Answers(goal=B.GROUP, group="emotes", layer=layers[1].text)
    planned = B.plan(s, data, a)
    assert [p.action.id for p in planned] == EMOTES
    assert {p.combo.modifiers for p in planned} == {layers[1].modifiers}
    assert len({p.combo for p in planned}) == 3 and B.check(s, planned) == {}
    assert not any(p.combo.key.startswith("f") and p.combo.key[1:].isdigit() for p in planned)


def test_voice_phrases_skip_taken_and_close_ones(emote_session, data):
    s = emote_session
    planned = B.plan(s, data, B.Answers(goal=B.GROUP, group="emotes", layer="rctrl+ralt"))
    assert B.voice_phrases(planned, {}) == {
        "player_emotes/emote_wave": "wave",
        "player_emotes/emote_salute": "salute",
        "player_emotes/emote_dance": "dance",
    }
    taken = B.voice_phrases(planned, {"c1": ["salute"]})
    assert "player_emotes/emote_salute" not in taken and len(taken) == 2


def test_offer_voice_commands_adds_one_each(qapp, emote_session, data, monkeypatch):
    import dudecmd.ui.widgets.confirm as confirm
    from dudecmd.store.commands import CommandSet
    from dudecmd.ui.keybind_builder import offer_voice_commands

    class Service:
        config = {"recognition": {"fillers": []}}
        commands = CommandSet()
        changed = 0

        def commands_changed(self):
            Service.changed += 1

    svc = Service()
    svc.commands.add("player_emotes/emote_wave", ["say hello"])  # has one: left alone
    planned = B.plan(
        emote_session, data, B.Answers(goal=B.GROUP, group="emotes", layer="rctrl+ralt")
    )
    monkeypatch.setattr(confirm, "confirm", lambda *a, **k: False)
    assert offer_voice_commands(None, svc, planned) == 0 and not Service.changed
    monkeypatch.setattr(confirm, "confirm", lambda *a, **k: True)
    assert offer_voice_commands(None, svc, planned) == 2
    assert svc.commands.for_action("player_emotes/emote_salute").phrases == ["salute"]
    assert svc.commands.for_action("player_emotes/emote_wave").phrases == ["say hello"]
    assert Service.changed == 1


# -- B5: import a layout file --
def _layout(path, body: str, sticks: dict[int, str] | None = None) -> str:
    guid = "{0200231D-0000-0000-0000-504944564944}"
    opts = "".join(
        f'<options type="joystick" instance="{i}" Product="{p} {guid}"/>'
        for i, p in (sticks or {}).items()
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '<ActionMaps version="1" optionsVersion="2" rebindVersion="2" profileName="t">'
        f'<CustomisationUIHeader label="t"/>{opts}{body}</ActionMaps>'
    )
    return str(path)


def _rb(amap: str, name: str, *inputs: str) -> str:
    rbs = "".join(f'<rebind input="{i}"/>' for i in inputs)
    return f'<actionmap name="{amap}"><action name="{name}">{rbs}</action></actionmap>'


@pytest.fixture
def import_session(tmp_path):
    from dudecmd.importer.channel import ACTIONMAPS_REL

    actions, base = _game({f"{FLIGHT}/v_toggle_landing_system": "j"})
    for a in actions:
        if a.id == f"{FLIGHT}/v_toggle_landing_system":
            a.binds[0].source = "user"
    ch = tmp_path / "LIVE"
    am = ch / ACTIONMAPS_REL
    am.parent.mkdir(parents=True, exist_ok=True)
    am.write_text(
        '<ActionMaps><ActionProfiles profileName="default">'
        '<options type="joystick" instance="1" Product="Pedals"/>'
        '<options type="joystick" instance="2" Product="VKB Gladiator R"/>'
        "</ActionProfiles></ActionMaps>"
    )
    config = {"push_to_talk": {"triggers": ["capslock"]}, "behavior": {"abort_hotkeys": []}}
    return BindSession(ch, actions, base, config)


def test_layout_files_and_names(tmp_path):
    from dudecmd.binds import layout_import as L

    p = _layout(tmp_path / "m" / "layout_my_hosas_exported.xml", "")
    assert L.layout_name(p) == "my hosas"
    assert L.layout_files(tmp_path / "m") == [tmp_path / "m" / "layout_my_hosas_exported.xml"]
    bad = tmp_path / "m" / "notes.xml"
    bad.write_text("<Profile/>")
    with pytest.raises(L.LayoutError, match="isn't a Star Citizen layout"):
        L.read_layout(bad)
    bad.write_text("<ActionMaps")
    with pytest.raises(L.LayoutError, match="couldn't be read"):
        L.read_layout(bad)


def test_sticks_match_by_name_not_number():
    from dudecmd.binds import layout_import as L
    from dudecmd.importer.model import Device

    theirs = [Device("joystick", 1, "VKB Gladiator R"), Device("joystick", 2, "Throttle")]
    mine = [Device("joystick", 1, "Pedals"), Device("joystick", 2, "VKB Gladiator R")]
    assert L.match_sticks(theirs, mine) == ({1: 2}, [2])


def test_incoming_by_situation(import_session, data, tmp_path):
    from dudecmd.binds import layout_import as L

    body = (
        _rb(FLIGHT, "v_space_brake", "kb1_b", "js1_y")
        + _rb(FLIGHT, "v_strafe_back", "kb1_ ")
        + _rb(FLIGHT, "v_strafe_forward", "js1_button5")
        + _rb(FLIGHT, "v_gone_from_the_game", "kb1_k")
        + _rb("debug", "something", "kb1_k")
    )
    parsed = L.read_layout(_layout(tmp_path / "l.xml", body, {1: "VKB Gladiator R"}))
    s = import_session
    inc = L.incoming(s, data, parsed, L.sticks_for(s, parsed, B.Answers()))
    rows = {(p.action.name, p.device, p.instance): p for p in inc.by_situation["ship_flight"]}
    brake = rows[("v_space_brake", "keyboard", 1)]
    assert (brake.old, brake.new, brake.why) == ("X", "B", B.FROM_FILE)
    back = rows[("v_strafe_back", "keyboard", 1)]
    assert back.combo is None and back.old == "S"
    # Stick 1 in the file is the player's stick 2 (same name).
    fwd = rows[("v_strafe_forward", "joystick", 2)]
    assert fwd.new == "Stick 2: Button 5"
    assert fwd.change().input_text == "js2_button5"
    # Landing gear was moved to J by the player and the file doesn't list it: default back.
    gear = rows[("v_toggle_landing_system", "keyboard", 1)]
    assert (gear.old, gear.new, gear.why) == ("J", "N", "Default")
    assert (inc.skipped["axis"], inc.skipped["gone"], inc.skipped["other"]) == (1, 1, 1)
    assert ("v_space_brake", "joystick", 2) not in rows  # axes wait for a later update


def test_import_takes_only_the_picked_situations(import_session, data, tmp_path):
    path = _layout(tmp_path / "l.xml", _rb(FLIGHT, "v_space_brake", "kb1_b"))
    a = B.Answers(goal=B.IMPORT, layout=path, take=[])
    assert B.plan(import_session, data, a) == []
    a.take = ["ship_flight"]
    planned = B.plan(import_session, data, a)
    assert {p.action.name for p in planned} == {"v_space_brake", "v_toggle_landing_system"}
    assert B.check(import_session, planned) == {}


def test_builder_your_keybinds_from_a_file_walk(qapp, import_session, tmp_path):
    from dudecmd.binds.session import MAPPINGS_REL
    from dudecmd.ui.keybind_builder import FilePage, SetupPage, SticksPage
    from dudecmd.ui.widgets.builder import ChoiceCard

    _layout(
        import_session.channel / MAPPINGS_REL / "layout_hosas_exported.xml",
        _rb(FLIGHT, "v_space_brake", "kb1_b") + _rb(FLIGHT, "v_afterburner", "js1_button5"),
        {1: "Some Other Stick"},
    )
    w = _builder(import_session)
    w.stick_hub = FakeHub([])
    _start(w, B.BASE)
    assert isinstance(w.page(), SetupPage)
    w.page().findChildren(ChoiceCard)[0].click()  # Keyboard & Mouse
    w.next()
    assert isinstance(w.page(), FilePage) and w.next_btn.isEnabled()  # yours as they are
    now, hosas = w.page().findChildren(ChoiceCard)
    assert now.isChecked() and hosas.title.text() == "hosas"
    hosas.click()
    w.next()
    assert not isinstance(w.page(), SticksPage)  # a keyboard run takes no stick binds
    _only(w, "Ship Flight")
    w.next()
    _to_review(w)
    got = {(c.action, c.device) for c in w.changes()}
    assert ("v_space_brake", "keyboard") in got
    assert ("v_afterburner", "joystick") not in got  # the file's stick binds stay out


def test_import_apply_end_to_end(make_channel, tmp_path, monkeypatch):
    import json
    import xml.etree.ElementTree as ET

    from dudecmd.binds.session import DIRECT
    from dudecmd.importer.actionmaps import parse_actionmaps

    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    folder = tmp_path / "data"
    folder.mkdir()
    (folder / "situations.json").write_text(
        json.dumps({"situations": [{"id": "ship", "name": "Ship", "maps": ["ship_general"]}]})
    )
    (folder / "essentials.json").write_text(json.dumps({"essentials": {}}))
    data = Situations.load(folder)
    config = {"push_to_talk": {"triggers": ["capslock"]}, "behavior": {"abort_hotkeys": []}}
    s = BindSession.build(make_channel(), config, cache_root=tmp_path / "cache")
    path = _layout(tmp_path / "l.xml", _rb("ship_general", "v_eject", "kb1_lalt+np_9"))
    planned = B.plan(s, data, B.Answers(goal=B.IMPORT, layout=path, take=["ship"]))
    assert planned
    out = s.apply([p.change() for p in planned], DIRECT, "Import", game_running=False)
    after = parse_actionmaps(ET.fromstring(s.actionmaps.read_bytes()))
    got = after.rebinds[("ship_general", "v_eject")]
    assert any(r.bind and r.bind.input == "np_9" and r.bind.modifiers == ["lalt"] for r in got)
    assert out.result.backup.exists()


def test_another_file_loads_anew(qapp, import_session):
    from dudecmd.binds.session import MAPPINGS_REL
    from dudecmd.ui.keybind_builder import SituationsPage
    from dudecmd.ui.widgets.builder import ChoiceCard

    m = import_session.channel / MAPPINGS_REL
    _layout(m / "layout_a_exported.xml", _rb(FLIGHT, "v_space_brake", "kb1_b"))
    _layout(m / "layout_b_exported.xml", _rb(FLIGHT, "v_space_brake", "kb1_v"))
    w = _builder(import_session)
    _start(w, B.BASE)
    w.page().findChildren(ChoiceCard)[0].click()  # Keyboard & Mouse
    w.next()
    files = {c.title.text(): c for c in w.page().findChildren(ChoiceCard)}
    files["a"].click()
    w.next()
    assert isinstance(w.page(), SituationsPage)
    w.previous()
    files["b"].click()
    w.next()
    _only(w, "Ship Flight")
    w.next()
    _to_review(w)
    assert any(p.new == "V" for p in w.planned())
    assert not any(p.new == "B" for p in w.planned())


# -- which stick is which, by pressing a button on it --
DI = "-0000-0000-0000-504944564944"


def test_ids_from_sdl_and_the_game():
    from dudecmd.binds import devices as D

    assert D.sdl_ids("0300f80034120000adbe000000000000") == (0x1234, 0xBEAD)
    assert D.game_ids(f"vJoy Device  {{BEAD1234{DI}}}") == (0x1234, 0xBEAD)
    assert D.sdl_ids("not a guid") is None
    assert D.game_ids("Keyboard") is None


def test_a_press_finds_the_games_stick(tmp_path):
    from dudecmd.binds import devices as D

    am = tmp_path / "actionmaps.xml"
    am.write_text(
        "<ActionMaps><ActionProfiles>"
        f'<options type="joystick" instance="1" Product="Pedals {{01002FFF{DI}}}"/>'
        f'<options type="joystick" instance="2" Product="vJoy Device  {{BEAD1234{DI}}}"/>'
        f'<options type="joystick" instance="3" Product="vJoy Device  {{BEAD1234{DI}}}"/>'
        "</ActionProfiles></ActionMaps>"
    )
    game = D.game_sticks(am)
    assert [g.instance for g in game] == [1, 2, 3] and game[0].name == "Pedals"
    vjoy = "0300f80034120000adbe000000000000"
    pedals = "0300f800ff2f00000001000000000000"
    sdl = [D.SdlStick(vjoy, 1, "vJoy Device"), D.SdlStick(vjoy, 2, "vJoy Device"),
           D.SdlStick(pedals, 1, "Pedals")]  # fmt: skip
    m = D.game_stick_for(sdl[2], sdl, game)
    assert (m.stick.instance, m.assumed) == (1, False)
    m = D.game_stick_for(sdl[1], sdl, game)
    assert (m.stick.instance, m.assumed) == (3, True)  # twins: paired in order, and said so
    other = D.SdlStick("03000000aaaa0000bbbb000000000000", 1, "Throttle")
    assert D.game_stick_for(other, sdl + [other], game) is None


class FakeHub:
    def __init__(self, sticks):
        from dudecmd.triggers.joystick import DeviceTable

        self.error = None
        self.input_listeners = []
        self.axis_listeners = []
        self.table = DeviceTable()
        for i, (guid, name) in enumerate(sticks):
            self.table.add(i, guid, name)

    def add_input_listener(self, fn):
        self.input_listeners.append(fn)

    def remove_input_listener(self, fn):
        self.input_listeners.remove(fn)

    @property
    def listeners(self):
        return self.input_listeners

    def add_axis_listener(self, fn):
        self.axis_listeners.append(fn)

    def remove_axis_listener(self, fn):
        self.axis_listeners.remove(fn)

    def move(self, index, axis, *values):
        guid, name, _ = self.table.devices[index]
        for v in values:
            for fn in list(self.axis_listeners):
                fn((guid, self.table.occurrence(index), name), axis, v)

    def press(self, index, token="button1"):
        guid, name, _ = self.table.devices[index]
        for fn in list(self.input_listeners):
            fn((guid, self.table.occurrence(index), name), token, True)


def test_which_stick_is_which_by_pressing(qapp, import_session):
    from dudecmd.binds.session import MAPPINGS_REL
    from dudecmd.ui.keybind_builder import SticksPage
    from dudecmd.ui.widgets.builder import ChoiceCard

    s = import_session
    s.actionmaps.write_text(
        "<ActionMaps><ActionProfiles>"
        f'<options type="joystick" instance="1" Product="VKB Gladiator L {{0200231D{DI}}}"/>'
        f'<options type="joystick" instance="2" Product="VKB Gladiator R {{0201231D{DI}}}"/>'
        "</ActionProfiles></ActionMaps>"
    )
    _layout(
        s.channel / MAPPINGS_REL / "layout_friend_exported.xml",
        _rb(FLIGHT, "v_space_brake", "js1_button3") + _rb(FLIGHT, "v_strafe_back", "js2_button4"),
        {1: "Virpil Alpha R", 2: "Virpil Alpha L"},
    )
    hub = FakeHub([("030000001d2300000002000000000000", "VKB Gladiator L"),
                   ("030000001d2300000102000000000000", "VKB Gladiator R")])  # fmt: skip
    w = _builder(s)
    w.stick_hub = hub
    _start(w, B.BASE)
    w.page().findChildren(ChoiceCard)[2].click()  # HOSAS
    w.next()
    hub.press(0, "button1")  # left
    hub.press(1, "button1")  # right
    qapp.processEvents()
    w.next()
    w.page().findChildren(ChoiceCard)[1].click()  # the friend's file
    w.next()
    page = w.page()
    assert isinstance(page, SticksPage) and page.active == 1 and hub.listeners
    hub.press(1)  # the file's right stick: the player squeezes their right one
    qapp.processEvents()
    assert w.answers.devices == {"1": 2} and page.active == 2
    hub.press(0)
    qapp.processEvents()
    assert w.answers.devices == {"1": 2, "2": 1} and page.active is None
    assert not hub.listeners  # all answered: stops listening
    assert "Your stick 1: VKB Gladiator L" in page.rows[1][2].text()
    w.next()
    _only(w, "Ship Flight")
    w.next()
    _to_review(w)
    changes = {(c.action, c.device, c.instance) for c in w.changes()}
    assert ("v_space_brake", "joystick", 2) in changes
    assert ("v_strafe_back", "joystick", 1) in changes


def test_hat_changes_name_inputs_the_games_way():
    from dudecmd.triggers.joystick import hat_changes

    assert hat_changes(0, 1, 0) == [("hat1_up", True)]
    assert hat_changes(1, 3, 1) == [("hat2_right", True)]  # up, then diagonal
    assert hat_changes(3, 0, 1) == [("hat2_up", False), ("hat2_right", False)]


# -- B3: sticks, confirmed by pressing --
def _hosas_session(import_session):
    s = import_session
    s.actionmaps.write_text(
        "<ActionMaps><ActionProfiles>"
        f'<options type="joystick" instance="1" Product="VKB Gladiator L {{0200231D{DI}}}"/>'
        f'<options type="joystick" instance="2" Product="VKB Gladiator R {{0201231D{DI}}}"/>'
        "</ActionProfiles></ActionMaps>"
    )
    ready = s.action("spaceship_general/v_flightready")
    ready.binds.append(Bind("joystick", 2, "button3"))  # already on the right stick
    hub = FakeHub([("030000001d2300000002000000000000", "VKB Gladiator L"),
                   ("030000001d2300000102000000000000", "VKB Gladiator R")])  # fmt: skip
    return s, hub


def test_hosas_walk_press_clash_swap(qapp, import_session):
    from dudecmd.ui.keybind_builder import (
        ReviewPage,
        SituationsPage,
        StickEssentialsPage,
        YourSticksPage,
    )
    from dudecmd.ui.widgets.builder import ChoiceCard

    s, hub = _hosas_session(import_session)
    w = _builder(s)
    w.stick_hub = hub
    _start(w, B.BASE)
    w.page().findChildren(ChoiceCard)[2].click()  # HOSAS
    w.next()
    page = w.page()
    assert isinstance(page, YourSticksPage) and page.active == "left"
    assert not w.next_btn.isEnabled()
    hub.press(0, "button1")  # squeezes the left trigger
    qapp.processEvents()
    assert page.active == "right"
    hub.press(0, "button1")  # the same stick again: said, and not taken
    qapp.processEvents()
    assert "left stick" in page.rows["right"][0].text() and "right" not in w.answers.sticks
    hub.press(1, "button1")
    qapp.processEvents()
    assert w.answers.sticks == {"left": 1, "right": 2} and w.next_btn.isEnabled()
    assert not hub.listeners
    w.next()
    _past_file(w)
    assert isinstance(w.page(), SituationsPage)
    _only(w, "Ship Flight")
    w.next()
    page = w.page()
    assert isinstance(page, StickEssentialsPage)
    brake = f"{FLIGHT}/v_space_brake"
    page._listen(brake)
    hub.press(1, "button3")  # the right stick's button 3: Flight Ready has it
    qapp.processEvents()
    row = page.widgets[brake]
    assert row.key.text() == "Stick 2: Button 3"
    note = row.note
    assert "Shared with V Flightready" in note.head.text()
    assert note.fix.isVisibleTo(page) and note.fix.text() == "Unbind"
    assert not [t for t in _menu(page.items(brake)) if "Flightready" in t]  # beside it only
    assert w.next_btn.isEnabled()  # sharing is allowed
    note.fix.click()  # Flight Ready gives it up, right from the warning
    assert not B.check_presses(s, w.answers) and note.isHidden()
    assert w.answers.press("spaceship_general/v_flightready") == (2, "")
    page._listen(f"{FLIGHT}/v_toggle_landing_system")
    hub.press(0, "hat1_up")
    qapp.processEvents()
    for _ in range(20):
        if isinstance(w.page(), ReviewPage):
            break
        w.next()
    assert isinstance(w.page(), ReviewPage), type(w.page()).__name__
    got = {(c.action, c.device, c.instance, c.combo.game_text() if c.combo else None)
           for c in w.changes()}  # fmt: skip
    assert ("v_space_brake", "joystick", 2, "button3") in got
    assert ("v_flightready", "joystick", 2, None) in got
    assert ("v_toggle_landing_system", "joystick", 1, "hat1_up") in got
    assert not any(c.device == "keyboard" for c in w.changes())  # keys stay as they are
    assert w.next_btn.isEnabled()


def test_stick_text_names():
    assert B.stick_text(2, "button12") == "Stick 2: Button 12"
    assert B.stick_text(1, "hat1_left") == "Stick 1: Hat 1 Left"


def test_stick_presses_write_to_the_file(make_channel, tmp_path, monkeypatch):
    import xml.etree.ElementTree as ET

    from dudecmd.binds.session import DIRECT

    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    config = {"push_to_talk": {"triggers": ["capslock"]}, "behavior": {"abort_hotkeys": []}}
    s = BindSession.build(make_channel(), config, cache_root=tmp_path / "cache")
    data = Situations.load()
    a = B.Answers(goal=B.IMPROVE, setup="hosas", situations=[], sticks={"left": 1, "right": 2})
    aid = next(x.id for x in s.actions if x.action_map == "ship_general")
    a.set_press(aid, 2, "hat1_up")
    planned = B.plan(s, data, a)
    assert [(p.device, p.instance, p.new) for p in planned] == [
        ("joystick", 2, "Stick 2: Hat 1 Up")
    ]
    out = s.apply([p.change() for p in planned], DIRECT, "Builder", game_running=False)
    amap, _, name = aid.partition("/")
    root = ET.fromstring(s.actionmaps.read_bytes())
    inputs = [
        r.get("input")
        for m in root.iter("actionmap")
        if m.get("name") == amap
        for act in m.iter("action")
        if act.get("name") == name
        for r in act.iter("rebind")
    ]
    assert "js2_hat1_up" in inputs
    assert s.undo(out, [p.change() for p in planned], game_running=False)


def test_stick_clashes_count_only_within_a_situation(import_session, data):
    s, _hub = _hosas_session(import_session)
    laser = _act("spaceship_mining/v_toggle_mining_laser_fire", Bind("joystick", 2, "button3"))
    s.actions.append(laser)  # another mode shares the button, as the game's defaults do
    a = _answers(B.IMPROVE)
    a.set_press(f"{FLIGHT}/v_space_brake", 2, "button3")
    brake = s.action(f"{FLIGHT}/v_space_brake")
    every = {x.id for x in B.stick_users(s, a, brake, 2, "button3")}
    same = {x.id for x in B.stick_users(s, a, brake, 2, "button3", data)}
    assert laser.id in every and laser.id not in same
    assert same == {"spaceship_general/v_flightready"}
    B.unbind_others(s, a, brake.id, 2, "button3", data)
    assert a.press(laser.id) is None  # the laser keeps its button


# -- B8, B9: button doubling and the Stick Setup Guide --
VJOY_GUID = "0300f80034120000adbe000000000000"


def test_doubling_card_shows_for_sticks_only(qapp, make_session):
    from dudecmd.ui.keybind_builder import SetupPage
    from dudecmd.ui.widgets.builder import ChoiceCard

    w = _builder(make_session())
    _start(w, B.BASE)
    page = w.page()
    assert isinstance(page, SetupPage) and page.card.isHidden()
    page.findChildren(ChoiceCard)[2].click()  # HOSAS
    assert not page.card.isHidden()
    page._not_now()
    assert page.card.isHidden()
    page.findChildren(ChoiceCard)[0].click()  # Keyboard & Mouse: never shown
    assert page.card.isHidden()


def test_stick_setup_guide_checks_each_step(qapp, monkeypatch, tmp_path):
    import json

    from PySide6.QtWidgets import QLabel

    from dudecmd import system
    from dudecmd.ui.stick_guide import StickSetupGuide

    hub = FakeHub([("030000001d2300000102000000000000", "VKB Gladiator R")])
    hub.table.axes = {0: 5}
    running = {"on": False}
    monkeypatch.setattr(system, "gremlin_running", lambda: running["on"])
    g = StickSetupGuide(2, hub=hub)
    page = g.page()  # optional, worth it, and a macro pad is another way
    assert page.title == "Before You Start" and g.next_btn.isEnabled()
    assert "Stream Deck" in "".join(w.text() for w in page.findChildren(QLabel))
    g.next()
    assert g.page().title == "Set Up vJoy" and not g.next_btn.isEnabled()
    assert "No vJoy device" in g.page().status.text()
    hub.table.add(1, VJOY_GUID, "vJoy Device", axes=0)
    g.page().check()
    assert "no axes" in g.page().status.text()
    hub.table.add(1, VJOY_GUID, "vJoy Device", axes=8)
    hub.table.add(2, VJOY_GUID, "vJoy Device", axes=8)
    g.page().check()
    assert g.next_btn.isEnabled()
    g.next()
    assert g.page().title == "Start Joystick Gremlin" and not g.next_btn.isEnabled()
    running["on"] = True
    g.page().check()
    g.next()
    assert g.page().title == "Make a Starter Profile"
    g.next()  # nothing to save here: it's optional
    page = g.page()
    assert page.title == "Match the Profile to Your Sticks"
    files = {}
    monkeypatch.setattr(g, "gremlin_file", lambda name: files.get(name, ""))
    page.check()
    assert "hasn't opened a profile" in page.status.text() and not g.next_btn.isEnabled()
    left, other = "bfe09290-5ff8-11f1-8001-444553540000", "11111111-2222-3333-4444-555555555555"
    prof = tmp_path / "Mine.xml"
    prof.write_text(
        f"<profile><devices><device><device-id>{other}</device-id>"
        "<device-name> VKB Gladiator L </device-name></device></devices></profile>"
    )
    files["configuration.json"] = json.dumps(
        {"global": {"internal": {"last-profile": {"value": str(prof)}}}}
    )
    files["system.log"] = f"Added: name= VKB Gladiator  L  guid={{{left}}}"
    page.check()
    text = page.status.text()  # names the exact From and To, at the top of the page
    assert (
        "Mine.xml needs Swap Devices" in text and "From VKB Gladiator L, To VKB Gladiator L" in text
    )
    assert not g.next_btn.isEnabled()
    files["system.log"] += f"\nAdded: name=VKB Gladiator L guid={{{other}}}"
    page.check()  # swapped and saved, or the stick it was made for plugged in
    assert "matches your sticks" in page.status.text() and g.next_btn.isEnabled()
    g.next()
    page = g.page()
    assert page.title == "Which Button Is Which" and "Waiting" in page.status.text()
    hub.press(0, "button11")  # the real stick, with no profile on yet
    qapp.processEvents()
    text = page.status.text()
    assert "VKB Gladiator R: Button 11" in text and "is the profile on?" in text
    assert not g.next_btn.isEnabled()
    hub.table.add(1, VJOY_GUID, "vJoy Device", axes=8)
    hub.press(1, "button41")  # what Gremlin sent, with Modifier held
    qapp.processEvents()
    assert "vJoy Device: Button 41" in page.status.text() and g.next_btn.isEnabled()
    g.next()
    assert not hub.listeners
    assert g.page().title == "Set Up HidHide" and "VKB Gladiator R" in g.page().status.text()
    hub.table.remove(0)  # hidden, unplugged and plugged back in
    g.page().check()
    g.next()
    page = g.page()
    assert page.title == "Try It" and hub.listeners
    hub.table.add(0, "030000001d2300000102000000000000", "VKB Gladiator R", axes=5)
    hub.press(0)  # still seen directly: said so
    qapp.processEvents()
    assert "not vJoy" in page.status.text() and not g.next_btn.isEnabled()
    hub.press(1)
    qapp.processEvents()
    assert g.next_btn.isEnabled()
    g.next()
    assert not hub.listeners  # stops listening when the page is left
    assert g.page().title == "If the Sticks Come Up Swapped"
    assert "pp_resortdevices joystick 1 2" in " ".join(
        x.text() for x in g.page().findChildren(type(g.page().status))
    )
    g.next()
    assert g.page().title == "Start From a Blank Slate"
    assert not g.page().make.isEnabled()  # no game folder in this test
    g.next()
    assert g.next_btn.text() == "Open the Keybind Builder"
    g.next()  # the end hands over to the Keybind Builder
    assert g.handoff and not g.isVisible()


def test_modifier_learned_by_pressing(qapp, import_session):
    from dudecmd.ui.keybind_builder import ModifierPage, SituationsPage, YourSticksPage
    from dudecmd.ui.widgets.builder import ChoiceCard

    s = import_session
    s.actionmaps.write_text(
        "<ActionMaps><ActionProfiles>"
        f'<options type="joystick" instance="1" Product="vJoy Device  {{BEAD1234{DI}}}"/>'
        f'<options type="joystick" instance="2" Product="vJoy Device  {{BEAD1234{DI}}}"/>'
        "</ActionProfiles></ActionMaps>"
    )
    hub = FakeHub([(VJOY_GUID, "vJoy Device"), (VJOY_GUID, "vJoy Device")])
    w = _builder(s)
    w.stick_hub = hub
    _start(w, B.BASE)
    w.page().findChildren(ChoiceCard)[2].click()  # HOSAS
    w.next()
    assert isinstance(w.page(), YourSticksPage)
    hub.press(0)
    hub.press(1)
    qapp.processEvents()
    assert w.answers.sticks == {"left": 1, "right": 2}
    w.next()
    page = w.page()
    assert isinstance(page, ModifierPage)
    hub.press(1, "button11")
    qapp.processEvents()
    assert "same button" in page.step.text()
    hub.press(1, "button5")  # lower: not the Modifier layer
    qapp.processEvents()
    assert w.answers.modifier == 0 and "lower number" in page.result.text()
    hub.press(1, "button41")
    qapp.processEvents()
    assert w.answers.modifier == 30 and not hub.listeners
    assert "adds 30" in page.result.text()
    assert B.stick_text(2, "button41", 30) == "Stick 2: Button 41 (11 + Modifier)"
    assert B.stick_text(2, "button11", 30) == "Stick 2: Button 11"
    page._none()
    _past_file(w)
    assert w.answers.modifier == 0 and isinstance(w.page(), SituationsPage)


def test_modifier_offset_from_two_presses():
    assert B.modifier_offset("button11", "button41") == 30
    assert B.modifier_offset("button11", "button5") is None
    assert B.modifier_offset("hat1_up", "button41") is None


def test_axes_by_moving_them(qapp, import_session):
    """B4: move each axis the way that should make it go up, right or forward; the move
    picks the axis and says whether the game should read it inverted."""
    from dataclasses import replace

    from dudecmd.binds.writer import OptionChange
    from dudecmd.ui.keybind_builder import StickAxesPage

    s, hub = _hosas_session(import_session)
    for name, group in (("v_pitch", "flight_move_pitch"), ("v_roll", "flight_move_roll")):
        a = replace(_act(f"spaceship_movement/{name}", Bind("joystick", 1, "x")),
                    option_group=group)  # fmt: skip
        s.actions.append(a)
        s.by_id[a.id] = a
    w = _builder(s)
    w.stick_hub = hub
    w.answers.goal, w.answers.setup = B.IMPROVE, "hosas"
    w.answers.situations = ["ship_flight"]
    w.answers.sticks = {"left": 1, "right": 2}
    page = StickAxesPage(w, w.data.get("ship_flight"))
    page.entering()
    pitch, roll = "spaceship_movement/v_pitch", "spaceship_movement/v_roll"
    assert page.active == pitch and hub.axis_listeners
    hub.move(1, 1, 0.0, 0.2, 0.7)  # right stick pulled back for nose up: no invert
    qapp.processEvents()
    assert w.answers.axis(pitch) == (2, "y", False)
    assert page.active == roll
    hub.move(1, 1, 0.3, 0.0)  # pitch returning to the middle isn't an answer
    hub.move(1, 1, -0.6)  # and moving it again is "Pitch already"
    qapp.processEvents()
    assert "Pitch already" in page.widgets[roll].status.text() and w.answers.axis(roll) is None
    hub.move(1, 5, 0.0, -0.8)  # twist left for "roll right": inverted
    qapp.processEvents()
    assert w.answers.axis(roll) == (2, "rotz", True)
    assert page.widgets[roll].key.text() == "Stick 2: Z rotation (twist), inverted"
    assert page.widgets[roll].status.text() == "✓ Twisted left to roll right"
    assert page.widgets[pitch].status.text() == "✓ Pulled back to raise the nose"
    assert "Don't Invert" in _menu(page.items(roll))  # it's read inverted: the menu undoes it
    assert page.active is None and not hub.axis_listeners
    got = [c for p in B.plan(s, w.data, w.answers) for c in p.changes()]
    assert OptionChange("joystick", 2, "flight_move_roll", invert=True, action="v_roll") in got
    cleared = {(c.action, c.instance) for c in got if getattr(c, "combo", 1) is None}
    assert cleared == {("v_pitch", 1), ("v_roll", 1)}  # the old stick 1 axes go
    assert any(getattr(c, "combo", None) and c.combo.key == "rotz" and c.instance == 2
               for c in got)  # fmt: skip
    page.left()


def test_axes_lever_or_spring_and_the_list(qapp, import_session):
    from dataclasses import replace

    from dudecmd.ui.keybind_builder import StickAxesPage

    s, hub = _hosas_session(import_session)
    for name in ("v_ifcs_speed_limiter_abs", "v_ifcs_speed_limiter_rel"):
        a = replace(_act(f"spaceship_movement/{name}"), option_group="flight_move_" + name[-3:])
        s.actions.append(a)
        s.by_id[a.id] = a
    w = _builder(s)
    w.stick_hub = hub
    w.answers.goal, w.answers.setup = B.IMPROVE, "hosas"
    w.answers.sticks = {"left": 1, "right": 2}
    page = StickAxesPage(w, w.data.get("ship_flight"))
    page.entering()
    ab, rel = (
        "spaceship_movement/v_ifcs_speed_limiter_abs",
        "spaceship_movement/v_ifcs_speed_limiter_rel",
    )
    assert page.active == ab
    hub.move(0, 6, -1.0, -0.7)  # the meter shows it before it counts
    qapp.processEvents()
    assert page.meter.value() > 0 and "Stick 1, Slider 1" in page.meter_text.text()
    hub.move(0, 6, 0.9)
    qapp.processEvents()
    assert w.answers.axis(ab) == (1, "slider1", False)
    page._how(ab, 1)  # springs back: the same axis goes to the relative action
    assert w.answers.axis(ab) is None and w.answers.axis(rel) == (1, "slider1", False)
    page.left()
    hub.error = "no SDL"
    listless = StickAxesPage(w, w.data.get("ship_flight"))
    listless.entering()
    pick = listless.widgets[ab].pick
    assert pick is not None and not pick.isHidden() and not listless.widgets[ab].key.isEnabled()
    pick.setCurrentIndex(pick.findText("Stick 2: Y axis, inverted"))
    assert w.answers.axis(rel) == (2, "y", True)


def test_an_essential_choice_adds_or_takes_away_rows(data):
    """Landing gear is an essential: its answer decides the rows, so Deploy & Retract
    replace the toggle, and Both shows all three."""
    sit = data.get("ship_flight")
    gear = f"{FLIGHT}/v_toggle_landing_system"
    pair = [f"{FLIGHT}/v_deploy_landing_system", f"{FLIGHT}/v_retract_landing_system"]
    ids = lambda how: B.essential_ids(sit, _answers(B.FRESH, choices={gear: how}))  # noqa: E731
    assert gear in ids(B.TOGGLE) and not set(pair) & set(ids(B.TOGGLE))
    assert gear not in ids(B.SEPARATE) and set(pair) <= set(ids(B.SEPARATE))
    both = ids(B.BOTH)
    assert both.index(gear) + 1 == both.index(pair[0])  # together, in the toggle's place


def test_both_on_an_essential_gives_your_hands_all_three(make_session, data):
    s = make_session()
    gear = f"{FLIGHT}/v_toggle_landing_system"
    planned = B.plan(s, data, _answers(B.IMPROVE, choices={gear: B.BOTH}))
    names = {p.action.name: p for p in planned}
    assert names["v_deploy_landing_system"].why == "Suggested"
    assert names["v_retract_landing_system"].why == "Suggested"
    assert B.check(s, planned) == {}


def test_hold_moves_the_toggles_mouse_button_to_the_hold(make_session, data):
    s = make_session(extra=(_act("spaceship_view/v_ads_toggle", Bind("mouse", 1, "mouse2")),
                            _act("spaceship_view/v_ads_hold")))  # fmt: skip
    ads = "spaceship_view/v_ads_toggle"
    a = _answers(B.TOTAL, choices={ads: B.HOLD})
    planned = [p for p in B.plan(s, data, a) if p.action.id.startswith("spaceship_view/")]
    hold = next(p for p in planned if p.action.name == "v_ads_hold")
    off = next(p for p in planned if p.action.name == "v_ads_toggle")
    assert (hold.device, hold.combo.key, hold.new) == ("mouse", "mouse2", "Right Mouse")
    assert (off.device, off.combo, off.old) == ("mouse", None, "Right Mouse")
    # Both: the toggle keeps right mouse, the hold gets a free key.
    both = B.plan(s, data, _answers(B.TOTAL, choices={ads: B.BOTH}))
    assert [p.action.name for p in both if p.action.id.startswith("spaceship_view/")] == [
        "v_ads_hold"
    ]


def test_total_binding_offers_every_choice_and_suggests_the_rest(data):
    total = {c.name for c in B.choices_for(data, _answers(B.TOTAL), essential=True)}
    fresh = {c.name for c in B.choices_for(data, _answers(B.FRESH))}
    assert {"VTOL", "Speed limiter", "E.S.P.", "Landing gear", "Operator mode"} <= total
    assert "VTOL" in fresh and "Speed limiter" not in fresh
    assert "Landing gear" not in fresh  # answered on its own rows
    assert B.choices_for(data, _answers(B.TOTAL)) == []  # all on rows: no page for them
    assert B.rest_answer(_answers(B.TOTAL), "ship_flight") == B.SUGGEST_REST
    assert B.rest_answer(_answers(B.FRESH), "ship_flight") == B.LEAVE


def test_picking_another_way_drops_the_old_buttons_press(data):
    from dudecmd.ui.keybind_builder import choose

    c = B.choice_of(data.get("ship_flight"), f"{FLIGHT}/v_toggle_landing_system")
    a = _answers(B.FRESH)
    a.set_press(c.toggle, 1, "button5")
    a.set_press(c.on, 1, "button6")
    choose(a, c, B.SEPARATE)
    assert a.press(c.toggle) is None and a.press(c.on) == (1, "button6")


def test_shared_keys_are_a_warning_that_folds_open(qapp):
    from dudecmd.ui.widgets.builder import SharedNote

    n = SharedNote()
    n.set(["Fire Weapons"])
    assert n.head.text() == "⚠ Shared with Fire Weapons" and not n.head.isCheckable()
    n.set(["Fire Weapons", "Fire Missiles", "Scan"])
    assert n.head.text() == "⚠ Shared with 3 other actions" and n.list.isHidden()
    n.head.click()
    assert not n.list.isHidden() and "Fire Missiles" in n.list.text()
    n.set([])
    assert n.isHidden()


def test_every_run_keeps_a_layout_copy_in_mappings(make_channel, tmp_path, monkeypatch):
    """Changes made while the game runs wait for it to close; the copy can be loaded at
    once from Control Profiles, so a run is never lost."""
    from dudecmd.ui.keybind_builder import save_copy

    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    config = {"push_to_talk": {"triggers": ["capslock"]}, "behavior": {"abort_hotkeys": []}}
    s = BindSession.build(make_channel(), config, cache_root=tmp_path / "cache")
    a = B.Answers(goal=B.IMPROVE, setup="hosas", situations=[], sticks={"left": 1, "right": 2})
    aid = next(x.id for x in s.actions if x.action_map == "ship_general")
    a.set_press(aid, 2, "hat1_up")
    changes = [p.change() for p in B.plan(s, Situations.load(), a)]
    path = save_copy(s, changes)
    assert path is not None and path.parent == s.mappings
    assert path.name.startswith("layout_NOVA_Builder_") and "js2_hat1_up" in (
        path.read_text(encoding="utf-8")
    )


def test_an_axis_can_be_two_buttons_instead(qapp, import_session):
    """Strafe up and down on a hat, for sticks with no spare axis: Buttons swaps the axis
    row for two press rows, and the press is the answer (confirm by input)."""
    from dataclasses import replace

    from dudecmd.ui.keybind_builder import BUTTONS, StickAxesPage

    s, hub = _hosas_session(import_session)
    for name in ("v_strafe_vertical", "v_strafe_up", "v_strafe_down"):
        a = replace(_act(f"spaceship_movement/{name}"), option_group="flight_move_strafe_vertical")
        s.actions.append(a)
        s.by_id[a.id] = a
    w = _builder(s)
    w.stick_hub = hub
    w.answers.goal, w.answers.setup = B.IMPROVE, "hosas"
    w.answers.sticks = {"left": 1, "right": 2}
    page = StickAxesPage(w, w.data.get("ship_flight"))
    page.entering()
    vert = next(x for x in page.sit.axes if x.action.endswith("v_strafe_vertical"))
    assert vert.action in page.widgets and not page.presses
    page._way(vert, BUTTONS)
    qapp.processEvents()
    up, down = vert.buttons
    assert vert.action not in page.widgets and set(page.presses) >= {up, down}
    page._listen_press(up)
    hub.press(0, "hat1_up")
    qapp.processEvents()
    assert w.answers.press(up) == (1, "hat1_up") and page.active_press == down
    hub.press(0, "hat1_down")
    qapp.processEvents()
    assert w.answers.press(down) == (1, "hat1_down")
    got = {(p.action.name, p.new) for p in B.plan(s, w.data, w.answers)}
    assert ("v_strafe_up", "Stick 1: Hat 1 Up") in got
    page._reset_press(up)
    assert w.answers.press(up) is None


def test_operator_modes_cycle_or_each_and_total_walks_every_default(make_session, data):
    sit = data.get("ship_flight")
    op = B.choice_of(sit, "seat_general/v_operator_mode_cycle_forward")
    assert op is not None and op.is_each and op.everyday
    assert B.choice_ids(op, B.TOGGLE) == (op.toggle, "seat_general/v_operator_mode_cycle_back")
    assert "seat_general/v_set_guns_mode" in B.choice_ids(op, B.SEPARATE)
    assert len(B.choice_ids(op, B.BOTH)) == 2 + len(op.each)
    s = make_session()
    walk = B.walk_ids(s, sit)
    assert walk[: len(sit.essentials)] == list(sit.essentials)
    assert f"{FLIGHT}/v_toggle_landing_system" in walk  # a default
    assert f"{FLIGHT}/v_deploy_landing_system" not in walk  # part of its choice's card
    assert "spaceship_general/v_flightready" in B.essential_ids(sit, _answers(B.TOTAL), s)


def test_stick_guide_keeps_your_place_and_pins_its_check(qapp):
    """Closing the guide (or restarting the PC for vJoy) opens it on the same step, and
    each step's check sits in a bar under the page, never scrolled away."""
    from dudecmd.ui.stick_guide import HidHideStep, StickSetupGuide

    hub = FakeHub([("030000001d2300000102000000000000", "VKB Gladiator R")])
    config: dict = {}
    g = StickSetupGuide(2, hub=hub, config=config)
    assert g.index == 0 and g.resume.isHidden()
    g.go(6)
    assert config["stick_guide"] == {"page": 6}
    page = g.page()
    assert isinstance(page, HidHideStep) and "sees a VKB" in page.vkb.text()
    assert page.bar.isVisibleTo(g) and page.status.parentWidget() is page.bar
    assert page.bar.parentWidget() is page  # outside the scrolling column
    g.reject()
    again = StickSetupGuide(2, hub=hub, config=config)
    assert again.index == 6 and not again.resume.isHidden()
    again._start_over()
    assert again.index == 0 and "stick_guide" not in config
    again.reject()


def test_switching_a_choice_never_moves_a_suggested_key(make_session, data):
    """Each Mode, then Both: every row that shows in both keeps the same suggested key,
    and no two rows are offered the same one."""
    sit = data.get("ship_flight")
    op = B.choice_of(sit, "seat_general/v_operator_mode_cycle_forward")
    have = {a.id for a in make_session().actions}
    s = make_session(extra=tuple(_act(x) for x in B.choice_ids(op, B.BOTH) if x not in have))
    seen: dict[str, object] = {}
    for how in (B.TOGGLE, B.SEPARATE, B.BOTH, B.TOGGLE):
        a = _answers(B.FRESH)
        for c in sit.choices:
            a.choices[c.toggle] = how
        es = B.essentials(s, sit, a)
        offered = [e.suggested for e in es if e.suggested is not None]
        assert len(offered) == len(set(offered))
        for e in es:
            if e.action.id in seen:
                assert e.suggested == seen[e.action.id], e.action.label
            seen[e.action.id] = e.suggested
    assert any(v is not None for v in seen.values())


def test_start_from_a_layout_file_loads_it_then_adds_on_top(import_session, data, tmp_path):
    """The whole file comes in as it is; what the player picks goes on top of it, and
    where both change the same key, the player's pick wins."""
    from dudecmd.binds import layout_import as L

    path = _layout(tmp_path / "base.xml", _rb(FLIGHT, "v_space_brake", "kb1_b"))
    a = B.Answers(goal=B.BASE, setup=B.KBM, situations=["ship_flight"], layout=path)
    on = L.base_session(import_session, data, a)
    brake = f"{FLIGHT}/v_space_brake"
    assert B.kbm_text(on.action(brake)) == "B"  # the pages see the file's keys
    assert B.kbm_text(import_session.action(brake)) != "B"  # the player's own: untouched
    planned = B.plan(import_session, data, a)
    assert any(p.action.id == brake and p.combo == Combo.parse("b") for p in planned)
    a.set_pick(brake, B.OWN, Combo.parse("lalt+k"))  # changed again, on top of the file
    planned = B.plan(on, data, a)
    mine = [p for p in planned if p.action.id == brake and p.device == "keyboard"]
    assert [p.combo for p in mine] == [Combo.parse("lalt+k")]


def test_builder_your_keybinds_loads_a_file_then_adds_on_top(qapp, import_session):
    from dudecmd.binds.session import MAPPINGS_REL
    from dudecmd.ui.keybind_builder import EssentialsPage, FilePage, SetupPage
    from dudecmd.ui.widgets.builder import ChoiceCard

    _layout(
        import_session.channel / MAPPINGS_REL / "layout_mine_exported.xml",
        _rb(FLIGHT, "v_space_brake", "kb1_b"),
    )
    w = _builder(import_session)
    w.stick_hub = FakeHub([])
    _start(w, B.BASE)
    assert isinstance(w.page(), SetupPage)
    w.page().findChildren(ChoiceCard)[0].click()  # Keyboard & Mouse
    w.next()
    assert isinstance(w.page(), FilePage)
    _now, mine = w.page().findChildren(ChoiceCard)
    mine.click()
    w.next()
    assert w.session is not w.origin and w.session.loaded
    _only(w, "Ship Flight")
    w.next()
    page = w.page()
    assert isinstance(page, EssentialsPage)
    chip, _why = page.chips[f"{FLIGHT}/v_space_brake"]
    assert chip.text() == "B"  # the file's key, shown as the one you have
    while w.index < len(w.pages) - 1:
        w.next()
    assert any(c.action == "v_space_brake" for c in w.changes())


def test_blank_slate_clears_the_parts_you_pick_then_binds_what_you_press(make_session, data):
    brake, ready = f"{FLIGHT}/v_space_brake", "spaceship_general/v_flightready"
    s = make_session({brake: "b"})
    on = B.blank_session(s, data)
    covered = [a for a in on.actions if data.of_map(a.action_map)]
    assert not [b for a in covered for b in a.binds if b.slot == "keyboard"]
    assert any(b.slot == "mouse" for a in on.actions for b in a.binds)  # mouse buttons stay
    assert s.by_id[brake].binds  # the player's own session is untouched
    pick = {brake: {"how": B.OWN, "combo": "lalt+k"}}
    planned = B.plan(s, data, _answers(B.BLANK, picks=pick))
    mine = [p for p in planned if p.action.id == brake and p.device == "keyboard"]
    assert [p.combo for p in mine] == [Combo.parse("lalt+k")]  # what you pressed wins
    cleared = {p.action.id for p in planned if p.combo is None}
    assert ready in cleared and brake not in cleared
    assert all(p.situation == "ship_flight" for p in planned)  # other parts stay as they are
    assert all(p.new == "Unbound" for p in planned if p.combo is None)
    sit = data.get("ship_flight")  # every row still offers the game's own key, and the
    rows = {e.action.id: e for e in B.essentials(on, sit, _answers(B.BLANK))}  # walk is whole
    assert rows[brake].now == "" and rows[brake].default == "X"
    assert len(rows) == len(B.essentials(s, sit, _answers(B.TOTAL)))


def test_builder_blank_slate_walk(qapp, make_session):
    from dudecmd.ui.keybind_builder import EssentialsPage, SetupPage

    s = make_session({f"{FLIGHT}/v_space_brake": "b"})
    w = _builder(s)
    _start(w, B.BLANK)
    assert isinstance(w.page(), SetupPage) and w.session is not w.origin
    from dudecmd.ui.widgets.builder import ChoiceCard

    w.page().findChildren(ChoiceCard)[0].click()  # Keyboard & Mouse
    w.next()
    _only(w, "Ship Flight")
    w.next()
    page = w.page()
    assert isinstance(page, EssentialsPage)
    chip, _why = page.chips[f"{FLIGHT}/v_space_brake"]
    assert chip.text() == "Unbound"  # nothing bound to start
    _to_review(w)
    assert any(c.action == "v_space_brake" and c.combo is None for c in w.changes())


def test_keyboard_and_sticks_are_kept_apart(make_session, data):
    brake = f"{FLIGHT}/v_space_brake"
    s = make_session({brake: "b"})
    s.by_id[brake].binds.append(Bind("joystick", 2, "button3"))
    kbm = _answers(B.BLANK)
    sticks = B.Answers(goal=B.BLANK, setup="hosas", situations=["ship_flight"],
                       sticks={"left": 1, "right": 2})  # fmt: skip
    keys = B.blank_session(s, data, B.run_devices(kbm))
    assert [b.slot for b in keys.by_id[brake].binds] == ["joystick"]  # the sticks stay
    stick = B.blank_session(s, data, B.run_devices(sticks))
    assert [b.slot for b in stick.by_id[brake].binds] == ["keyboard"]  # the keys stay
    planned = B.plan(s, data, sticks)
    assert planned and all(p.device == "joystick" for p in planned)
    assert any(p.action.id == brake and p.combo is None for p in planned)
    assert all(p.device in ("keyboard", "mouse") for p in B.plan(s, data, kbm))
    assert "on_foot" in B.offered(data, sticks)  # On Foot on a stick: the player's call
    first = B.first_parts(data, sticks)
    assert "ship_flight" in first and "on_foot" not in first  # the seat parts, to start
    assert "on_foot" in B.first_parts(data, kbm)


def test_the_games_stick_defaults_go_on_your_main_stick(make_session):
    brake = f"{FLIGHT}/v_space_brake"
    s = make_session()
    s.defaults[brake].binds.append(Bind("joystick", 1, "button9"))
    hosas = B.Answers(setup="hosas", sticks={"left": 1, "right": 2})
    assert B.stick_default(s, hosas, brake) == (2, "button9")  # the right stick
    hotas = B.Answers(setup="hotas", sticks={"stick": 3, "throttle": 1})
    assert B.stick_default(s, hotas, brake) == (3, "button9")
    assert B.stick_default(s, hosas, brake, axis=True) is None
    hosas.set_press(brake, 2, "button9", default=True)
    hosas.set_press("x/y", 1, "button1")
    hosas.forget_defaults()  # a pressed one stays
    assert hosas.press(brake) is None and hosas.press("x/y") == (1, "button1")


def test_the_games_stick_defaults_move_to_your_main_stick_not_copy(make_session):
    brake, boost = f"{FLIGHT}/v_space_brake", f"{FLIGHT}/v_afterburner"
    s = make_session()
    for aid in (brake,):  # the game's own Stick 1 default, and the player has it too
        s.defaults[aid].binds.append(Bind("joystick", 1, "button9"))
        s.action(aid).binds.append(Bind("joystick", 1, "button9"))
    data = Situations.load()
    a = B.Answers(goal=B.TOTAL, setup="hosas", situations=["ship_flight"],
                  sticks={"left": 1, "right": 2})  # fmt: skip
    a.set_press(brake, *B.stick_default(s, a, brake), default=True)
    assert B.stick_input(s, a, brake, 1) == "" and B.stick_input(s, a, brake, 2) == "button9"
    got = {(p.action.id, p.instance, p.combo.key if p.combo else None)
           for p in B.plan(s, data, a)}  # fmt: skip
    assert (brake, 2, "button9") in got and (brake, 1, None) in got  # moved, not copied
    a.set_press(boost, 1, "button9")  # the left stick's button 9 is free now
    assert boost not in B.press_shares(s, a, data)
    mine = B.Answers(goal=B.BASE, setup="hosas", sticks={"left": 1, "right": 2})
    mine.set_press(brake, 2, "button9")
    assert B.stick_input(s, mine, brake, 1) == "button9"  # your own keybinds stay put


def test_sticks_start_on_the_games_defaults_or_offer_them(qapp, import_session):
    from dudecmd.ui.keybind_builder import SituationsPage, StickEssentialsPage
    from dudecmd.ui.widgets.builder import ChoiceCard

    s, hub = _hosas_session(import_session)
    brake = f"{FLIGHT}/v_space_brake"
    s.defaults[brake].binds.append(Bind("joystick", 1, "button9"))
    w = _builder(s)
    w.stick_hub = hub

    def to_flight():
        w.page().findChildren(ChoiceCard)[2].click()  # HOSAS
        w.next()
        hub.press(0, "button1")
        hub.press(1, "button1")
        qapp.processEvents()
        w.next()
        page = w.page()
        assert isinstance(page, SituationsPage) and "on_foot" in page.cards
        assert not page.cards["on_foot"].isChecked()  # a tick away
        _only(w, "Ship Flight")
        w.next()
        assert isinstance(w.page(), StickEssentialsPage)
        return w.page()

    _start(w, B.TOTAL)
    page = to_flight()
    row = page.widgets[brake]
    assert row.key.text() == "Stick 2: Button 9"  # the game's own, on your right stick
    menu = _menu(page.items(brake))
    assert "Reset" not in menu and not [t for t in menu if t.startswith("Use the Game")]
    w.answers.set_press(brake, 1, "button4")
    page._show(brake)
    assert row.key.text() == "Stick 1: Button 4" and not row.status.text()  # yours: no hint
    page._reset(brake)  # back to where it started: the game's
    assert row.key.text() == "Stick 2: Button 9"

    w.go(0)
    _start(w, B.BLANK)
    assert w.answers.press(brake) is None  # the defaults went with The Game's Defaults
    page = to_flight()
    page.left()  # stop listening, to see the row at rest
    row = page.widgets[brake]
    assert row.key.text() == "Unbound" and row.status.text() == "Game default: Stick 2: Button 9"
    row.key.click()  # the key is the button: click it, then press
    assert page.active == brake and row.key.text() == "Listening"
    _menu(page.items(brake))["Use the Game Default (Stick 2: Button 9)"]()
    assert row.key.text() == "Stick 2: Button 9" and not row.status.text()
    assert "Use the Game Default (Stick 2: Button 9)" not in _menu(page.items(brake))
    assert "Reset" in _menu(page.items(brake))
    menu = set(_menu(page.items(brake)))
    assert menu == {"Reset", "Unbind"}  # nothing that clicking the key does
    assert row.more.toolTip() == "Reset\nUnbind"  # the ⋯ says what's in it
    _to_review(w)
    got = {(c.action, c.device, c.instance, c.combo.game_text() if c.combo else None)
           for c in w.changes()}  # fmt: skip
    assert ("v_space_brake", "joystick", 2, "button9") in got
    assert all(c.device == "joystick" for c in w.changes())  # the keyboard stays as it is
    page = next(p for p in w.pages if isinstance(p, StickEssentialsPage))
    _menu(page.items(brake))["Unbind"]()
    assert page.widgets[brake].key.text() == "Unbound"
    again = B.plan(w.session, w.data, w.answers)
    assert not any(p.action.id == brake for p in again)  # blank: nothing to undo


def test_on_foot_can_go_on_a_stick(qapp, import_session):
    from dudecmd.ui.keybind_builder import StickEssentialsPage
    from dudecmd.ui.widgets.builder import ChoiceCard

    s, hub = _hosas_session(import_session)
    w = _builder(s)
    w.stick_hub = hub
    _start(w, B.BLANK)
    w.page().findChildren(ChoiceCard)[2].click()  # HOSAS
    w.next()
    hub.press(0, "button1")
    hub.press(1, "button1")
    qapp.processEvents()
    w.next()
    _only(w, "On Foot")
    w.next()
    assert isinstance(w.page(), StickEssentialsPage) and w.page().sit.id == "on_foot"


def test_unbinding_the_others_leaves_your_button_to_you_alone(make_session, data):
    brake, ready = f"{FLIGHT}/v_space_brake", "spaceship_general/v_flightready"
    s = make_session()
    s.by_id[brake].binds.append(Bind("joystick", 2, "button5"))
    s.by_id[ready].binds.append(Bind("joystick", 2, "button3"))
    a = B.Answers(setup="hosas", sticks={"left": 1, "right": 2}, situations=["ship_flight"])
    a.set_press(brake, 2, "button3")
    B.unbind_others(s, a, brake, 2, "button3", data)
    assert a.press(brake) == (2, "button3") and a.press(ready) == (2, "")  # not moved


def test_the_shared_warning_unbinds_one_other_or_all(qapp):
    from dudecmd.ui.widgets.builder import SharedNote

    gone = []
    note = SharedNote()
    note.set(["Boost", "Autoland"])
    note.offer([("Boost", lambda: gone.append("b")), ("Autoland", lambda: gone.append("a"))])
    assert note.fix.text() == "Unbind"  # one word; the menu names each
    items = _menu(note.fix_items())
    assert list(items) == ["Unbind From Boost", "Unbind From Autoland", "Unbind From Both"]
    items["Unbind From Autoland"]()
    items["Unbind From Both"]()
    assert gone == ["a", "b", "a"]
    note.offer([])
    assert note.fix.isHidden()


def test_stick_pages_explain_gremlin_and_double_binding(qapp, import_session):
    from PySide6.QtWidgets import QLabel

    import dudecmd.ui.keybind_builder as KB

    s, hub = _hosas_session(import_session)
    conf = {"builder": {"goal": B.TOTAL, "setup": "hosas", "situations": ["ship_flight"],
                        "sticks": {"left": 1, "right": 2}}}  # fmt: skip
    w = KB.KeybindBuilder(s, conf)
    w.stick_hub = hub

    def texts(page):
        return " ".join(x.text() for x in page.findChildren(QLabel))

    first = next(p for p in w.pages if isinstance(p, KB.YourSticksPage))
    assert "Tools › Input Viewer" in texts(first) and "Joystick Gremlin" in texts(first)
    assert "button press" in texts(first) and "current position" in texts(first)
    assert "Buttons + Hats" in texts(first) and "Axes - Current" in texts(first)  # the boxes
    for cls in (KB.StickEssentialsPage, KB.StickAxesPage):
        page = next(p for p in w.pages if isinstance(p, cls))
        assert KB.DOUBLE_BINDING in texts(page)
