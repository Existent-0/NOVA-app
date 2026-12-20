"""StarStrings: when to check, what's safe to touch, and the install itself."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest

from dudecmd import starstrings as ss

URL = "https://github.com/MrKraken/StarStrings/releases/download/latest/StarStrings-LIVE.zip"


def ini(build: str, extra: str = "") -> bytes:
    return (
        "\ufeffitem_a=Thing\n"
        f"ui_pregame_persistentuniverse_desc=Pack.\\n\\nStarStrings for game version "
        f"sc-alpha-5.0.0_live_{build}\n{extra}"
    ).encode()


def zipped(data: bytes, name: str = "Data/Localization/english/global.ini") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("USER.cfg", "g_language = english\n")
        z.writestr(name, data)
    return buf.getvalue()


def release(name: str = "SC LIVE Build (release-2026-12-19-5fedd3b)") -> bytes:
    return json.dumps(
        {"name": name, "assets": [{"name": ss.ASSET_NAME, "browser_download_url": URL}]}
    ).encode()


@pytest.fixture
def live(tmp_path) -> Path:
    ch = tmp_path / "StarCitizen" / "LIVE"
    ch.mkdir(parents=True)
    (ch / "Data.p4k").write_bytes(b"")
    set_build(ch, "13468618")
    return ch


def set_build(ch: Path, build: str) -> None:
    (ch / "build_manifest.id").write_text(
        json.dumps({"Data": {"RequestedP4ChangeNum": build}}), encoding="utf-8"
    )


def put_ini(ch: Path, data: bytes) -> None:
    p = ch / ss.INI_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


class FakeGitHub:
    def __init__(self, body: bytes, zip_blob: bytes, etag: str = '"e1"') -> None:
        self.body, self.zip, self.etag = body, zip_blob, etag
        self.gets: list[str | None] = []
        self.downloads = 0

    def get(self, url, etag=None):
        self.gets.append(etag)
        if etag and etag == self.etag:
            return 304, b"", etag
        return 200, self.body, self.etag

    def download(self, url):
        self.downloads += 1
        return self.zip


def run(ch, state, data_dir, gh, *, running=False):
    return ss.run_check(
        ch, state, data_dir, game_running=running, get=gh.get, download=gh.download, now=1000.0
    )


def test_reads_build_and_stamp(live):
    assert ss.game_build(live) == "13468618"
    assert ss.stamp_of(ini("13468618")) == ("sc-alpha-5.0.0_live_13468618", "13468618")
    assert ss.stamp_of(b"item_a=Ding\n") is None


def test_schedule_patch_now_then_30_minutes_else_6_hours(live):
    put_ini(live, ini("13468618"))
    assert ss.due({}, live, now=5000)  # never checked
    seen = {"last_check": 1000, "game_build": "13468618"}
    assert ss.next_check_in(seen, live, now=1000 + 3600) == ss.QUIET_S - 3600
    assert ss.due(seen, live, now=1000 + ss.QUIET_S)
    set_build(live, "13500000")  # a patch: the build changed since the last check
    assert ss.due(seen, live, now=1060)
    seen["game_build"] = "13500000"  # checked; StarStrings hasn't caught up yet
    assert ss.next_check_in(seen, live, now=1060) == ss.BEHIND_S - 60
    assert ss.due(seen, live, now=1000 + ss.BEHIND_S)
    put_ini(live, ini("13500000"))  # it caught up: back to every 6 hours
    assert not ss.due(seen, live, now=1000 + ss.BEHIND_S)


def test_a_check_remembers_the_game_build(live, tmp_path):
    put_ini(live, ini("13468618"))
    state: dict = {}
    run(live, state, tmp_path, FakeGitHub(release(), zipped(ini("13468618"))))
    assert state["game_build"] == "13468618"
    assert not ss.due(state, live, now=1000 + 60)


def test_installs_and_keeps_the_previous_copy(live, tmp_path):
    put_ini(live, ini("13400000"))
    state: dict = {}
    gh = FakeGitHub(release(), zipped(ini("13468618")))
    res = run(live, state, tmp_path / "data", gh)
    assert res.message == "StarStrings updated for game build 13468618."
    assert ss.installed(live).build == "13468618"
    assert ss.stamp_of(ss.backup_path(tmp_path / "data").read_bytes())[1] == "13400000"
    assert (live / "user.cfg").read_bytes() == b"g_language = english\r\n"
    assert state["etag"] == '"e1"' and state["release"].startswith("SC LIVE")
    assert state["last_check"] == 1000.0


def test_unchanged_release_downloads_nothing(live, tmp_path):
    put_ini(live, ini("13468618"))
    gh = FakeGitHub(release(), zipped(ini("13468618")))
    state: dict = {}
    run(live, state, tmp_path, gh)  # first time: downloads once to compare
    assert gh.downloads == 1
    res = run(live, state, tmp_path, gh)  # 304 from GitHub
    assert res.message == "" and gh.downloads == 1 and gh.gets[-1] == '"e1"'


def test_waits_for_the_game_to_close(live, tmp_path):
    put_ini(live, ini("13400000"))
    gh = FakeGitHub(release(), zipped(ini("13468618")))
    res = run(live, {}, tmp_path, gh, running=True)
    assert res.waiting
    assert ss.installed(live).build == "13400000"  # untouched while it runs
    res = ss.install_waiting(live, tmp_path)
    assert res.message.endswith("13468618.")
    assert ss.installed(live).build == "13468618"
    assert not ss.staged_path(tmp_path).exists()


def test_leaves_a_translation_alone(live, tmp_path):
    put_ini(live, b"item_a=Ding\n")  # someone's German pack
    gh = FakeGitHub(release(), zipped(ini("13468618")))
    state: dict = {}
    with pytest.raises(ss.StarStringsError, match="Another global.ini"):
        run(live, state, tmp_path, gh)
    assert (live / ss.INI_PATH).read_bytes() == b"item_a=Ding\n"
    assert state["last_check"] == 1000.0  # so it doesn't ask again straight away
    assert gh.gets == []


def test_leaves_another_language_alone(live, tmp_path):
    (live / "user.cfg").write_text("r_DisplayInfo = 0\ng_language = german_(germany)\n")
    gh = FakeGitHub(release(), zipped(ini("13468618")))
    with pytest.raises(ss.StarStringsError, match="german"):
        run(live, {}, tmp_path, gh)
    assert not (live / ss.INI_PATH).exists()


def test_only_live(tmp_path):
    ptu = tmp_path / "PTU"
    ptu.mkdir()
    (ptu / "Data.p4k").write_bytes(b"")
    with pytest.raises(ss.StarStringsError, match="LIVE"):
        ss.check_install_allowed(ptu)


def test_adds_language_to_an_existing_user_cfg(live):
    (live / "user.cfg").write_bytes(b"r_DisplayInfo = 0")
    assert ss.set_language(live)
    assert (live / "user.cfg").read_bytes() == b"r_DisplayInfo = 0\r\ng_language = english\r\n"
    assert not ss.set_language(live)  # already set: left as is


def test_rejects_a_zip_that_isnt_starstrings(live, tmp_path):
    gh = FakeGitHub(release(), zipped(b"item_a=Thing\n"))
    with pytest.raises(ss.StarStringsError, match="didn't look like"):
        run(live, {}, tmp_path, gh)
    gh = FakeGitHub(release(), zipped(ini("1"), name="other.ini"))
    with pytest.raises(ss.StarStringsError, match="didn't have"):
        run(live, {}, tmp_path, gh)
    gh = FakeGitHub(release(), b"not a zip")
    with pytest.raises(ss.StarStringsError, match="damaged"):
        run(live, {}, tmp_path, gh)
    assert not (live / ss.INI_PATH).exists()


def test_304_with_nothing_installed_asks_again(live, tmp_path):
    gh = FakeGitHub(release(), zipped(ini("13468618")))
    state = {"etag": '"e1"', "release": "SC LIVE Build (release-2026-12-19-5fedd3b)"}
    run(live, state, tmp_path, gh)
    assert gh.gets == ['"e1"', None]
    assert ss.installed(live).build == "13468618"


def test_status_text(live, tmp_path):
    assert ss.status_text(None) == "Add your LIVE game folder first."
    assert ss.status_text(live) == "Not installed yet."
    put_ini(live, ini("13468618"))
    assert ss.status_text(live) == "Installed for game build 13468618."
    set_build(live, "13500000")
    assert ss.status_text(live) == "Installed for build 13468618. The game is now on 13500000."
    assert ss.status_text(tmp_path / "PTU") == "Only for the LIVE game."
