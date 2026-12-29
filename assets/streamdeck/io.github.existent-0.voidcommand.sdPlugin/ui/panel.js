// The settings panel Stream Deck shows under a Keybinds, Sequences or NOVA key.
//
// Stream Deck calls connectElgatoStreamDeckSocket() once the page has loaded. The panel
// asks the plug-in (bin/plugin.js) for the lists; the plug-in gets them from NOVA
// and answers with a "state" message. Every pick is saved straight away with setSettings.
"use strict";

const kind = document.body.dataset.kind; // "keybind" | "sequence" | "app" | "overlay" | "live"
const LISTS = {
  keybind: "keybinds",
  sequence: "sequences",
  app: "controls",
  overlay: "overlays",
  live: "live",
};
// What one of this kind is called in the panel's text.
const NOUN = {
  keybind: "keybind",
  sequence: "Sequence",
  app: "control",
  overlay: "overlay button",
  live: "reading",
}[kind];
const $ = (id) => document.getElementById(id);

const STATUS_TEXT = {
  ready: "Connected",
  "not-ready": "NOVA is starting",
  off: "NOVA not found",
};
const HELPER_TEXT = "Connected, app closed";
const OFF_HELP =
  "Open NOVA, then turn on Macro Pad buttons in Settings › Macro Pad. " +
  "After that, buttons work even while it's closed. " +
  '<a id="retry">Look again</a>';

let socket = null;
let context = "";
let action = "";
let settings = {};
let catalog = null; // {keybinds, sequences, controls, view}
let status = "off";
let note = "";
let helper = false; // NOVA is closed and its helper serves the buttons
let error = "";
let query = ""; // what's typed in Search
let active = 0; // the highlighted result

// -- talking to Stream Deck ---------------------------------------------------------------
function send(msg) {
  if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(msg));
}

function save() {
  send({ event: "setSettings", action, context, payload: settings });
}

window.connectElgatoStreamDeckSocket = (port, uuid, registerEvent, _info, actionInfo) => {
  const info = JSON.parse(actionInfo || "{}");
  context = uuid;
  action = info.action || "";
  settings = (info.payload && info.payload.settings) || {};
  render();
  socket = new WebSocket(`ws://127.0.0.1:${port}`);
  socket.addEventListener("open", () => {
    send({ event: registerEvent, uuid });
    send({ event: "sendToPlugin", action, context, payload: { type: "refresh" } });
  });
  socket.addEventListener("message", (e) => {
    const msg = JSON.parse(e.data);
    if (msg.event === "didReceiveSettings") {
      settings = (msg.payload && msg.payload.settings) || {};
      render();
    } else if (msg.event === "sendToPropertyInspector") {
      receive(msg.payload || {});
    }
  });
};

function receive(p) {
  if (p.type !== "state") return;
  status = p.status || "off";
  note = p.note || "";
  helper = !!p.helper;
  error = p.error || "";
  if (p.catalog) catalog = p.catalog;
  render();
}

// For a look at the panel outside Stream Deck (a browser, or the app's tests).
window.novaPreview = (state, saved) => {
  settings = saved || {};
  receive({ type: "state", ...state });
};

// -- what the panel shows -------------------------------------------------------------------
function option(value, text, selected) {
  const o = document.createElement("option");
  o.value = value;
  o.textContent = text;
  o.selected = !!selected;
  return o;
}

function list() {
  return catalog ? catalog[LISTS[kind]] || null : null;
}

function currentView() {
  const v = settings.view || (catalog && catalog.view) || "categorized";
  return v === "in_game" ? "in_game" : "categorized";
}

// The groups the current view lists: [{name, ids}]
function groups() {
  const l = list();
  if (!l) return [];
  return kind === "keybind" ? l.views[currentView()] || [] : l.groups || [];
}

