// NOVA for Stream Deck: the part that runs in the background.
//
// Elgato Stream Deck and VSD Stream Dock both start this with their own Node.js (24 for
// Stream Deck, 20 for Stream Dock), with the same arguments. Node has fetch built in, and
// WebSocket from 22 on; for older ones there's a small one below, so there are no
// packages to install. It talks to two things:
//   - the macro pad app, over the WebSocket whose port it passes in, and
//   - NOVA, over the small local link NOVA opens when Macro Pad buttons
//     are allowed in its Settings. The link's port and token are in
//     %LOCALAPPDATA%\NOVA\streamdeck.json, which only this Windows user can read.
"use strict";

const { spawn } = require("node:child_process");
const crypto = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");

const PLUGIN = "io.github.existent-0.voidcommand";
const KINDS = {
  [`${PLUGIN}.keybind`]: "keybind",
  [`${PLUGIN}.sequence`]: "sequence",
  [`${PLUGIN}.app`]: "app",
  [`${PLUGIN}.overlay`]: "overlay",
  [`${PLUGIN}.live`]: "live",
};
// Where each kind's list sits in the catalog.
const LISTS = {
  keybind: "keybinds",
  sequence: "sequences",
  app: "controls",
  overlay: "overlays",
  live: "live",
};
const LINK_FILE = path.join(
  process.env.LOCALAPPDATA || path.join(os.homedir(), "AppData", "Local"),
  "NOVA",
  "streamdeck.json",
);
// While Macro Pad buttons are on, NOVA writes how to start its helper here: the
// same program without a window, which serves the buttons while the app is closed.
const LAUNCH_FILE = path.join(path.dirname(LINK_FILE), "streamdeck-helper.json");
const HELPERS = ["nova.exe", "pythonw.exe", "python.exe", "nova"];
const WAKE_MS = 30000; // start the helper at most this often
const START_MS = 20000; // how long a press waits for the helper to start
const POLL_MS = 4000; // how often to look for renamed, added or turned-off items
const LIVE_MS = 1000; // how often a live key looks for a new reading
const TIMEOUT_MS = 3000;
const IMAGES = path.join(__dirname, "..", "imgs", "actions");
const OFF_NOTE =
  "NOVA isn't running, or Macro Pad buttons are turned off in its Settings.";
const STARTING_NOTE = "Starting NOVA in the background.";

// -- command line: -port 28196 -pluginUUID X -registerEvent registerPlugin -info {...} --
function parseArgs(argv) {
  const out = {};
  for (let i = 0; i < argv.length - 1; i++) {
    if (argv[i].startsWith("-")) out[argv[i].slice(1)] = argv[++i];
  }
  return out;
}

// -- a WebSocket for older Node.js ----------------------------------------------------------
// VSD Craft (Stream Dock) runs plug-ins on Node.js 20, which has no WebSocket built in. This
// is just enough of one for the local link to the app: connect, send and receive text,
// answer pings, and notice the close.
class LiteSocket {
  constructor(url) {
    this.readyState = 0;
    this.listeners = { open: [], message: [], close: [] };
    this.buf = Buffer.alloc(0);
    this.parts = [];
    const { hostname, port, pathname } = new URL(url);
    const req = http.request({
      host: hostname,
      port,
      path: pathname || "/",
      headers: {
        Connection: "Upgrade",
        Upgrade: "websocket",
        "Sec-WebSocket-Key": crypto.randomBytes(16).toString("base64"),
        "Sec-WebSocket-Version": "13",
      },
    });
    req.on("upgrade", (_res, sock, head) => {
      this.sock = sock;
      sock.setNoDelay(true);
      sock.on("data", (d) => this.feed(d));
      sock.on("close", () => this.closed());
      sock.on("error", () => this.closed());
      this.readyState = 1;
      this.emit("open", {});
      if (head && head.length) this.feed(head);
    });
    req.on("error", () => this.closed());
    req.on("response", () => this.closed()); // answered, but not upgraded
    req.end();
  }

  addEventListener(type, fn) {
    if (this.listeners[type]) this.listeners[type].push(fn);
  }

  emit(type, e) {
    for (const fn of this.listeners[type]) fn(e);
  }

  frame(opcode, data) {
    const mask = crypto.randomBytes(4);
    const n = data.length;
    const head = n < 126 ? Buffer.alloc(2) : n < 65536 ? Buffer.alloc(4) : Buffer.alloc(10);
    head[0] = 0x80 | opcode;
    if (n < 126) head[1] = 0x80 | n;
    else if (n < 65536) {
      head[1] = 0x80 | 126;
      head.writeUInt16BE(n, 2);
    } else {
      head[1] = 0x80 | 127;
      head.writeBigUInt64BE(BigInt(n), 2);
    }
    const body = Buffer.alloc(n);
    for (let i = 0; i < n; i++) body[i] = data[i] ^ mask[i % 4];
    this.sock.write(Buffer.concat([head, mask, body]));
  }

