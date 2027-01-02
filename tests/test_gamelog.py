"""The Game.log reader. Samples have the real line shapes, made-up names (see the README)."""

from __future__ import annotations

import ast
from pathlib import Path

from dudecmd.gamelog import ContractTracker, Parser, Tailer, load_patterns
from dudecmd.gamelog.contracts import clean_title
from dudecmd.gamelog.parser import line_time

SAMPLES = Path(__file__).parent / "samples" / "gamelog"
HAULING = (SAMPLES / "hauling.log").read_text(encoding="utf-8").splitlines()
C1 = "11111111-aaaa-4bbb-8ccc-000000000001"
C2 = "22222222-aaaa-4bbb-8ccc-000000000002"

ACCEPT = next(line for line in HAULING if "Contract Accepted" in line)


def _run(lines):
    parser, tracker = Parser(), ContractTracker()
    tracker.feed_all(parser.feed_all(lines))
    return parser, tracker


def test_the_patterns_file_loads():
    patterns, header = load_patterns()
    assert header["verified"] is True and header["version"] >= 2
    assert {p.name for p in patterns} >= {"contract_accepted", "end_mission", "new_objective"}


def test_every_pattern_matches_the_sample():
    parser, _ = _run(HAULING)
    unseen = {name for name, n in parser.seen.items() if not n}
    assert unseen == {"hangar"}  # not in a real log of ours yet: add its line once it is


def test_lines_become_typed_events():
    events = Parser().feed_all(HAULING)
    accepted = next(e for e in events if e.kind == "contract_accepted")
    assert clean_title(accepted.fields["title"]) == ("Haul Cargo for Covalex", ["300 Rep"])
    assert accepted.mission_id == C1
    assert accepted.time.minute == 1
    ends = [e for e in events if e.kind == "end_mission"]
    assert [e.fields["completion"] for e in ends] == ["Complete", "Abandon"]


def test_field_order_does_not_matter():
    parser = Parser()
    e = parser.feed(f"<EndMission> CompletionType[Fail] Player[X] MissionId[{C1}]")
    assert e.kind == "end_mission" and e.fields["completion"] == "Fail" and e.mission_id == C1


def test_titles_lose_their_markup():
    assert clean_title(" Stop Hostilities <EM4>[300 Rep] [BP]*</EM4>") == (
        "Stop Hostilities",
        ["300 Rep", "BP"],
    )
    assert clean_title("Plain title") == ("Plain title", [])
    _, tracker = _run(HAULING)
    assert tracker.contracts[C2].title == "Haul Cargo for Red Wind"
    assert tracker.contracts[C2].tags == ["300 Rep", "BP"]


def test_sharing_your_own_contract_out_does_not_mark_it_shared():
    _, tracker = _run(HAULING)  # C1 is pushed out after it's held
    assert not tracker.contracts[C1].shared


def test_a_share_is_matched_by_its_real_id():
    push = next(line for line in HAULING if "missionId[2222" in line and "<MissionShared>" in line)
    accept = next(line for line in HAULING if "Accepted:  Haul Cargo for Red Wind" in line)
    _, tracker = _run([push, accept])  # no Contract Shared line needed
    assert tracker.contracts[C2].shared


def test_mission_ended_gives_the_outcome():
    _, tracker = _run(
        [ACCEPT, f"<MissionEnded> mission_id {C1} - mission_state MISSION_STATE_FAILED"]
    )
    assert tracker.contracts[C1].outcome == "Fail"


def test_the_login_re_announce_is_one_contract():
    _, tracker = _run(HAULING)
    assert len(tracker.contracts) == 2  # the repeated accept, in another case, is the same one


def test_a_share_marks_the_next_accept_as_shared():
    _, tracker = _run(HAULING)
    assert tracker.contracts[C2].shared
    assert not tracker.contracts[C1].shared