function render() {
  const l = list();
  const live = !!l;
  const item = l && settings.id ? l.items[settings.id] : null;

  $("status").dataset.status = status;
  $("status-text").textContent =
    status === "ready" && helper ? HELPER_TEXT : STATUS_TEXT[status] || STATUS_TEXT.off;

  if (kind === "keybind") renderKeybind(l, item);
  else renderSequence(l, item);

  $("show-name").checked = settings.showName !== false;
  renderName(item);
  renderTextSize(live);
  $("search").disabled = !live;
  renderResults();

  // Under the selected item: what it presses, or why it won't run.
  const hint = $("hint");
  hint.textContent = "";
  if (item && kind === "keybind") hint.textContent = `Presses ${item.keys}`;
  else if (item && item.on === false) hint.textContent = "Turned off in NOVA";
  else if (live && settings.id && !item) {
    hint.textContent =
      kind === "keybind"
        ? "This keybind is gone from the game's keybinds. Pick another."
        : kind === "sequence"
          ? "This Sequence is gone from your command set. Pick another."
          : kind === "overlay" && String(settings.id).startsWith("layout:")
            ? "That overlay layout is gone. Pick another, or save it again in NOVA."
            : "NOVA doesn't have this control any more. Pick another.";
  }
  if (kind === "live" && item) {
    hint.textContent = helper ? "Open NOVA to see it" : "Needs Game Telemetry on in Star Citizen";
  }
  hint.classList.toggle("hidden", !hint.textContent);

  // Under the box: how to connect, or why the last press didn't work.
  const n = $("note");
  n.className = "note";
  if (status === "off") {
    n.innerHTML = OFF_HELP;
    n.classList.add("warn");
    $("retry").addEventListener("click", () =>
      send({ event: "sendToPlugin", action, context, payload: { type: "refresh" } }),
    );
  } else if (status === "not-ready") {
    n.textContent = note;
    n.classList.add("warn");
  } else if (catalog && !l) {
    // Connected to a NOVA older than this button: say so, not a dead box.
    n.textContent = `This NOVA doesn't have ${NOUN}s yet. Update NOVA, then open it once.`;
    n.classList.add("warn");
  } else if (error) {
    n.textContent = `The last press didn't run: ${error}`;
    n.classList.add("error");
  } else if (kind === "sequence" && live && !Object.keys(l.items).length) {
    n.textContent = "You haven't made any Sequences yet. Add one on the Sequences page in NOVA.";
  } else {
    n.textContent = "";
  }
  n.classList.toggle("hidden", !n.textContent);
}

function renderKeybind(l, item) {
  const view = currentView();
  for (const b of document.querySelectorAll(".segments button")) {
    b.setAttribute("aria-pressed", String(b.dataset.view === view));
  }
  const cat = $("category");
  const sel = $("item");
  cat.replaceChildren();
  sel.replaceChildren();
  if (!l) {
    // Not connected: show what's saved, so the key's setting is still clear.
    cat.append(option("", settings.category || "–", true));
    sel.append(option("", settings.name || "–", true));
    cat.disabled = sel.disabled = true;
    return;
  }
  const gs = groups();
  const home = gs.find((g) => g.ids.includes(settings.id));
  const chosen = gs.find((g) => g.name === settings.category) || home || gs[0];
  for (const g of gs) cat.append(option(g.name, g.name, g === chosen));
  if (!item || !chosen || !chosen.ids.includes(settings.id)) {
    sel.append(option("", "Choose a keybind", true));
  }
  for (const id of chosen ? chosen.ids : []) {
    sel.append(option(id, l.items[id].name, id === settings.id));
  }
  cat.disabled = sel.disabled = !gs.length;
}

function renderSequence(l, item) {
  const sel = $("item");
  sel.replaceChildren();
  if (!l) {
    const label = catalog ? "Needs a newer NOVA" : settings.name || "–";
    sel.append(option("", label, true));
    sel.disabled = true;
    return;
  }
  if (!item) sel.append(option("", `Choose a ${NOUN}`, true));
  for (const g of groups()) {
    // Sequences in no group come first without a heading, like the Sequences page.
    const parent = g.name ? document.createElement("optgroup") : sel;
    if (g.name) {
      parent.label = g.name;
      sel.append(parent);
    }
    for (const id of g.ids) {
      const s = l.items[id];
      const text = s.on === false ? `${s.name} (off)` : s.name;
      parent.append(option(id, text, id === settings.id));
    }
  }
  sel.disabled = !Object.keys(l.items).length;
}