  send(text) {
    if (this.readyState === 1) this.frame(0x1, Buffer.from(String(text), "utf8"));
  }

  feed(chunk) {
    this.buf = Buffer.concat([this.buf, chunk]);
    for (;;) {
      if (this.buf.length < 2) return;
      const fin = (this.buf[0] & 0x80) !== 0;
      const opcode = this.buf[0] & 0x0f;
      const masked = (this.buf[1] & 0x80) !== 0;
      let n = this.buf[1] & 0x7f;
      let at = 2;
      if (n === 126) {
        if (this.buf.length < 4) return;
        n = this.buf.readUInt16BE(2);
        at = 4;
      } else if (n === 127) {
        if (this.buf.length < 10) return;
        n = Number(this.buf.readBigUInt64BE(2));
        at = 10;
      }
      const maskAt = at;
      if (masked) at += 4;
      if (this.buf.length < at + n) return;
      let data = this.buf.subarray(at, at + n);
      if (masked) {
        const m = this.buf.subarray(maskAt, maskAt + 4);
        data = Buffer.from(data.map((b, i) => b ^ m[i % 4]));
      }
      this.buf = this.buf.subarray(at + n);
      if (opcode === 0x8) return this.closed();
      if (opcode === 0x9) this.frame(0xa, data); // ping: pong
      else if (opcode === 0x1 || opcode === 0x0) {
        this.parts.push(Buffer.from(data));
        if (fin) {
          const text = Buffer.concat(this.parts).toString("utf8");
          this.parts = [];
          this.emit("message", { data: text });
        }
      }
    }
  }

  closed() {
    if (this.readyState === 3) return;
    this.readyState = 3;
    if (this.sock) this.sock.destroy();
    this.emit("close", {});
  }
}
LiteSocket.OPEN = 1;
const Socket = globalThis.WebSocket || LiteSocket;

// -- the link to NOVA ---------------------------------------------------------------
class Link {
  constructor() {
    this.file = null; // {port, token} from the link file
    this.catalog = null; // keybinds and Sequences, as NOVA last listed them
    this.rev = "";
    this.status = "off"; // "ready" | "not-ready" | "off"
    this.note = OFF_NOTE;
    this.woke = 0; // when the helper was last started
  }

  // NOVA is closed: start its helper, which serves the buttons without a window.
  // Returns true if it was started (or was started a moment ago and may still be starting).
  wake() {
    const now = Date.now();
    if (now - this.woke < WAKE_MS) return true;
    let launch;
    try {
      launch = JSON.parse(fs.readFileSync(LAUNCH_FILE, "utf8"));
    } catch {
      return false; // Macro Pad buttons are off, or NOVA has never run
    }
    const cmd = launch && Array.isArray(launch.command) ? launch.command.map(String) : [];
    if (!cmd.length || !HELPERS.includes(path.basename(cmd[0]).toLowerCase())) return false;
    this.woke = now;
    try {
      const child = spawn(cmd[0], cmd.slice(1), {
        cwd: launch.cwd || undefined,
        detached: true,
        stdio: "ignore",
        windowsHide: true,
      });
      child.on("error", () => {});
      child.unref();
    } catch {
      return false;
    }
    return true;
  }

  // Whether the helper (not the app) is serving the buttons.
  get helper() {
    return !!(this.file && this.file.helper);
  }

  readFile() {
    try {
      const d = JSON.parse(fs.readFileSync(LINK_FILE, "utf8"));
      return d && d.port && d.token ? d : null;
    } catch {
      return null;
    }
  }

  // A request to NOVA. Reads the link file again when the token or port no longer
  // works (NOVA was restarted). Returns the reply, or null if it can't be reached.
  async request(method, route, body) {
    for (let attempt = 0; attempt < 2; attempt++) {
      if (!this.file || attempt > 0) this.file = this.readFile();
      if (!this.file) return null;
      try {
        const res = await fetch(`http://127.0.0.1:${this.file.port}${route}`, {
          method,
          headers: {
            Authorization: `Bearer ${this.file.token}`,
            "Content-Type": "application/json",
          },
          body: body ? JSON.stringify(body) : undefined,
          signal: AbortSignal.timeout(TIMEOUT_MS),
        });
        if (res.ok) return await res.json();
        if (res.status === 404) return {}; // answered, but it has nothing at that address
      } catch {
        // not running, or restarted on another port: read the file again
      }
    }
    return null;
  }

