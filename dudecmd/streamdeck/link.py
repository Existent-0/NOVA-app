"""The local link the Stream Deck plug-in talks to: a small JSON web server on 127.0.0.1.

    GET  /v1/catalog[?rev=R]  the keybinds, Sequences and controls a button can pick, and
                              whether NOVA is ready ({"rev": R, "same": true} if
                              unchanged)
    GET  /v1/art?kind=K&id=I[&caption=0][&dim=1][&text=125]
                              a key picture: {"image": "data:image/png;base64,..."}
    GET  /v1/live?id=I[&caption=0][&text=125][&name=N][&rev=R]
                              a live key as it reads now: {"rev": R, "image": ...}, or
                              {"rev": R, "same": true} if it looks the same
    POST /v1/run              {"kind": "keybind" | "sequence" | "app" | "overlay", "id": ...}
                              -> {"ok": ...}
    POST /v1/text-size        {"size": 125}: the keys' text size, in percent
    POST /v1/quit             the Macro Pad helper only: NOVA is opening, so stop
                              ({"ok": true}). See helper.py.

Every request needs "Authorization: Bearer <token>". The token changes each time the link
starts and is only written to the link file, which sits in this Windows user's own
%LOCALAPPDATA%. Requests from a web page (they carry an Origin header) or for a host other
than this PC are turned away, so a website can't press keys through it.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from dudecmd import system
from dudecmd.binds import moved
from dudecmd.importer.groups import CATEGORIZED, IN_GAME, OTHER, common_category
from dudecmd.streamdeck import keyart
from dudecmd.telemetry import gauges

log = logging.getLogger(__name__)

LINK_FILE = "streamdeck.json"
API = 1
SOURCE = "(Macro Pad)"  # shows as what was "heard" on the Diagnostics page
SEEN_S = 15.0  # the plug-in asks every few seconds; quiet for this long means it's gone
MAX_BODY = 4096

NOT_READY = "NOVA is still starting."
NO_BINDS = "NOVA hasn't read your keybinds yet. Choose your game folder in Settings."
GONE_SEQUENCE = "That Sequence isn't in your command set any more."
OFF_SEQUENCE = "That Sequence is turned off in NOVA."
GONE_KEYBIND = "That keybind isn't in the game's keybinds any more."
GONE_APP = "NOVA doesn't have that button any more. Pick another."
APP_CLOSED = "Open NOVA to use this button."

# What each action lists: (group, [(id, name)]). Each id is a spoken app command
# (MainWindow.app_command), so a button does what saying it does.
#
# Overlays: an action of its own, so players can see in the Stream Deck
# list that the overlays have buttons.
OVERLAY_BUTTONS = (
    (
        "Contract Board",
        [
            ("contracts", "Open or Close the Contract Board"),
            ("show_contracts", "Show the Contract Board"),
            ("hide_contracts", "Hide the Contract Board"),
            ("next_stop", "Next Stop"),
        ],
    ),
    (
        "UEX Lookup",
        [
            ("prices", "Open or Close UEX Lookup"),
            ("show_prices", "Open UEX Lookup"),
            ("hide_prices", "Close UEX Lookup"),
        ],
    ),
    (
        "Notes",
        [
            ("toggle_notes", "Show or Hide Notes"),
            ("edit_notes", "Edit Notes"),
            ("show_notes", "Show Notes"),
            ("hide_notes", "Hide Notes"),
        ],
    ),
    (
        "All Overlays",
        [
            ("overlays", "Hide or Show All Overlays"),
            ("focus", "Overlay Focus"),
        ],
    ),
)
LAYOUTS = "Layouts"  # its group: the player's saved overlay layouts, as "layout:<name>"
# The NOVA action: the app itself.
APP_BUTTONS = (
    (
        "NOVA",
        [
            ("mute_toggle", "Mute or Unmute"),
            ("status", "Status Report"),
            ("show", "Show NOVA"),
            ("settings", "Open Settings"),
        ],
    ),
    (
        "Pages",
        [
            ("commands", "Open Commands"),
            ("sequences", "Open Sequences"),
            ("diagnostics", "Open Diagnostics"),
        ],
    ),
)
OVERLAY_IDS = {i: name for _g, items in OVERLAY_BUTTONS for i, name in items}
APP_IDS = {i: name for _g, items in APP_BUTTONS for i, name in items}
# Buttons placed before Overlays had an action of their own still work from NOVA.
OLD_APP_IDS = {**APP_IDS, **OVERLAY_IDS}


def link_path() -> Path:
    """Where the plug-in finds the port and token: %LOCALAPPDATA%\\NOVA. It doesn't
    follow DUDECMD_HOME, because the plug-in can't know about that."""
    from dudecmd.store.files import app_dir

    return app_dir(system.cache_root()) / LINK_FILE