// -- search ---------------------------------------------------------------------------------
const MAX_RESULTS = 8;

// Every keybind or Sequence whose name (or short name, category, group, or keys) has all
// the typed words, best first: names that start with what's typed, then names with each
// word at the start of one of theirs, then short names ("Gear" for "Landing System"),
// then names that have the words anywhere, then the rest.
function search() {
  const l = list();
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (!l || !words.length) return [];
  const where = new Map();
  for (const g of groups()) for (const id of g.ids) where.set(id, g.name);
  const q = words.join(" ");
  const found = [];
  for (const [id, it] of Object.entries(l.items)) {
    const name = it.name.toLowerCase();
    const short = (it.short || "").toLowerCase();
    const extra = `${short} ${where.get(id) || ""} ${it.keys || ""}`.toLowerCase();
    const starts = (text) =>
      words.every((w) => new RegExp(`(^|[^a-z0-9])${escapeRe(w)}`).test(text));
    let rank;
    if (name.startsWith(q)) rank = 0;
    else if (starts(name)) rank = 1;
    else if (short && starts(short)) rank = 2;
    else if (words.every((w) => name.includes(w))) rank = 3;
    else if (words.every((w) => name.includes(w) || extra.includes(w))) rank = 4;
    else continue;
    found.push({ id, rank, name: it.name, where: where.get(id) || "", off: it.on === false });
  }
  found.sort((a, b) => a.rank - b.rank || a.name.localeCompare(b.name));
  return found;
}

function escapeRe(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function renderResults() {
  const box = $("results");
  box.replaceChildren();
  if (!query.trim() || !list()) {
    box.classList.add("hidden");
    $("search").removeAttribute("aria-activedescendant");
    return;
  }
  const found = search();
  const shown = found.slice(0, MAX_RESULTS);
  active = Math.min(active, Math.max(shown.length - 1, 0));
  shown.forEach((r, i) => {
    const o = document.createElement("div");
    o.className = "result";
    o.id = `result-${i}`;
    o.setAttribute("role", "option");
    o.setAttribute("aria-selected", String(i === active));
    const name = document.createElement("span");
    name.textContent = r.off ? `${r.name} (off)` : r.name;
    o.append(name);
    if (r.where) {
      const w = document.createElement("span");
      w.className = "where";
      w.textContent = r.where;
      o.append(w);
    }
    // mousedown, not click: picking before the box loses focus keeps the list in place.
    o.addEventListener("mousedown", (e) => {
      e.preventDefault();
      choose(r.id);
    });
    o.addEventListener("mousemove", () => {
      if (active !== i) {
        active = i;
        renderResults();
      }
    });
    box.append(o);
  });
  const more = found.length - shown.length;
  if (!found.length || more > 0) {
    const m = document.createElement("div");
    m.className = "more";
    m.textContent = found.length
      ? `${more} more. Keep typing to narrow it down.`
      : `No ${NOUN}s match.`;
    box.append(m);
  }
  box.classList.remove("hidden");
  if (shown.length) $("search").setAttribute("aria-activedescendant", `result-${active}`);
  else $("search").removeAttribute("aria-activedescendant");
}

function choose(id) {
  query = "";
  active = 0;
  $("search").value = "";
  pick(id);
}

$("search").addEventListener("input", (e) => {
  query = e.target.value;
  active = 0;
  renderResults();
});

$("search").addEventListener("keydown", (e) => {
  const shown = Math.min(search().length, MAX_RESULTS);
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    if (!shown) return;
    e.preventDefault();
    active = (active + (e.key === "ArrowDown" ? 1 : shown - 1)) % shown;
    renderResults();
  } else if (e.key === "Enter") {
    const r = search()[active];
    if (r) {
      e.preventDefault();
      choose(r.id);
    }
  } else if (e.key === "Escape" && query) {
    e.preventDefault();
    choose(null);
  }
});