  // Ask for the lists. Returns true when anything a key or the panel shows has changed.
  async refresh() {
    const before = this.before || "";
    const query = this.catalog ? `?rev=${encodeURIComponent(this.rev)}` : "";
    const reply = await this.request("GET", `/v1/catalog${query}`);
    if (!reply && this.wake()) {
      this.status = "not-ready";
      this.note = STARTING_NOTE;
    } else if (!reply) {
      this.status = "off";
      this.note = OFF_NOTE;
    } else {
      if (!reply.same) {
        this.catalog = {
          keybinds: reply.keybinds,
          sequences: reply.sequences,
          controls: reply.controls || { items: {}, groups: [] }, // older NOVA: none
          overlays: reply.overlays || null, // older NOVA: none, and the panel says so
          live: reply.live || null,
          view: reply.view,
          textSize: reply.textSize || 100,
          art: reply.art || "",
        };
        this.rev = reply.rev;
      }
      this.status = reply.ready ? "ready" : "not-ready";
      this.note = reply.note || "";
    }
    const now = `${this.status}|${this.note}|${this.rev}|${this.helper}`;
    const changed = before !== now;
    this.before = now;
    return changed;
  }

  // A key picture NOVA draws: a data URL, null if it has none for this, or
  // undefined if NOVA can't be reached.
  async art(kind, id, caption, dim, text, name) {
    const q =
      `kind=${kind}&id=${encodeURIComponent(id)}&caption=${caption ? 1 : 0}` +
      `&dim=${dim ? 1 : 0}&text=${text || 100}` +
      (name ? `&name=${encodeURIComponent(name)}` : "");
    const reply = await this.request("GET", `/v1/art?${q}`);
    if (!reply) return undefined;
    return reply.image || null;
  }

  // A live key as it reads now: {rev, image}, {rev, same} if it looks the same as rev, {}
  // if NOVA doesn't have it, or null if NOVA can't be reached.
  async live(id, caption, text, name, rev) {
    const q =
      `id=${encodeURIComponent(id)}&caption=${caption ? 1 : 0}&text=${text || 100}` +
      (name ? `&name=${encodeURIComponent(name)}` : "") +
      (rev ? `&rev=${rev}` : "");
    return this.request("GET", `/v1/live?${q}`);
  }

  // The text size for keys without one of their own, in percent.
  async setTextSize(size) {
    const reply = await this.request("POST", "/v1/text-size", { size });
    return reply ? reply.size : null;
  }

  textSize() {
    return (this.catalog && this.catalog.textSize) || 100;
  }

  item(kind, id) {
    const list = this.catalog && this.catalog[LISTS[kind]];
    return (list && list.items[id]) || null;
  }

  // Press a keybind or run a Sequence. Returns why it didn't, or "" when it's on its way.
  async run(kind, id) {
    let reply = await this.request("POST", "/v1/run", { kind, id });
    if (!reply && this.wake()) {
      // NOVA is closed: its helper is starting. Press once it's there.
      const end = Date.now() + START_MS;
      while (!reply && Date.now() < end) {
        await new Promise((done) => setTimeout(done, 400));
        if (this.readFile()) reply = await this.request("POST", "/v1/run", { kind, id });
      }
    }
    if (!reply) {
      this.status = "off";
      this.note = OFF_NOTE;
      return OFF_NOTE;
    }
    return reply.ok ? "" : reply.reason || "NOVA couldn't run it.";
  }
}

// -- key titles -----------------------------------------------------------------------------
// A key fits about ten letters across and three lines down, so long names wrap at spaces
// and anything past the third line is cut short.
function keyTitle(name, width = 10, lines = 3) {
  const out = [];
  let line = "";
  for (const word of String(name).split(/\s+/).filter(Boolean)) {
    if (!line) line = word;
    else if (line.length + 1 + word.length <= width) line += ` ${word}`;
    else {
      out.push(line);
      line = word;
    }
  }
  if (line) out.push(line);
  if (out.length > lines) {
    out.length = lines;
    out[lines - 1] = `${out[lines - 1].slice(0, width - 1)}…`;
  }
  return out.map((l) => (l.length > width + 2 ? `${l.slice(0, width + 1)}…` : l)).join("\n");
}