def old_link_path() -> Path | None:
    """Where a plug-in from before 0.16.1 looks (%LOCALAPPDATA%\\VoidCommand), while one
    is still installed: until it's updated from Settings, NOVA writes the file there too."""
    try:
        from dudecmd.streamdeck import plugin

        old = any(
            (v := plugin.installed_version(t)) and plugin._numbers(v) < (0, 16, 1)
            for t in (plugin.ELGATO, plugin.DOCK)
        )
    except Exception:
        return None
    return system.cache_root() / "VoidCommand" / LINK_FILE if old else None


# -- what a button can pick ------------------------------------------------------------


def _heading(a, view: str) -> str:
    """The same headings as the Commands page: the game's category, or its common group."""
    cat = a.category or a.category_group or OTHER
    return common_category(cat, a.category_group) if view == CATEGORIZED else cat


def keys_text(bind) -> str:
    """ "Left Alt + N": the key a keybind button presses."""
    from dudecmd.pipeline import bind_key, key_label

    return key_label(bind_key(bind))


def _command_for(service, action_id: str):
    """The voice command for this action, if there is one: its key choice and hold time
    apply to the button too."""
    return next((c for c in service.commands.commands if c.action_id == action_id), None)


def catalog(service) -> dict:
    """Everything the plug-in's settings panel lists, in the same order as the app."""
    from dudecmd.pipeline import choose_bind

    prefer = service.config.get("preferences", {}).get("prefer_device", "keyboard")
    items: dict[str, dict] = {}
    pressable = []
    for a in list(service.index.actions):
        cmd = _command_for(service, a.id)
        bind = choose_bind(a, cmd.bind_choice if cmd else None, prefer)
        if bind is None:
            continue  # joystick-only or unbound: a button can't press it
        items[a.id] = {"name": a.label, "keys": keys_text(bind), "art": keyart.has_key(a.id)}
        key = keyart.keys().get(a.id)
        if key and key.caption.lower() not in a.label.lower():
            items[a.id]["short"] = key.caption  # its key's caption, for Search: "Gear"
        pressable.append(a)
    # Buttons made before a game update moved their action: known, but not listed.
    for old, new in ((service.config.get("binds") or {}).get("moved") or {}).items():
        if new in items:
            items.setdefault(old, items[new])

    def grouped(view: str, actions: list) -> list[dict]:
        out: dict[str, list[str]] = {}
        for a in actions:
            out.setdefault(_heading(a, view), []).append(a.id)
        return [{"name": k, "ids": v} for k, v in out.items()]

    by_label = sorted(pressable, key=lambda a: a.label.lower())
    categorized = sorted(
        grouped(CATEGORIZED, by_label), key=lambda g: (g["name"] == OTHER, g["name"].lower())
    )
    cs = service.commands
    seq_items = {}
    seq_groups: dict[str, list[str]] = {}
    for s in cs.grouped_sequences():
        seq_items[s.id] = {"name": s.name, "on": bool(s.enabled)}
        seq_groups.setdefault(s.group, []).append(s.id)
    ui = service.config.get("ui", {})
    data = {
        "keybinds": {
            "items": items,
            "views": {CATEGORIZED: categorized, IN_GAME: grouped(IN_GAME, pressable)},
        },
        "sequences": {
            "items": seq_items,
            "groups": [{"name": k, "ids": v} for k, v in seq_groups.items()],
        },
        "controls": {
            "items": {i: {"name": n} for i, n in APP_IDS.items()},
            "groups": [{"name": g, "ids": [i for i, _n in items]} for g, items in APP_BUTTONS],
        },
        "overlays": overlay_list(service),
        "live": {
            "items": {i: {"name": n} for i, n in gauges.NAMES.items()},
            "groups": [{"name": g, "ids": [i for i, *_ in items]} for g, items in gauges.LIVE],
        },
        "textSize": text_size(service),
        "art": keyart.fingerprint(),
        "view": ui.get("category_view")
        if ui.get("category_view") in (CATEGORIZED, IN_GAME)
        else CATEGORIZED,
    }
    ready, note = readiness(service)
    data.update(ready=ready, note=note)
    raw = json.dumps(data, sort_keys=True, ensure_ascii=False).encode()
    data["rev"] = hashlib.sha1(raw, usedforsecurity=False).hexdigest()[:16]
    from dudecmd import __version__

    data.update(app="NOVA", version=__version__, api=API)
    return data


