"""Callout lines take turns: all of them before any repeat, and no quick repeats."""

import json
import random

from dudecmd.feedback.rotation import Rotation

LINES = [f"landedport_{n}.ogg" for n in range(1, 31)]


def test_every_line_plays_before_any_repeats():
    r = Rotation(rng=random.Random(1))
    rounds = [[r.pick("v/landedport", LINES) for _ in LINES] for _ in range(20)]
    assert all(sorted(one) == sorted(LINES) for one in rounds)
    assert len({tuple(one) for one in rounds}) == 20  # a new order each time
    said = [n for one in rounds for n in one]
    for i, n in enumerate(said):
        assert n not in said[max(0, i - 10) : i]  # ten others at least before it's back


def test_it_carries_on_after_a_restart(tmp_path):
    path = tmp_path / "line_rotation.json"
    first = [Rotation(path).pick("v/landedport", LINES) for _ in range(12)]
    rest = [Rotation(path).pick("v/landedport", LINES) for _ in range(18)]
    assert sorted(first + rest) == sorted(LINES)


def test_lines_added_or_taken_away():
    r = Rotation(rng=random.Random(2))
    for _ in range(4):
        r.pick("v/landed", LINES[:6])
    more = [r.pick("v/landed", LINES[:10]) for _ in range(6)]
    assert set(more) >= set(LINES[6:10])  # new ones join this round
    assert {r.pick("v/landed", LINES[:2]) for _ in range(4)} == set(LINES[:2])
    assert r.pick("v/landed", []) is None
    assert {r.pick("v/one", ["a.ogg"]) for _ in range(3)} == {"a.ogg"}


def test_lines_that_do_not_fit_wait_their_turn():
    r = Rotation(rng=random.Random(3))
    fits = set(LINES[:8]).__contains__
    rounds = [[r.pick("v/x", LINES[:10], fits) for _ in range(8)] for _ in range(10)]
    assert all(set(one) == set(LINES[:8]) for one in rounds)
    assert len({tuple(one) for one in rounds}) > 5  # shuffled, not one fixed order
    assert r.pick("v/x", LINES[:10]) in LINES[8:10]  # next up once it fits


def test_a_damaged_file_or_a_full_disk_costs_nothing(tmp_path):
    path = tmp_path / "line_rotation.json"
    path.write_text(json.dumps({"v/x": {"next": 3}, "v/y": []}), encoding="utf-8")
    assert Rotation(path).pick("v/x", LINES) in LINES
    (tmp_path / "file").write_text("x")
    assert Rotation(tmp_path / "file" / "r.json").pick("v/x", LINES) in LINES