// The key pictures besides the default one in the manifest: "key-named" has a smaller
// glyph at the top so a name fits under it, and "-off" is dimmed while NOVA can't
// run the button. Sent as data URLs, read once.
const pictures = new Map();
function picture(kind, name) {
  const id = `${kind}/${name}`;
  if (!pictures.has(id)) {
    let url = null;
    try {
      const svg = fs.readFileSync(path.join(IMAGES, kind, `${name}.svg`), "utf8");
      url = `data:image/svg+xml;charset=utf8,${encodeURIComponent(svg)}`;
    } catch {
      // a missing picture leaves the default one
    }
    pictures.set(id, url);
  }
  return pictures.get(id);
}

// -- the plug-in ----------------------------------------------------------------------------
class Plugin {
  constructor(args) {
    this.args = args;
    this.link = new Link();
    this.art = new Map(); // "kind|id|name|on|caption|text|dim" -> data URL, or null for none
    this.fetching = new Set();
    this.artRev = ""; // the pictures in this.art came from this version of NOVA's art
    this.keys = new Map(); // context -> {action, kind, settings, error, image, title}
    this.panel = null; // context whose settings panel is open
    this.socket = null;
    this.timer = null;
    this.liveTimer = null;
  }

  start() {
    const ws = new Socket(`ws://127.0.0.1:${this.args.port}`);
    this.socket = ws;
    ws.addEventListener("open", () => {
      this.send({ event: this.args.registerEvent, uuid: this.args.pluginUUID });
      this.poll();
      this.tick();
    });
    ws.addEventListener("message", (e) => {
      let msg;
      try {
        msg = JSON.parse(e.data);
      } catch {
        return;
      }
      this.handle(msg).catch((err) => this.log(`${msg.event} failed: ${err && err.stack}`));
    });
    ws.addEventListener("close", () => process.exit(0)); // the macro pad app is closing
  }

  send(msg) {
    if (this.socket && this.socket.readyState === Socket.OPEN) {
      this.socket.send(JSON.stringify(msg));
    }
  }

  log(message) {
    this.send({ event: "logMessage", payload: { message: `NOVA: ${message}` } });
  }

  async handle(msg) {
    const { event, context, action } = msg;
    const payload = msg.payload || {};
    switch (event) {
      case "willAppear":
      case "didReceiveSettings": {
        if (!KINDS[action]) return;
        const key = this.keys.get(context) || { action, kind: KINDS[action], error: "" };
        key.settings = payload.settings || {};
        key.live = null; // another reading, or another name: draw it afresh
        this.keys.set(context, key);
        this.paint(context);
        if (event === "willAppear" && !this.link.catalog) await this.poll();
        return;
      }
      case "willDisappear":
        this.keys.delete(context);
        return;
      case "keyDown":
        return this.press(context, action, payload.settings || {});
      case "propertyInspectorDidAppear":
        this.panel = context;
        await this.link.refresh();
        this.paintAll();
        this.tellPanel(true);
        return;
      case "propertyInspectorDidDisappear":
        if (this.panel === context) this.panel = null;
        return;
      case "sendToPlugin":
        if (payload.type === "textSize") {
          await this.link.setTextSize(payload.size);
          await this.link.refresh();
          this.paintAll();
          this.tellPanel(true);
        } else if (payload.type === "refresh") {
          await this.link.refresh();
          this.paintAll();
          this.tellPanel(true);
        }
        return;
      case "systemDidWakeUp":
        return this.poll();
      default:
    }
  }

  async press(context, action, settings) {
    const key = this.keys.get(context);
    const kind = KINDS[action];
    if (!kind) return;
    if (kind === "live" && settings.id) return; // it only shows
    if (!settings.id) {
      this.fail(context, key, "Pick what this button does in its settings below.");
      return;
    }
    const reason = await this.link.run(kind, settings.id);
    if (reason) this.fail(context, key, reason);
    else if (key && key.error) {
      key.error = "";
      if (this.panel === context) this.tellPanel(false);
    }
  }

  fail(context, key, reason) {
    this.send({ event: "showAlert", context });
    if (key) key.error = reason;
    this.log(reason);
    if (this.panel === context) this.tellPanel(false);
  }