def overlay_names(service) -> dict[str, str]:
    """Every overlay button's id and name, with one for each saved layout."""
    names = dict(OVERLAY_IDS)
    for name in sorted(service.config.get("overlay_layouts") or {}, key=str.lower):
        names[f"layout:{name}"] = f"Use the {name} Layout"
    return names


def overlay_list(service) -> dict:
    names = overlay_names(service)
    groups = [{"name": g, "ids": [i for i, _n in items]} for g, items in OVERLAY_BUTTONS]
    layouts = [i for i in names if i.startswith("layout:")]
    if layouts:
        groups.append({"name": LAYOUTS, "ids": layouts})
    return {"items": {i: {"name": n} for i, n in names.items()}, "groups": groups}


MAX_KEY_NAME = 40  # a name of the player's own for a key


def art(
    service,
    kind: str,
    item_id: str,
    caption: bool = True,
    dim: bool = False,
    text: int = 100,
    name: str = "",
) -> bytes | None:
    """The picture for a button as PNG bytes, or None when it has none: a keybind with no
    picture in keys.txt, or a Sequence that's gone. text: the text size, in percent.
    name: the player's own name for the key, in place of the usual one."""
    own = " ".join(str(name or "").split())[:MAX_KEY_NAME]
    if kind == "keybind":
        item_id = moved.current(service.config, item_id)
        return keyart.keybind_png(item_id, caption=caption, dim=dim, text=text, label=own)
    if kind == "sequence":
        seq = service.commands.sequence(item_id)
        if seq is None:
            return None
        return keyart.sequence_png(own or seq.name, on=bool(seq.enabled), dim=dim, text=text)
    if kind == "app" and item_id in OLD_APP_IDS:
        return keyart.sequence_png(own or OLD_APP_IDS[item_id], dim=dim, text=text)
    if kind == "overlay":
        usual = overlay_names(service).get(item_id)
        return keyart.sequence_png(own or usual, dim=dim, text=text) if usual else None
    return None


def live(
    service, item_id: str, caption: bool = True, text: int = 100, name: str = "", rev: str = ""
) -> dict | None:
    """A live key: what the game says now, drawn. None for one NOVA doesn't have. It only
    shows: pressing the key does nothing. The helper has no Game Link, so it's a dash."""
    if item_id not in gauges.NAMES:
        return None
    game = getattr(service, "game_link", None)
    g = gauges.read(item_id, service.game_frame(), game.contract if game is not None else None)
    own = " ".join(str(name or "").split())[:MAX_KEY_NAME]
    label = (own or gauges.SHORT[item_id]) if caption else ""
    now = hashlib.sha1(repr((g, label, text)).encode(), usedforsecurity=False).hexdigest()[:12]
    if now == rev:
        return {"rev": now, "same": True}
    return {"rev": now, "image": _data_url(keyart.live_png(g, label, text))}