def test_objectives_and_outcomes():
    _, tracker = _run(HAULING)
    c1, c2 = tracker.contracts[C1], tracker.contracts[C2]
    assert c1.objectives == ["Deliver 0/24 SCU of Agricium to Port Tressler"]
    assert c1.outcome == "Complete" and c2.outcome == "Abandon"
    assert not tracker.open_contracts()


def test_a_re_announce_after_login_keeps_the_earliest_time():
    later = ACCEPT.replace("20:01:10.004", "21:00:00.000")
    _, tracker = _run([later, ACCEPT])
    assert tracker.contracts[C1].accepted.hour == 20


def test_unknown_and_broken_lines_are_ignored():
    parser, tracker = _run(["", "garbage", "<not a time> Contract Accepted", "\x00\x01"])
    assert not tracker.contracts
    assert line_time("<2026-99-99T00:00:00Z> x") is None


def test_a_quiet_log_is_noticed_only_once_missions_show_up():
    menu = [f"<2026-12-01T20:{m:02d}:00.000Z> [Notice] nothing" for m in range(0, 15)]
    parser, _ = _run(menu)
    assert parser.missing() == []  # never left the menu: nothing was due
    moved = menu + [f"<2026-12-01T20:20:00.000Z> [Notice] <EndMission> MissionId[{C1}]"]
    parser, _ = _run(moved)
    assert parser.missing() == ["notification"]  # missions ran, but no notification matched
    parser, _ = _run(HAULING)
    assert parser.missing() == []


# -- tailer --
def test_the_tailer_reads_whole_lines_and_waits_for_the_rest(tmp_path):
    log = tmp_path / "Game.log"
    log.write_bytes(b"one\ntwo\nthr")
    got: list[str] = []
    t = Tailer(log, got.extend)
    assert t.poll() == 2 and got == ["one", "two"]
    assert t.poll() == 0
    with open(log, "ab") as f:
        f.write(b"ee\r\nfour\n")
    t.poll()
    assert got == ["one", "two", "three", "four"]


def test_the_tailer_starts_over_on_a_new_session(tmp_path):
    log = tmp_path / "Game.log"
    log.write_bytes(b"old session line\nanother\n")
    got: list[str] = []
    sessions: list[int] = []
    t = Tailer(log, got.extend, lambda: sessions.append(1))
    t.poll()
    log.unlink()  # the game moves it to logbackups/ and starts a new one
    assert t.poll() == 0
    log.write_bytes(b"new\n")
    t.poll()
    assert sessions == [1] and got[-1] == "new"


def test_the_tailer_can_skip_what_is_already_there(tmp_path):
    log = tmp_path / "Game.log"
    log.write_bytes(b"before\n")
    got: list[str] = []
    t = Tailer(log, got.extend, from_start=False)
    with open(log, "ab") as f:
        f.write(b"after\n")
    t.poll()
    assert got == ["after"]


def test_the_tailer_never_keeps_the_log_open(tmp_path):
    log = tmp_path / "Game.log"
    log.write_bytes(b"a\n")
    t = Tailer(log, lambda lines: None)
    t.poll()
    log.rename(tmp_path / "moved.log")  # fails on Windows if a handle were still open
    assert t.poll() == 0


def test_the_game_log_code_never_writes_or_sends():
    """Read-only: no write modes, no network modules anywhere in dudecmd/gamelog."""
    folder = Path(__file__).parents[1] / "dudecmd" / "gamelog"
    for py in folder.glob("*.py"):
        tree = ast.parse(py.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import | ast.ImportFrom):
                names = [a.name for a in node.names] + [getattr(node, "module", "") or ""]
                assert not any(
                    n.split(".")[0] in {"socket", "urllib", "http", "requests"} for n in names
                ), py
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert node.value not in {"w", "wb", "a", "ab", "r+", "r+b", "w+"}, py
            if isinstance(node, ast.Attribute):
                assert node.attr not in {"write_text", "write_bytes", "unlink", "rename"}, py