// -- picks ------------------------------------------------------------------------------------
function pick(id) {
  if (id === null) return render(); // Escape in Search: just clear it
  const l = list();
  const it = l && l.items[id];
  if (!it) return;
  settings.id = id;
  settings.name = it.name;
  if (kind === "keybind") settings.art = !!it.art; // so the key keeps its picture offline
  if (kind === "keybind") {
    const home = groups().find((g) => g.ids.includes(id));
    if (home) settings.category = home.name;
  }
  error = "";
  save();
  render();
}

$("item").addEventListener("change", (e) => pick(e.target.value));

// -- a name of your own for the key ------------------------------------------------------
function renderName(item) {
  $("name-row").classList.toggle("hidden", settings.showName === false);
  const box = $("custom-name");
  box.placeholder = (item && item.name) || "Its usual name";
  if (document.activeElement !== box) box.value = settings.customName || "";
}

let nameTimer = null;
$("custom-name").addEventListener("input", (e) => {
  clearTimeout(nameTimer);
  nameTimer = setTimeout(() => {
    const value = e.target.value.trim();
    if (value) settings.customName = value;
    else delete settings.customName;
    save();
  }, 300);
});

$("show-name").addEventListener("change", (e) => {
  settings.showName = e.target.checked;
  save();
  render();
});

// -- text size: every key's, or this key's own --------------------------------------------
let sizeTimer = null;
let sizeDragging = null; // the value while the slider moves, until it's applied

function ownSize() {
  return typeof settings.textSize === "number";
}

function shownSize() {
  if (sizeDragging !== null) return sizeDragging;
  if (ownSize()) return settings.textSize;
  return (catalog && catalog.textSize) || 100;
}

function renderTextSize(live) {
  // The size is for the name on the key, so it goes with it.
  const named = settings.showName !== false;
  $("size-row").classList.toggle("hidden", !named);
  $("own-row").classList.toggle("hidden", !named);
  const size = shownSize();
  $("text-size").value = String(size);
  $("text-size-value").textContent = `${size}%`;
  $("own-size").checked = ownSize();
  $("text-size").disabled = !live;
  $("own-size").disabled = !live;
  $("size-hint").textContent = ownSize() ? "" : "Changes every key";
  $("size-hint").classList.toggle("hidden", ownSize());
}

function applySize(size) {
  if (ownSize()) {
    settings.textSize = size;
    save();
  } else {
    if (catalog) catalog.textSize = size;
    send({ event: "sendToPlugin", action, context, payload: { type: "textSize", size } });
  }
  sizeDragging = null;
  render();
}

// The keys follow the slider as it moves, a moment after it stops.
$("text-size").addEventListener("input", (e) => {
  sizeDragging = Number(e.target.value);
  $("text-size-value").textContent = `${sizeDragging}%`;
  clearTimeout(sizeTimer);
  sizeTimer = setTimeout(() => applySize(sizeDragging), 250);
});
$("text-size").addEventListener("change", (e) => {
  clearTimeout(sizeTimer);
  applySize(Number(e.target.value));
});

$("own-size").addEventListener("change", (e) => {
  if (e.target.checked) settings.textSize = (catalog && catalog.textSize) || 100;
  else delete settings.textSize;
  save();
  render();
});

if (kind === "keybind") {
  $("category").addEventListener("change", (e) => {
    settings.category = e.target.value;
    const g = groups().find((x) => x.name === e.target.value);
    // A category with one keybind: that's the pick. Otherwise wait for one.
    if (g && g.ids.length === 1) pick(g.ids[0]);
    else {
      save();
      render();
      if (!g || !g.ids.includes(settings.id)) $("item").focus();
    }
  });
  for (const b of document.querySelectorAll(".segments button")) {
    b.addEventListener("click", () => {
      settings.view = b.dataset.view;
      const home = groups().find((g) => g.ids.includes(settings.id));
      if (home) settings.category = home.name;
      save();
      render();
    });
  }
}

render();