def _data_url(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode()


def text_size(service) -> int:
    """The keys' text size, in percent, for keys without a size of their own."""
    return keyart.text_size(service.config.get("streamdeck", {}).get("text_size", 100))


def set_text_size(service, size) -> int:
    """Set the keys' text size from the plug-in, and save it."""
    from dudecmd.store.config import save_config

    value = keyart.text_size(size)
    service.config.setdefault("streamdeck", {})["text_size"] = value
    save_config(service.config)
    return value


def readiness(service) -> tuple[bool, str]:
    if service.pipeline is None:
        return False, NOT_READY
    if not service.index.actions:
        return False, NO_BINDS
    return True, ""


def run(service, kind: str, item_id: str) -> str | None:
    """Press a keybind or run a Sequence, like a voice command would. Returns why it
    couldn't, or None once it's on its way."""
    p = service.pipeline
    if p is None:
        return NOT_READY
    if kind == "sequence":
        seq = service.commands.sequence(item_id)
        if seq is None:
            return GONE_SEQUENCE
        if not seq.enabled:
            return OFF_SEQUENCE
        return p.queue_sequence(seq, source=SOURCE, reply=False)
    if kind == "keybind":
        if item_id not in p.actions:  # a game update may have moved it
            item_id = moved.current(service.config, item_id)
        if item_id not in p.actions:
            return GONE_KEYBIND
        return p.queue_action(item_id, _command_for(service, item_id), source=SOURCE)
    if kind in ("app", "overlay"):
        known = OLD_APP_IDS if kind == "app" else overlay_names(service)
        if item_id not in known:
            return GONE_APP
        if not service.on_app:
            return APP_CLOSED  # the Macro Pad helper runs no windows
        service._emit(service.on_app, item_id)
        return None
    return "NOVA doesn't know that kind of button. Try updating the plug-in."


# -- the web server ----------------------------------------------------------------------


class _Handler(BaseHTTPRequestHandler):
    server_version = "NOVA"
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args) -> None:  # noqa: A002 - quiet, nothing to log
        pass

    @property
    def link(self) -> StreamDeckLink:
        return self.server.link  # type: ignore[attr-defined]

    def _reply(self, code: int, data: dict) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _allowed(self) -> bool:
        if self.headers.get("Origin"):
            return False  # a web page: the plug-in never sends one
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        if host not in ("127.0.0.1", "localhost"):
            return False  # DNS rebinding: someone else's name pointed at this PC
        given = self.headers.get("Authorization") or ""
        return hmac.compare_digest(given.encode(), f"Bearer {self.link.token}".encode())

    def do_GET(self) -> None:  # noqa: N802 - http.server's name
        if not self._allowed():
            self._reply(403, {"error": "forbidden"})
            return
        url = urlsplit(self.path)
        if url.path == "/v1/art":
            self._art(parse_qs(url.query))
            return
        if url.path == "/v1/live":
            self._live(parse_qs(url.query))
            return
        if url.path != "/v1/catalog":
            self._reply(404, {"error": "not found"})
            return
        self.link.seen()
        try:
            data = self.link.catalog()
        except Exception:
            log.exception("Stream Deck: couldn't list keybinds and Sequences")
            self._reply(500, {"error": "NOVA couldn't list your keybinds."})
            return
        rev = parse_qs(url.query).get("rev", [""])[0]
        if rev and rev == data["rev"]:
            data = {"rev": rev, "same": True, "ready": data["ready"], "note": data["note"]}
        self._reply(200, data)

    def _live(self, q: dict) -> None:
        def one(name: str, default: str = "") -> str:
            return q.get(name, [default])[0]

        self.link.seen()
        try:
            data = live(
                self.link.service,
                one("id"),
                one("caption", "1") != "0",
                keyart.text_size(one("text", "100")),
                one("name"),
                one("rev"),
            )
        except Exception:
            log.exception("Stream Deck: couldn't draw the live key %s", one("id"))
            data = None
        if data is None:
            self._reply(404, {"error": "no picture"})
            return
        self._reply(200, data)

    def _art(self, q: dict) -> None:
        def one(name: str, default: str = "") -> str:
            return q.get(name, [default])[0]

        try:
            png = self.link.art(
                one("kind"),
                one("id"),
                one("caption", "1") != "0",
                one("dim") == "1",
                keyart.text_size(one("text", "100")),
                one("name"),
            )
        except Exception:
            log.exception("Stream Deck: couldn't draw the key for %s", one("id"))
            png = None
        if png is None:
            self._reply(404, {"error": "no picture"})
            return
        self._reply(200, {"image": _data_url(png)})

    def do_POST(self) -> None:  # noqa: N802 - http.server's name
        if not self._allowed():
            self._reply(403, {"error": "forbidden"})
            return
        route = urlsplit(self.path).path
        if route == "/v1/quit" and self.link.helper:
            self.link.quit.set()
            self._reply(200, {"ok": True})
            return
        if route not in ("/v1/run", "/v1/text-size"):
            self._reply(404, {"error": "not found"})
            return
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = -1
        if not 0 < size <= MAX_BODY:
            self._reply(400, {"error": "bad request"})
            return
        try:
            body = json.loads(self.rfile.read(size))
            if route == "/v1/text-size":
                self._reply(200, {"size": self.link.set_text_size(body["size"])})
                return
            kind, item_id = str(body["kind"]), str(body["id"])
        except (ValueError, KeyError, TypeError):
            self._reply(400, {"error": "bad request"})
            return
        self.link.seen()
        try:
            reason = self.link.run(kind, item_id)
        except Exception:
            log.exception("Stream Deck: couldn't run %s %s", kind, item_id)
            reason = "Something went wrong in NOVA. The log has the details."
        self._reply(200, {"ok": reason is None, "reason": reason or ""})


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address) -> None:
        import sys

        if isinstance(sys.exc_info()[1], ConnectionError):
            return  # the plug-in gave up waiting (Stream Deck closing): nothing to report
        log.exception("Stream Deck: a request failed")


