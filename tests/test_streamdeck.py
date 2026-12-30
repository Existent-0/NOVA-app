"""Stream Deck: the plug-in file, the local link it talks to, and Settings › Stream Deck."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
import zipfile

import pytest
from test_voice import FakeFeedback, index  # noqa: F401

from dudecmd import system
from dudecmd.input.base import RecordingSender
from dudecmd.pipeline import ActivityLog, VoicePipeline
from dudecmd.store.commands import Sequence, SequenceStep
from dudecmd.streamdeck import (
    APP_ACTION,
    KEYBIND_ACTION,
    OVERLAY_ACTION,
    PLUGIN_UUID,
    SEQUENCE_ACTION,
    link,
    plugin,
)

GEAR = "ship_general/v_toggle_gear"


@pytest.fixture
def service(index, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(link, "link_path", lambda: tmp_path / "link" / "streamdeck.json")
    from dudecmd.matching.matcher import Matcher
    from dudecmd.service import VoiceService
    from dudecmd.store.config import load_config

    s = VoiceService(load_config())
    s.set_index(index)
    s.matcher = Matcher()
    s.feedback = FakeFeedback()
    s.feedback._cache = {}  # Settings › Save reapplies the voice
    s.pipeline = VoicePipeline(
        engine=None,
        matcher=s.matcher,
        commands=s.commands,
        index=index,
        sender=RecordingSender(),
        guard=None,
        feedback=s.feedback,
        activity=ActivityLog(None),
    )
    yield s
    if s.streamdeck is not None:
        s.streamdeck.stop()


def add_sequence(service, name: str, group: str = "", enabled: bool = True) -> Sequence:
    seq = service.commands.add_sequence(name)
    seq.steps = [SequenceStep(action_id=GEAR)]
    seq.group = service.commands.ensure_group(group)
    seq.enabled = enabled
    return seq


# -- the plug-in file -------------------------------------------------------------------------


def test_plugin_version_has_four_numbers():
    assert plugin.plugin_version("0.13.0") == "0.13.0.0"
    assert plugin.plugin_version("1.2") == "1.2.0.0"
    assert plugin.plugin_version("0.14.0-beta.2") == "0.14.0.0"


def test_packed_plugin_has_everything_its_manifest_names(tmp_path):
    path = plugin.build(tmp_path / plugin.FILE_NAME, app_version="0.13.0")
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        root = f"{PLUGIN_UUID}.sdPlugin/"
        assert all(n.startswith(root) for n in names)  # one folder, as Stream Deck expects
        m = json.loads(z.read(root + "manifest.json"))
    assert m["UUID"] == PLUGIN_UUID
    assert m["Version"] == "0.13.0.0"
    assert [a["UUID"] for a in m["Actions"]] == [
        KEYBIND_ACTION,
        SEQUENCE_ACTION,
        OVERLAY_ACTION,
        f"{PLUGIN_UUID}.live",
        APP_ACTION,
    ]
    assert [a["Name"] for a in m["Actions"]] == [
        "Keybinds",
        "Sequences",
        "Overlays",
        "Live Status",
        "NOVA",
    ]
    assert root + m["CodePath"] in names
    # The plug-in icon must be PNG, at both sizes; the rest may be SVG.
    assert {root + m["Icon"] + ".png", root + m["Icon"] + "@2x.png"} <= names

    def image(p: str) -> bool:
        return any(root + p + ext in names for ext in (".svg", ".png"))

    assert image(m["CategoryIcon"])
    for a in m["Actions"]:
        assert image(a["Icon"])
        assert root + a["PropertyInspectorPath"] in names
        assert len(a["States"]) == 1 and image(a["States"][0]["Image"])
        folder = a["States"][0]["Image"].rsplit("/", 1)[0]
        for extra in ("key-off", "key-named", "key-named-off"):  # set by bin/plugin.js
            assert root + f"{folder}/{extra}.svg" in names
    assert root + "ui/fonts/Lato-Regular.ttf" in names
    assert root + "ui/fonts/Lato-OFL.txt" in names  # the font license travels with it
    assert not any("/logs/" in n for n in names)


def test_installed_version_reads_stream_decks_copy(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert plugin.installed_version() is None
    folder = plugin.installed_dir()
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({"Version": plugin.plugin_version()}))
    assert not plugin.is_older(plugin.installed_version())
    (folder / "manifest.json").write_text(json.dumps({"Version": "0.1.0.0"}))
    assert plugin.is_older(plugin.installed_version())
    (folder / "manifest.json").write_text(json.dumps({"Version": "99.0.0.10"}))
    assert not plugin.is_older(plugin.installed_version())  # 10 > 9, not "1" < "9"


# -- what a button can pick -------------------------------------------------------------------


def test_catalog_lists_pressable_keybinds_in_both_views(service):
    off = add_sequence(service, "Off One", enabled=False)
    loose = add_sequence(service, "Loose")
    grouped = add_sequence(service, "Landing", "Flight")
    service.commands.add(GEAR, ["landing gear"]).bind_choice = None
    data = link.catalog(service)
    items = data["keybinds"]["items"]
    assert items[GEAR] == {"name": "Landing Gear (Toggle)", "keys": "Left Alt + G", "art": False}
    unpressable = [a.id for a in service.index.actions if not service.voice_binds(a)]
    assert unpressable and not set(unpressable) & set(items)  # joystick-only, unbound, axes
    views = data["keybinds"]["views"]
    for view in ("categorized", "in_game"):
        ids = [i for g in views[view] for i in g["ids"]]
        assert sorted(ids) == sorted(items)  # every keybind, once, in each view
    names = [g["name"] for g in views["categorized"]]
    assert names == sorted(names, key=lambda n: (n == "Other", n.lower()))
    in_game = [a.id for a in service.index.actions if a.id in items]
    assert [i for g in views["in_game"] for i in g["ids"]] == in_game  # the game's order
    seqs = data["sequences"]
    assert seqs["groups"] == [
        {"name": "", "ids": [off.id, loose.id]},
        {"name": "Flight", "ids": [grouped.id]},
    ]
    assert seqs["items"][off.id] == {"name": "Off One", "on": False}
    assert data["ready"] and data["view"] == "categorized"
    assert link.catalog(service)["rev"] == data["rev"]
    grouped.name = "Landing Prep"
    assert link.catalog(service)["rev"] != data["rev"]  # a rename shows up on the key


def test_run_presses_keybinds_and_sequences_like_voice(service):
    p = service.pipeline
    sender = p.sender
    assert link.run(service, "keybind", GEAR) is None
    p.run_job(p._exec_q.get_nowait())
    assert "down g" in sender.sequence() and "up g" in sender.sequence()
    assert p.activity.entries[-1].transcript == link.SOURCE  # Diagnostics says where from
    seq = add_sequence(service, "Gear")
    assert link.run(service, "sequence", seq.id) is None
    assert service.pipeline.feedback.played == []  # no reply: the key press is the answer
    seq.enabled = False
    assert link.run(service, "sequence", seq.id) == link.OFF_SEQUENCE
    assert link.run(service, "sequence", "gone") == link.GONE_SEQUENCE
    assert link.run(service, "keybind", unpressable(service)) is not None
    service.pipeline = None
    assert link.run(service, "keybind", GEAR) == link.NOT_READY


def unpressable(service) -> str:
    return next(a.id for a in service.index.actions if not service.voice_binds(a))


# -- the link ---------------------------------------------------------------------------------


def call(port, path, token=None, body=None, headers=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method="POST" if body else "GET")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    data = json.dumps(body).encode() if body else None
    try:
        with urllib.request.urlopen(req, data, timeout=5) as res:  # noqa: S310 - our own link
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as exc:
        return exc.code, None


def test_link_answers_only_the_plugin(service):
    service.config["streamdeck"]["enabled"] = True
    service.apply_streamdeck()
    lk = service.streamdeck
    info = json.loads(lk.path.read_text(encoding="utf-8"))
    port, token = info["port"], info["token"]
    assert not lk.connected()
    assert call(port, "/v1/catalog")[0] == 403  # no token
    assert call(port, "/v1/catalog", "wrong")[0] == 403
    origin = {"Origin": "https://example.com"}
    assert call(port, "/v1/catalog", token, headers=origin)[0] == 403  # a web page
    assert call(port, "/v1/catalog", token, headers={"Host": "evil.example"})[0] == 403
    code, data = call(port, "/v1/catalog", token)
    assert code == 200 and GEAR in data["keybinds"]["items"] and lk.connected()
    code, same = call(port, f"/v1/catalog?rev={data['rev']}", token)
    assert same == {"rev": data["rev"], "same": True, "ready": True, "note": ""}
    code, ran = call(port, "/v1/run", token, {"kind": "keybind", "id": GEAR})
    assert ran == {"ok": True, "reason": ""}
    code, ran = call(port, "/v1/run", token, {"kind": "sequence", "id": "gone"})
    assert ran == {"ok": False, "reason": link.GONE_SEQUENCE}
    assert call(port, "/v1/run", token, {"kind": "keybind"})[0] == 400
    service.config["streamdeck"]["enabled"] = False
    service.apply_streamdeck()
    assert service.streamdeck is None and not lk.path.exists()  # its file goes with it


def test_link_leaves_a_newer_link_file_alone(service):
    lk = link.StreamDeckLink(service)
    assert lk.start() is None
    lk.path.write_text(json.dumps({"port": 1, "token": "someone else"}), encoding="utf-8")
    lk.stop()
    assert lk.path.exists()


# -- Settings › Stream Deck ---------------------------------------------------------------------


@pytest.fixture
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_settings_page_installs_and_turns_buttons_on(service, qapp, tmp_path, monkeypatch):
    from dudecmd import system
    from dudecmd.ui.settings import SettingsDialog

    monkeypatch.setattr(system, "IS_WINDOWS", True)  # elsewhere the page is grayed out
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    opened = []
    monkeypatch.setattr(plugin.os, "startfile", opened.append, raising=False)
    d = SettingsDialog(service, start_page="Stream Deck")
    assert d.current_page() == "Macro Pad"  # the old name still opens it
    assert not d.sd_enabled.isChecked()
    assert d.sd_status.text() == "Off"
    assert d.sd_plugin_row.hint() in (
        "Not installed yet.",
        "Stream Deck isn't installed on this PC.",
    )
    d.sd_install.click()
    assert opened == [str(plugin.package_path())] and plugin.package_path().is_file()
    assert d.sd_enabled.isChecked() and service.config["streamdeck"]["enabled"]
    assert service.streamdeck is not None and service.streamdeck.running  # on straight away
    assert d.sd_note.isVisible() or not d.isVisible()
    d._sd_refresh()
    assert d.sd_status.text() == "Waiting for a macro pad"
    service.streamdeck.seen()
    d._sd_refresh()
    assert d.sd_status.text() == "Connected"
    assert d.result_config()["streamdeck"] == {
        "enabled": True,
        "text_size": 100,
        "on_overlay": False,
    }
    d.sd_enabled.setChecked(False)
    d.accept()
    assert service.streamdeck is None
    d.deleteLater()


def test_stream_deck_is_off_until_turned_on():
    from dudecmd.store.config import DEFAULTS

    assert DEFAULTS["streamdeck"] == {"enabled": False, "text_size": 100, "on_overlay": False}


def test_the_plug_in_file_goes_in_its_own_folder_beside_the_app(tmp_path, monkeypatch):
    from dudecmd.streamdeck import plugin

    monkeypatch.delenv("DUDECMD_HOME", raising=False)
    monkeypatch.setattr(plugin, "_base", lambda: tmp_path / "app")
    (tmp_path / "app").mkdir()
    assert plugin.package_path() == tmp_path / "app" / plugin.PLUGIN_DIR / plugin.FILE_NAME
    assert plugin.package_path(plugin.DOCK).name == "NOVA for VSD Stream Dock.sdPlugin"
    ran = []
    monkeypatch.setattr(plugin, "build", lambda target="elgato": plugin.package_path(target))
    monkeypatch.setattr(plugin.subprocess, "Popen", ran.append)
    path = plugin.show_file()
    # Quoted after the comma: Explorer opens Documents instead when a path with a space
    # comes quoted as a whole.
    assert ran == [f'explorer /select,"{path}"']


def _echo_server():
    """A bare WebSocket server on 127.0.0.1 that sends back every text frame (unmasked,
    as servers do), in two pieces to test reassembly."""
    import base64
    import hashlib
    import socket
    import threading

    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def serve():
        conn, _ = srv.accept()
        req = b""
        while b"\r\n\r\n" not in req:
            req += conn.recv(4096)
        key = next(
            line.split(b":", 1)[1].strip()
            for line in req.split(b"\r\n")
            if line.lower().startswith(b"sec-websocket-key")
        )
        accept = base64.b64encode(
            hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest()
        )
        conn.sendall(
            b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
            b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n"
        )
        buf = b""
        while True:
            chunk = conn.recv(65536)
            if not chunk:
                return
            buf += chunk
            while len(buf) >= 2:
                n, at = buf[1] & 0x7F, 2
                if n == 126:
                    n, at = int.from_bytes(buf[2:4], "big"), 4
                elif n == 127:
                    n, at = int.from_bytes(buf[2:10], "big"), 10
                if len(buf) < at + 4 + n:
                    break
                mask, data = buf[at : at + 4], buf[at + 4 : at + 4 + n]
                buf = buf[at + 4 + n :]
                text = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
                if text == b"bye":
                    conn.sendall(b"\x88\x00")
                    conn.close()
                    return
                half = len(text) // 2
                for fin, op, part in ((0, 1, text[:half]), (0x80, 0, text[half:])):
                    m = len(part)
                    head = bytes([fin | op])
                    if m < 126:
                        head += bytes([m])
                    else:
                        head += bytes([126]) + m.to_bytes(2, "big")
                    conn.sendall(head + part)

    threading.Thread(target=serve, daemon=True).start()
    return srv.getsockname()[1]


def _node() -> str:
    import shutil
    from pathlib import Path

    found = [
        Path(r"C:\Program Files (x86)\VSD Craft\node\node20.exe"),  # the one that matters
        *Path(r"C:\Program Files\Elgato\StreamDeck").glob("nodejs/*/node.exe"),
    ]
    node = next((str(f) for f in found if f.is_file()), None) or shutil.which("node")
    if node is None:
        pytest.skip("no Node.js here")
    return node


def test_the_plug_ins_own_websocket_works_on_node_without_one():
    """VSD Craft runs plug-ins on Node.js 20, which has no WebSocket built in."""
    import subprocess

    from dudecmd.streamdeck import plugin

    node = _node()
    port = _echo_server()
    script = (
        "const { LiteSocket } = require(process.argv[1]);"
        "const ws = new LiteSocket(`ws://127.0.0.1:${process.argv[2]}`);"
        "const got = [];"
        "ws.addEventListener('open', () => { ws.send('héllo'); ws.send('x'.repeat(70000)); });"
        "ws.addEventListener('message', (e) => { got.push(e.data.length);"
        " if (got.length === 2) ws.send('bye'); });"
        "ws.addEventListener('close', () => { console.log(JSON.stringify(got)); });"
    )
    out = subprocess.run(  # noqa: S603
        [node, "-e", script, str(plugin.source_dir() / "bin" / "plugin.js"), str(port)],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert out.stdout.strip() == "[5,70000]", out.stderr


def test_the_stream_dock_plug_in_has_its_own_manifest_and_png_pictures(tmp_path, qapp):
    """VSD Stream Dock: the older SDK, Node.js 20, and PNG pictures it finds by name."""
    path = plugin.build(tmp_path / "dock.sdPlugin", app_version="0.13.0", target=plugin.DOCK)
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        root = f"{PLUGIN_UUID}.sdPlugin/"
        m = json.loads(z.read(root + "manifest.json"))
    assert m["SDKVersion"] == 1 and m["Nodejs"] == {"Version": "20"}
    assert m["CodePathWin"] == "bin/plugin.js" and root + m["CodePathWin"] in names
    assert "Stream Dock" in m["Description"] and "$schema" not in m
    pictures = [m["Icon"], m["CategoryIcon"]]
    for a in m["Actions"]:
        pictures += [a["Icon"], *(st["Image"] for st in a["States"])]
    assert all(root + pic + ".png" in names for pic in pictures)


# -- key pictures -----------------------------------------------------------------------------


def _key_lines():
    from dudecmd.streamdeck import keyart

    text = (keyart._root() / "keys.txt").read_text(encoding="utf-8")
    return [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]


def test_every_key_picture_line_is_complete_and_its_glyph_is_there():
    from dudecmd.streamdeck import keyart

    lines = _key_lines()
    keys = keyart.parse("\n".join(lines))
    assert len(keys) == len(lines) > 650  # every line reads, and no keybind twice
    cig = keyart._root() / "cig"
    for kid, k in keys.items():
        amap, _, name = kid.partition("/")
        assert amap and name and " " not in kid, kid
        glyph = k.glyph.partition("+")[0].partition("@")[0]
        if glyph.startswith("void:"):
            assert glyph[5:] in keyart.VOID, kid
        else:
            assert (cig / f"{glyph}.svg").is_file(), kid
        assert k.chip in keyart.CHIPS or k.chip.isdigit() or not k.chip, kid
        assert k.caption and len(k.caption) <= 18 and k.caption.strip() == k.caption, kid
    used = {k.glyph.partition("+")[0].partition("@")[0] for k in keys.values()}
    assert {f.stem for f in cig.glob("*.svg")} <= used  # no icon shipped for nothing


def test_only_icons_cig_licenses_are_shipped_with_their_notice():
    """Star Citizen icons come only from CIG's licensed StarDeck set, never the game files,
    and never its logos (the licence covers copyright, not trademarks)."""
    from dudecmd.streamdeck import keyart

    cig = keyart._root() / "cig"
    notice = (cig / "LICENSE.md").read_text(encoding="utf-8")
    assert "use, copy, modify and redistribute" in notice and "keep this notice" in notice
    assert not (keyart._root() / "game").exists()
    names = {f.stem.lower() for f in cig.glob("*.svg")}
    assert not any("logo" in n or "brand" in n or "emblem" in n for n in names)
    root = keyart._root().parent.parent
    svgs = [p for p in (root / "assets").rglob("*.svg") if "keyart" in p.parts]
    assert all(p.parent == cig for p in svgs)


def test_toggle_families_have_matching_on_and_off_keys():
    from dudecmd.streamdeck import keyart

    keys = keyart.keys()
    assert keys["spaceship_movement/v_vtol_toggle"].caption == "VTOL"
    assert keys["spaceship_movement/v_vtol_on"].look == "on"
    assert keys["spaceship_movement/v_vtol_off"].look == "off"
    for kid, k in keys.items():
        if k.look == "on" and kid.endswith("_on"):
            off = keys.get(kid[:-3] + "_off")
            assert off is not None and off.look == "off" and off.glyph == k.glyph, kid


def test_key_pictures_draw_and_are_kept(qapp):
    from dudecmd.streamdeck import keyart

    kid = "spaceship_movement/v_toggle_landing_system"
    png = keyart.keybind_png(kid)
    assert png[1:4] == b"PNG" and keyart.keybind_png(kid) is png  # drawn once
    assert keyart.keybind_png(kid, caption=False) != png
    assert keyart.keybind_png(kid, dim=True) != png
    assert keyart.keybind_png("nothing/like_this") is None
    seq = keyart.sequence_png("Power Down and Lock Up Everything Twice Over")
    assert seq[1:4] == b"PNG" and keyart.sequence_png("Off", on=False) != seq


def test_link_hands_out_key_pictures(service, monkeypatch):
    from dudecmd.streamdeck import keyart

    monkeypatch.setattr(
        keyart, "_keys", {GEAR: keyart.Key("icon_common_landing_gear", "toggle", "Gear", "ready")}
    )
    seq = add_sequence(service, "Landing Prep")
    item = link.catalog(service)["keybinds"]["items"][GEAR]
    assert item["art"] is True and "short" not in item  # "Gear" is in its name already
    keyart._keys[GEAR] = keyart.Key("icon_common_landing_gear", "", "Wheels", "ready")
    assert link.catalog(service)["keybinds"]["items"][GEAR]["short"] == "Wheels"  # for Search
    service.config["streamdeck"]["enabled"] = True
    service.apply_streamdeck()
    info = json.loads(service.streamdeck.path.read_text(encoding="utf-8"))
    port, token = info["port"], info["token"]
    assert call(port, f"/v1/art?kind=keybind&id={GEAR}")[0] == 403  # no token
    code, data = call(port, f"/v1/art?kind=keybind&id={GEAR}&dim=1", token)
    assert code == 200 and data["image"].startswith("data:image/png;base64,")
    code, data = call(port, f"/v1/art?kind=sequence&id={seq.id}&caption=0", token)
    assert code == 200 and data["image"].startswith("data:image/png;base64,")
    assert call(port, "/v1/art?kind=keybind&id=nothing/here", token)[0] == 404
    assert call(port, "/v1/art?kind=sequence&id=gone", token)[0] == 404
    _, small = call(port, f"/v1/art?kind=keybind&id={GEAR}", token)
    _, big = call(port, f"/v1/art?kind=keybind&id={GEAR}&text=180", token)
    assert big["image"] != small["image"]
    assert link.catalog(service)["textSize"] == 100
    assert call(port, "/v1/text-size", token, {"size": 140}) == (200, {"size": 140})
    assert call(port, "/v1/text-size", token, {"size": 9000}) == (200, {"size": 250})
    assert service.config["streamdeck"]["text_size"] == 250
    assert link.catalog(service)["textSize"] == 250
    assert call(port, "/v1/text-size", token, {"size": 140})[1] == {"size": 140}


PAINT_JS = r"""
const { Plugin } = require(process.argv[1]);
const sent = [];
const p = new Plugin({});
p.send = (m) => sent.push(m);
p.link.status = "ready";
p.link.catalog = {
  keybinds: {
    items: { "a/gear": { name: "Gear", art: true }, "a/plain": { name: "Plain", art: false } },
  },
  sequences: { items: { s1: { name: "Landing Prep", on: true } } },
  art: "v1",
};
let drawn = "";
p.link.art = async (kind, id, caption, dim, text) =>
  id === "a/plain" ? null : `data:image/png;base64,${drawn}${id}-${caption}-${dim}-${text}`;