  // The key's picture and title. Keybinds NOVA has a picture for, and Sequences,
  // get that picture: it carries the name, so there's no title. Others get the plain key
  // with the name as its title (unless "Name on key" is off). Both are dimmed while NOVA
  // can't run the button.
  paint(context) {
    const key = this.keys.get(context);
    if (!key) return;
    const s = key.settings || {};
    const item = s.id ? this.link.item(key.kind, s.id) : null;
    const own = String(s.customName || "").trim().slice(0, 40); // the player's own name
    const name = own || (item && item.name) || s.name || "";
    const ready = this.link.status === "ready";
    const usable = ready && item && (key.kind !== "sequence" || item.on !== false);
    const showName = s.showName !== false;
    if (key.kind === "live" && key.live && ready) {
      this.show(context, key, `live:${key.live.rev}`, key.live.image, null);
      return;
    }
    const drawn = key.kind === "live" ? false : key.kind !== "keybind" ? showName : item ? item.art : s.art;
    let url = null;
    if (s.id && drawn) {
      const dim = !(ready && item);
      const caption = key.kind === "keybind" && showName;
      const text = s.textSize || this.link.textSize(); // its own size, or every key's
      const id = `${key.kind}|${s.id}|${name}|${item ? item.on : ""}|${caption}|${text}`;
      url = this.art.get(`${id}|${dim}`);
      if (url === undefined && dim) url = this.art.get(`${id}|false`); // seen lit, not dimmed
      if (ready && item && !this.art.has(`${id}|${dim}`)) {
        this.fetchArt(key.kind, s.id, id, caption, text, own);
      }
    }
    if (url) {
      this.show(context, key, `art:${url.length}:${url.slice(-32)}`, url, null);
      return;
    }
    const title = !showName || !name ? null : keyTitle(name);
    const image = `${title === null ? "key" : "key-named"}${usable || !s.id ? "" : "-off"}`;
    this.show(context, key, image, image === "key" ? null : picture(key.kind, image), title);
  }

  show(context, key, image, url, title) {
    if (image !== key.image) {
      key.image = image;
      this.send({ event: "setImage", context, payload: url ? { image: url } : {} });
    }
    if (title !== key.title) {
      key.title = title;
      const payload = title === null ? {} : { title };
      this.send({ event: "setTitle", context, payload });
    }
  }

  // Ask NOVA for a key's picture, lit and dimmed, then paint the keys again.
  async fetchArt(kind, itemId, id, caption, text, own) {
    if (this.fetching.has(id)) return;
    this.fetching.add(id);
    try {
      for (const dim of [false, true]) {
        const url = await this.link.art(kind, itemId, caption, dim, text, own);
        if (url === undefined) return; // not reachable: try again on the next paint
        this.art.set(`${id}|${dim}`, url);
      }
    } finally {
      this.fetching.delete(id);
    }
    this.paintAll();
  }

  paintAll() {
    const art = (this.link.catalog && this.link.catalog.art) || "";
    if (art !== this.artRev) {
      this.art.clear(); // NOVA draws its pictures differently now: fetch them again
      this.artRev = art;
    }
    for (const context of this.keys.keys()) this.paint(context);
  }

  // Send the open settings panel what it shows: the lists (only when asked, or changed),
  // whether NOVA is there, and why the last press didn't work.
  tellPanel(withCatalog) {
    if (!this.panel) return;
    const key = this.keys.get(this.panel);
    this.send({
      event: "sendToPropertyInspector",
      context: this.panel,
      payload: {
        type: "state",
        status: this.link.status,
        note: this.link.note,
        helper: this.link.helper,
        error: (key && key.error) || "",
        catalog: withCatalog ? this.link.catalog : undefined,
      },
    });
  }

  // Live keys: ask for each one's reading, and draw the ones that changed.
  async tick() {
    clearTimeout(this.liveTimer);
    try {
      if (this.link.status === "ready") {
        const live = [...this.keys].filter(([, k]) => k.kind === "live" && k.settings.id);
        await Promise.all(live.map(([context, key]) => this.read(context, key)));
      }
    } finally {
      this.liveTimer = setTimeout(() => this.tick(), LIVE_MS);
    }
  }

  async read(context, key) {
    const s = key.settings;
    const reply = await this.link.live(
      s.id,
      s.showName !== false,
      s.textSize || this.link.textSize(),
      String(s.customName || "").trim().slice(0, 40),
      key.live ? key.live.rev : "",
    );
    if (this.keys.get(context) !== key || key.settings !== s) return; // changed meanwhile
    if (reply && reply.same) return;
    // No reading: the plain key, not a countdown that has stopped.
    key.live = reply && reply.image ? { rev: reply.rev, image: reply.image } : null;
    this.paint(context);
  }

  async poll() {
    clearTimeout(this.timer);
    try {
      if (this.keys.size || this.panel) {
        const changed = await this.link.refresh();
        if (changed) {
          this.paintAll();
          this.tellPanel(true);
        }
      }
    } finally {
      this.timer = setTimeout(() => this.poll(), POLL_MS);
    }
  }
}

if (require.main === module) {
  new Plugin(parseArgs(process.argv.slice(2))).start();
}

module.exports = { keyTitle, parseArgs, Link, LiteSocket, Plugin };
