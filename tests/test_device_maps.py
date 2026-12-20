"""Device maps (B6): every shipped file is valid, and a map names inputs."""

import json

from dudecmd.binds import builder as B
from dudecmd.binds import device_map as DM

SAMPLE = {
    "name": "Made-up Stick",
    "match": ["^Made-up Stick$"],
    "ids": ["abcd:0001"],
    "side": "right",
    "axes": {"x": "Stick left and right"},
    "buttons": {"1": "Trigger", "2": "Thumb button"},
    "hats": {"1": "Top hat"},
    "source": "Test data",
}


def test_every_shipped_map_is_valid():
    for f in sorted(DM.HERE.glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        assert DM.problems(d, f.stem) == [], f.name
    assert len(DM.load_all()) == len(list(DM.HERE.glob("*.json")))


def test_problems_are_named():
    assert DM.problems(SAMPLE) == []
    bad = dict(SAMPLE, side="middle", buttons={"0": ""}, axes={"twist": "x"}, extra=1)
    del bad["source"]
    got = " ".join(DM.problems(bad))
    for word in ("side", "from 1", "needs a name", "unknown axis", "unknown field", "source"):
        assert word in got
    assert "match or ids" in " ".join(DM.problems({"name": "x", "source": "y"}))


def test_a_map_names_buttons_hats_and_axes(tmp_path):
    (tmp_path / "madeup-stick.json").write_text(json.dumps(SAMPLE))
    (tmp_path / "broken.json").write_text("{")
    maps = DM.load_all(tmp_path)
    assert [m.id for m in maps] == ["madeup-stick"]
    m = DM.find(maps, "Something", (0xABCD, 0x0001))
    assert m is DM.find(maps, "made-up stick", None)
    assert m.input_name("button1") == "Trigger"
    assert m.input_name("hat1_up") == "Top hat up"
    assert m.input_name("x") == "Stick left and right"
    assert m.input_name("button9") is None
    assert B.stick_text(2, "button1", names=m) == "Stick 2: Trigger (Button 1)"
    assert B.stick_text(2, "hat1_up", names=m) == "Stick 2: Top hat up (Hat 1 Up)"
    assert B.stick_text(2, "button9", names=m) == "Stick 2: Button 9"