const KB = "io.github.existent-0.voidcommand.keybind";
const SQ = "io.github.existent-0.voidcommand.sequence";
const last = (ctx) => {
  const img = sent.filter((m) => m.context === ctx && m.event === "setImage").pop();
  const title = sent.filter((m) => m.context === ctx && m.event === "setTitle").pop();
  return [(img.payload.image || "").slice(0, 80), title.payload.title || ""];
};
(async () => {
  const appear = (context, action, settings) =>
    p.handle({ event: "willAppear", context, action, payload: { settings } });
  await appear("k1", KB, { id: "a/gear" });
  await appear("k2", KB, { id: "a/plain" });
  await appear("k3", SQ, { id: "s1" });
  await appear("k4", KB, { id: "a/gear", showName: false });
  await appear("k5", KB, { id: "a/gear", textSize: 150 });
  await new Promise((r) => setTimeout(r, 50));
  const lit = ["k1", "k2", "k3", "k4", "k5"].map(last);
  p.link.status = "off";
  p.paintAll();
  const off = ["k1", "k2", "k3"].map(last);
  p.link.status = "ready";
  drawn = "new-"; // NOVA updated, and draws its pictures differently
  p.paintAll();
  await new Promise((r) => setTimeout(r, 50));
  const same = last("k1");
  p.link.catalog.art = "v2";
  p.paintAll();
  await new Promise((r) => setTimeout(r, 50));
  clearTimeout(p.timer);
  console.log(JSON.stringify({ lit, off, same, redrawn: last("k1") }));
  process.exit(0);
})();
"""


def test_the_plug_in_shows_novas_key_pictures():
    """Keys get NOVA's picture (no title over it), lit or dimmed; keybinds
    with no picture keep the plain key and their name."""
    import subprocess

    out = subprocess.run(  # noqa: S603
        [_node(), "-e", PAINT_JS, str(plugin.source_dir() / "bin" / "plugin.js")],
        capture_output=True,
        text=True,
        timeout=20,
    )
    got = json.loads(out.stdout)
    png = "data:image/png;base64,"
    assert got["lit"][0] == [png + "a/gear-true-false-100", ""]
    assert got["lit"][1][0].startswith("data:image/svg") and got["lit"][1][1] == "Plain"
    assert got["lit"][2] == [png + "s1-false-false-100", ""]
    assert got["lit"][3] == [png + "a/gear-false-false-100", ""]  # "Name on key" off
    assert got["lit"][4] == [png + "a/gear-true-false-150", ""]  # a size of its own
    assert got["off"][0] == [png + "a/gear-true-true-100", ""]  # dimmed while it can't run
    assert got["off"][1][0].startswith("data:image/svg") and got["off"][1][1] == "Plain"
    assert got["off"][2] == [png + "s1-false-true-100", ""]
    assert got["same"] == got["lit"][0]  # kept while NOVA's pictures are the same
    assert got["redrawn"] == [png + "new-a/gear-true-false-100", ""]  # fetched again


def test_every_glyph_is_a_drawable_picture(qapp):
    """A broken SVG draws nothing, and the key would show only its caption."""
    from PySide6.QtCore import QByteArray
    from PySide6.QtSvg import QSvgRenderer

    from dudecmd.streamdeck import keyart

    glyphs = {k.glyph.partition("+")[0].partition("@")[0] for k in keyart.keys().values()}
    for g in sorted(glyphs | {f"void:{n}" for n in keyart.VOID}):
        assert QSvgRenderer(QByteArray(keyart._svg(g))).isValid(), g
    with pytest.raises(FileNotFoundError):
        keyart._svg("../keys")  # no names with folders in them


def test_bigger_text_makes_room_by_shrinking_the_glyph(qapp):
    from PySide6.QtGui import QFontMetricsF

    from dudecmd.streamdeck import keyart

    key = keyart.Key("icon_common_landing_gear", "toggle", "Auto Precision Off", "ready")
    for size in (75, 100, 150, 200, 250):
        font, lines = keyart._caption_lines(key.caption.upper(), keyart.N - 32, size / 100)
        fm = QFontMetricsF(font)
        assert all(fm.horizontalAdvance(t) <= keyart.N - 32 for t in lines), size  # on the key
        assert keyart.draw_key(key, text_size=size).width() == keyart.N
    short = [
        keyart._caption_lines("GEAR", keyart.N - 32, s / 100)[0].pixelSize() for s in (75, 200)
    ]
    assert short[0] < short[1]
    assert keyart.text_size("abc") == 100 and keyart.text_size(10) == 50


# -- the Macro Pad helper: buttons work while NOVA is closed ------------------------


def test_the_app_tells_the_plug_in_how_to_start_the_helper_while_buttons_are_on(service):
    from dudecmd.streamdeck import helper

    service.config["streamdeck"]["enabled"] = True
    service.apply_streamdeck()
    launch = json.loads(helper.launch_path().read_text(encoding="utf-8"))
    assert launch["command"][-1] == helper.FLAG and launch["cwd"]
    assert json.loads(service.streamdeck.path.read_text(encoding="utf-8"))["helper"] is False
    service.config["streamdeck"]["enabled"] = False
    service.apply_streamdeck()
    assert not helper.launch_path().exists()  # turned off: Stream Deck can't start it


def test_the_helper_stops_when_nova_opens(service, monkeypatch):
    import threading

    from dudecmd import system
    from dudecmd.streamdeck import helper

    monkeypatch.setattr(system, "instance_running", lambda *a: False)

    service._helper = True
    service.config["streamdeck"]["enabled"] = True
    service.apply_streamdeck()
    lk = service.streamdeck
    info = json.loads(lk.path.read_text(encoding="utf-8"))
    assert info["helper"] is True and lk.helper
    lk.seen()
    assert helper.should_stop(lk) == ""
    assert helper.should_stop(lk, idle_s=-1)  # Stream Deck closed: nothing asks any more
    monkeypatch.setattr(system, "instance_running", lambda *a: True)
    assert helper.should_stop(lk) == "NOVA is open"
    monkeypatch.setattr(system, "instance_running", lambda *a: False)

    def helper_loop():  # what helper.run does once it's told
        lk.quit.wait(5)
        service.streamdeck = None
        lk.stop()

    threading.Thread(target=helper_loop, daemon=True).start()
    assert helper.stop_running(timeout_s=5)
    assert lk.quit.is_set() and not lk.path.exists()
    assert not helper.stop_running()  # nothing left to stop


def test_only_the_helper_can_be_told_to_quit(service):
    service.config["streamdeck"]["enabled"] = True
    service.apply_streamdeck()
    lk = service.streamdeck
    token = json.loads(lk.path.read_text(encoding="utf-8"))["token"]
    assert call(lk.port, "/v1/quit", token, {})[0] == 404  # the app itself stays
    assert not lk.quit.is_set()


def test_instance_running_sees_another_copy_without_taking_its_place():
    from dudecmd import system

    name = r"Local\NOVATest" if system.IS_WINDOWS else "nova-test"
    assert not system.instance_running(name)
    assert system.single_instance(name)
    try:
        assert system.instance_running(name)
    finally:
        system.release_single_instance()
    assert not system.instance_running(name)


@pytest.mark.skipif(not system.IS_WINDOWS, reason="Stream Deck and its helper are Windows only")
def test_the_plug_in_starts_the_helper_when_nova_is_closed(tmp_path):
    """No link file: the plug-in runs the command NOVA left for it, and only a
    NOVA or Python program."""
    import subprocess
    import sys

    from dudecmd.streamdeck import plugin

    folder = tmp_path / "NOVA"
    folder.mkdir()
    marker = tmp_path / "started.txt"
    launch = {
        "command": [sys.executable, "-c", f"open({str(marker)!r}, 'w').write('yes')"],
        "cwd": str(tmp_path),
    }
    (folder / "streamdeck-helper.json").write_text(json.dumps(launch), encoding="utf-8")
    script = (
        "const { Link } = require(process.argv[1]);"
        "const l = new Link();"
        "l.refresh().then((changed) => console.log(JSON.stringify([changed, l.status, l.wake()])));"
    )
    env = {**os.environ, "LOCALAPPDATA": str(tmp_path)}
    run = [_node(), "-e", script, str(plugin.source_dir() / "bin" / "plugin.js")]
    out = subprocess.run(run, capture_output=True, text=True, timeout=20, env=env)  # noqa: S603
    assert json.loads(out.stdout) == [True, "not-ready", True], out.stderr
    import time

    end = time.monotonic() + 10
    while not marker.exists() and time.monotonic() < end:
        time.sleep(0.1)
    assert marker.read_text() == "yes"
    marker.unlink()
    launch["command"][0] = r"C:\Windows\System32\cmd.exe"  # not ours: never run
    (folder / "streamdeck-helper.json").write_text(json.dumps(launch), encoding="utf-8")
    out = subprocess.run(run, capture_output=True, text=True, timeout=20, env=env)  # noqa: S603
    assert json.loads(out.stdout) == [True, "off", False], out.stderr


def test_a_helper_that_hangs_up_while_stopping_is_still_waited_for(tmp_path):
    """Asked to stop, it can close before its answer gets back. On a slow PC it then needs
    more than a moment to finish and remove its file."""
    import socket
    import threading
    import time

    from dudecmd.streamdeck import helper

    server = socket.create_server(("127.0.0.1", 0))
    path = tmp_path / "streamdeck.json"
    info = {"helper": True, "token": "t", "port": server.getsockname()[1]}
    path.write_text(json.dumps(info), encoding="utf-8")

    def helper_closing():
        conn, _ = server.accept()
        conn.recv(4096)
        conn.close()  # no answer
        time.sleep(2.5)
        path.unlink()

    t = threading.Thread(target=helper_closing, daemon=True)
    t.start()
    assert helper.stop_running(timeout_s=10, path=path)
    assert not path.exists()
    t.join(5)
    server.close()


def test_the_helper_serves_buttons_with_no_window_then_hands_over(tmp_path, monkeypatch, qapp):
    """helper.run start to finish: no speech model or microphone, the link answers, and it
    stops when NOVA asks."""
    import logging
    import threading

    from dudecmd import system
    from dudecmd.store.config import load_config, save_config
    from dudecmd.streamdeck import helper

    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(link, "link_path", lambda: tmp_path / "link" / "streamdeck.json")
    monkeypatch.setattr(system, "instance_running", lambda *a: False)
    monkeypatch.setattr(helper, "NAME", "NOVAHelperTest")
    cfg = load_config()
    cfg.setdefault("streamdeck", {})["enabled"] = True
    save_config(cfg)
    seen = {}

    def plug_in():  # what the plug-in does, then NOVA opening
        import time

        end = time.monotonic() + 20
        while not link.link_path().exists() and time.monotonic() < end:
            time.sleep(0.1)
        info = json.loads(link.link_path().read_text(encoding="utf-8"))
        seen["info"] = info
        seen["catalog"] = call(info["port"], "/v1/catalog", info["token"])[1]
        seen["stopped"] = helper.stop_running(timeout_s=10)

    t = threading.Thread(target=plug_in, daemon=True)
    t.start()
    before = list(logging.getLogger().handlers)
    try:
        assert helper.run(qapp) == 0
    finally:
        for h in logging.getLogger().handlers:
            if h not in before:
                logging.getLogger().removeHandler(h)
                h.close()
        system.release_single_instance()
    t.join(5)
    assert seen["info"]["helper"] is True and seen["stopped"]
    assert seen["catalog"]["note"] == link.NO_BINDS  # no game folder chosen in this test
    assert not link.link_path().exists()
    assert not helper.launch_path().exists()  # only the app itself writes that


def test_buttons_can_run_novas_own_controls(service):
    """The NOVA action: mute, show the app, open a page. A button does what saying
    it does."""
    data = link.catalog(service)["controls"]
    assert data["items"]["mute_toggle"]["name"] == "Mute or Unmute"
    assert [g["name"] for g in data["groups"]] == ["NOVA", "Pages"]
    from dudecmd.pipeline import APP_PHRASES

    for i in data["items"]:  # every one is an app command the main window knows
        assert f"app:{i}" in APP_PHRASES or i == "mute_toggle"
    assert link.run(service, "app", "show") == link.APP_CLOSED  # no window listening
    got = []
    service.on_app.append(got.append)
    assert link.run(service, "app", "show") is None and got == ["show"]
    assert link.run(service, "app", "gone") == link.GONE_APP
    # A button placed before Overlays had their own action still works.
    assert link.run(service, "app", "next_stop") is None and got[-1] == "next_stop"
    png = link.art(service, "app", "contracts")
    assert png[1:4] == b"PNG" and link.art(service, "app", "gone") is None


def test_overlays_have_an_action_of_their_own_with_your_layouts(service):
    service.config["overlay_layouts"] = {"Hauling": {}, "mining": {}}
    data = link.catalog(service)["overlays"]
    assert [g["name"] for g in data["groups"]] == [
        "Contract Board",
        "UEX Lookup",
        "Notes",
        "All Overlays",
        "Layouts",
    ]
    assert data["groups"][-1]["ids"] == ["layout:Hauling", "layout:mining"]
    assert data["items"]["layout:Hauling"]["name"] == "Use the Hauling Layout"
    from dudecmd.pipeline import APP_PHRASES

    for i in link.OVERLAY_IDS:
        assert f"app:{i}" in APP_PHRASES or i in ("contracts", "show_prices", "hide_prices")
    got = []
    service.on_app.append(got.append)
    assert link.run(service, "overlay", "layout:Hauling") is None and got == ["layout:Hauling"]
    assert link.run(service, "overlay", "layout:gone") == link.GONE_APP
    assert link.run(service, "overlay", "show") == link.GONE_APP  # an app control, not this
    assert link.art(service, "overlay", "prices")[1:4] == b"PNG"
    assert link.art(service, "overlay", "layout:gone") is None


def test_every_overlay_and_app_button_is_a_command_the_window_runs():
    import inspect

    from dudecmd.ui.main_window import MainWindow

    src = inspect.getsource(MainWindow.app_command)
    for i in [*link.OVERLAY_IDS, *link.APP_IDS]:
        assert f'"{i}"' in src, i


def test_the_plug_in_lists_the_nova_action():
    m = json.loads((plugin.source_dir() / "manifest.json").read_text("utf-8"))
    for name in ("app", "overlay"):
        a = next(a for a in m["Actions"] if a["UUID"] == f"{PLUGIN_UUID}.{name}")
        assert a["PropertyInspectorPath"] == f"ui/{name}.html"
        assert (plugin.source_dir() / "ui" / f"{name}.html").is_file()
        assert (plugin.source_dir() / "imgs" / "actions" / name / "key-named.svg").is_file()
    assert next(a for a in m["Actions"] if a["UUID"].endswith(".overlay"))["Name"] == "Overlays"
    html = (plugin.source_dir() / "ui" / "overlay.html").read_text("utf-8")
    assert 'data-kind="overlay"' in html
    assert {a["UUID"] for a in plugin.dock_manifest(m)["Actions"]} >= {
        f"{PLUGIN_UUID}.app",
        f"{PLUGIN_UUID}.overlay",
    }


APP_JS = r"""
const { Plugin } = require(process.argv[1]);
const sent = [];
const p = new Plugin({});
p.send = (m) => sent.push(m);
p.link.status = "ready";
p.link.catalog = {
  keybinds: { items: {} },
  sequences: { items: {} },
  controls: { items: { contracts: { name: "Open or Close the Contract Board" } } },
  overlays: { items: { prices: { name: "Open or Close UEX Lookup" } } },
  art: "v1",
};
p.link.art = async (kind, id) => `data:image/png;base64,${kind}-${id}`;
(async () => {
  await p.handle({
    event: "willAppear",
    context: "c1",
    action: "io.github.existent-0.voidcommand.app",
    payload: { settings: { id: "contracts" } },
  });
  await p.handle({
    event: "willAppear",
    context: "c2",
    action: "io.github.existent-0.voidcommand.overlay",
    payload: { settings: { id: "prices" } },
  });
  await new Promise((r) => setTimeout(r, 50));
  clearTimeout(p.timer);
  const imgs = sent.filter((m) => m.event === "setImage");
  const img = imgs.filter((m) => m.context === "c1").pop();
  console.log(JSON.stringify(img.payload.image));
  console.log(JSON.stringify(imgs.filter((m) => m.context === "c2").pop().payload.image));
  process.exit(0);
})();
"""


def test_the_plug_in_draws_nova_keys():
    import subprocess

    out = subprocess.run(  # noqa: S603
        [_node(), "-e", APP_JS, str(plugin.source_dir() / "bin" / "plugin.js")],
        capture_output=True,
        text=True,
        timeout=20,
    )
    first, second = out.stdout.splitlines()
    assert json.loads(first) == "data:image/png;base64,app-contracts", out.stderr
    assert json.loads(second) == "data:image/png;base64,overlay-prices", out.stderr


CATALOG_JS = r"""
const { Link } = require(process.argv[1]);
const reply = JSON.parse(process.argv[2]);
const link = new Link();
link.request = async () => reply;
(async () => {
  await link.refresh();
  console.log(JSON.stringify(Object.keys(link.catalog).sort()));
  console.log(JSON.stringify(link.catalog.overlays));
  process.exit(0);
})();
"""


def test_the_plug_in_keeps_every_list_nova_sends(service):
    """The Overlays panel was empty: the plug-in kept keybinds, Sequences and controls
    from NOVA's lists, but dropped the overlay buttons."""
    import subprocess

    data = link.catalog(service)
    out = subprocess.run(  # noqa: S603
        [
            _node(),
            "-e",
            CATALOG_JS,
            str(plugin.source_dir() / "bin" / "plugin.js"),
            json.dumps(data),
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    keys, overlays = out.stdout.splitlines()
    assert {"keybinds", "sequences", "controls", "overlays"} <= set(json.loads(keys)), out.stderr
    assert json.loads(overlays) == data["overlays"]
    assert "prices" in json.loads(overlays)["items"]


def test_macro_pad_presses_stay_off_the_overlay_unless_asked(service, qapp):  # noqa: F811
    """Settings › Macro Pad › Show presses on the Command Overlay, off at first."""
    from test_extras import _entry

    from dudecmd.streamdeck.link import SOURCE
    from dudecmd.ui.overlay import Overlay

    service.config["overlay"]["enabled"] = True
    assert service.config["streamdeck"]["on_overlay"] is False
    ov = Overlay(service)
    press = _entry(SOURCE, "Landing gear", 100.0)
    press.ok, press.command = True, "Landing gear"
    ov.show_entry(press)
    assert ov.status == "idle" and not ov.isVisible()
    voice = _entry("landing gear", "Landing gear", 95.0)
    voice.ok, voice.command = True, "Landing gear"
    ov.show_entry(voice)  # a voice command still shows
    assert ov.status == "ok"
    ov._hide_now()
    service.config["streamdeck"]["on_overlay"] = True
    ov.show_entry(press)
    assert ov.status == "ok" and ov.heard == SOURCE
    ov._hide_now()


def test_a_key_can_have_a_name_of_your_own(service, qapp):  # noqa: F811
    """The plug-in's Name box: the key shows that instead of the usual name."""
    from dudecmd.streamdeck import keyart

    gear = "spaceship_movement/v_toggle_landing_system"  # one with a picture
    usual = link.art(service, "keybind", gear)
    own = link.art(service, "keybind", gear, name="Wheels")
    assert usual and own and usual != own
    assert link.art(service, "keybind", gear, name="  ") == usual  # blank: the usual name
    long = link.art(service, "keybind", gear, name="x" * 200)
    assert long == link.art(service, "keybind", gear, name="x" * link.MAX_KEY_NAME)
    assert link.art(service, "overlay", "toggle_notes") != link.art(
        service, "overlay", "toggle_notes", name="Notepad"
    )
    assert keyart.keybind_png(gear, label="Wheels") == own
    js = (plugin.source_dir() / "bin" / "plugin.js").read_text(encoding="utf-8")
    assert "customName" in js and "&name=" in js
    for page in ("app", "keybind", "overlay", "sequence"):
        html = (plugin.source_dir() / "ui" / f"{page}.html").read_text(encoding="utf-8")
        assert 'id="custom-name"' in html and 'maxlength="40"' in html