class StreamDeckLink:
    """Starts and stops the server, and writes the link file the plug-in reads."""

    def __init__(self, service, path: Path | None = None, helper: bool = False) -> None:
        self.service = service
        self.path = path or link_path()
        self.old_path = None if path else old_link_path()
        self.helper = helper  # the Macro Pad helper, with no window: it stops on /v1/quit
        self.quit = threading.Event()
        self.token = ""
        self.port = 0
        self.last_seen = 0.0
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        return self._server is not None

    def catalog(self) -> dict:
        with self._lock:  # one at a time: it reads lists the window may be changing
            return catalog(self.service)

    def run(self, kind: str, item_id: str) -> str | None:
        return run(self.service, kind, item_id)

    def art(
        self,
        kind: str,
        item_id: str,
        caption: bool = True,
        dim: bool = False,
        text: int = 100,
        name: str = "",
    ) -> bytes | None:
        with self._lock:  # one at a time: it may read the Sequences the window is changing
            return art(self.service, kind, item_id, caption, dim, text, name)

    def set_text_size(self, size) -> int:
        with self._lock:
            return set_text_size(self.service, size)

    def seen(self) -> None:
        self.last_seen = time.monotonic()

    def connected(self) -> bool:
        """The plug-in has asked for something lately."""
        return self.running and time.monotonic() - self.last_seen < SEEN_S

    def start(self) -> str | None:
        """Start listening. Returns what went wrong, or None."""
        if self._server is not None:
            return None
        self.token = secrets.token_urlsafe(32)
        try:
            server = _Server(("127.0.0.1", 0), _Handler)
        except OSError as exc:
            log.warning("Stream Deck: couldn't start the link: %s", exc)
            return f"Macro Pad buttons can't reach NOVA: {exc}"
        server.daemon_threads = True
        server.link = self  # type: ignore[attr-defined]
        self.port = server.server_address[1]
        try:
            self._write_file()
        except OSError as exc:
            server.server_close()
            log.warning("Stream Deck: couldn't write %s: %s", self.path, exc)
            return f"Macro Pad buttons can't reach NOVA: {exc}"
        self._server = server
        self._thread = threading.Thread(target=server.serve_forever, name="streamdeck", daemon=True)
        self._thread.start()
        log.info("Stream Deck link on 127.0.0.1:%s", self.port)
        return None

    def stop(self) -> None:
        server, self._server = self._server, None
        if server is None:
            return
        server.shutdown()
        server.server_close()
        if self._thread is not None:
            self._thread.join(2)
            self._thread = None
        self.last_seen = 0.0
        for p in (self.path, self.old_path):
            try:  # only our own file: a newer NOVA may have written its own since
                if p and json.loads(p.read_text(encoding="utf-8")).get("token") == self.token:
                    p.unlink()
                    if p.parent.name == "VoidCommand" and not any(p.parent.iterdir()):
                        p.parent.rmdir()
            except (OSError, ValueError, AttributeError):
                pass

    def _write_file(self) -> None:
        from dudecmd import __version__

        data = {
            "api": API,
            "port": self.port,
            "token": self.token,
            "pid": os.getpid(),
            "version": __version__,
            "helper": self.helper,
        }
        for p in (self.path, self.old_path):
            if p is None:
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
            os.replace(tmp, p)
