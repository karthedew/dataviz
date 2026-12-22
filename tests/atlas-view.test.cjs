const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const asset = name => fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets", name), "utf8");
const home = "http://localhost";
const plain = value => JSON.parse(JSON.stringify(value));

function storage(initial = {}) {
  const items = { ...initial };
  return { items, getItem: key => items[key] ?? null, setItem(key, value) { items[key] = String(value); } };
}

// The shell's side: one notebook frame, an Earth view inside it, and the tab's storage.
function shell({ pathname = "/p/study/", saved } = {}) {
  const top = {}, replies = [];
  top.parent = top;
  const frame = { parent: top }, view = { parent: frame }, stranger = { parent: top };
  for (const w of [frame, view, stranger]) w.postMessage = (data, target) => replies.push([plain(data), target]);
  let receive;
  const location = { origin: home, pathname, search: "", hash: "" };
  const context = vm.createContext({
    URLSearchParams, location, JSON,
    window: { addEventListener: (_, handler) => { receive = handler; } },
    history: { state: null, replaceState() {} },
  });
  vm.runInContext(asset("host.js"), context);
  const store = storage(saved && { "ci.atlas.tab.1": JSON.stringify(saved) });
  const tab = context.earthTab(store);
  context.listenHost({ frame: () => ({ contentWindow: frame }), token: "t", calendar: null, openView() {}, refresh() {}, tab });
  const say = (type, fields, { source = view, origin = "null", token = "t" } = {}) =>
    receive({ data: { v: 1, token, type, ...fields }, source, origin });
  return { context, location, replies, say, store, tab, frame, view, stranger };
}

test("an Earth view gets back what it saved in this tab, under its page and view", () => {
  const { say, replies, store, location } = shell({ pathname: "/p/study/models/" });
  const state = { view: "tiles", lat: 1, lon: 2, zoom: 5, time: 10, hours: 1, visible: { a: true } };
  say("ci.atlas.save", { view: "map", state });
  assert.deepEqual(JSON.parse(store.items["ci.atlas.tab.1"]).views, { "study/models/map": state });
  say("ci.atlas.open", { view: "map" });
  assert.deepEqual(replies.at(-1), [{ v: 1, type: "ci.atlas.state", view: "map", saved: state, start: null }, "*"]);
  // The same view id on another page is another view.
  location.pathname = "/p/other/";
  say("ci.atlas.open", { view: "map" });
  assert.equal(replies.at(-1)[0].saved, null);
});

test("a saved view must be small, and only the notebook's frames with the token are heard", () => {
  const { say, replies, store, stranger } = shell();
  say("ci.atlas.save", { view: "map", state: { note: "x".repeat(8200) } });
  say("ci.atlas.save", { view: "map", state: [1, 2] });
  say("ci.atlas.save", { view: "Map!", state: { lat: 1 } });
  say("ci.atlas.save", { view: "map", state: { lat: 1 } }, { token: "guess" });
  say("ci.atlas.save", { view: "map", state: { lat: 1 } }, { source: stranger });
  say("ci.atlas.save", { view: "map", state: { lat: 1 } }, { origin: "https://elsewhere.example" });
  say("ci.atlas.open", { view: "map" }, { token: "guess" });
  assert.equal(store.items["ci.atlas.tab.1"], undefined);
  assert.equal(replies.length, 0);
  say("ci.atlas.save", { view: "map", state: { note: "x".repeat(8000) } });
  assert.ok(store.items["ci.atlas.tab.1"]);
});

test("only the page that Overview opened starts from its place", () => {
  const handoff = { id: "h1", address: "study", lat: -17, lon: -65, zoom: 6, time: 1797344400000 };
  const { say, replies, location } = shell({ saved: { overview: null, handoff, views: {} } });
  say("ci.atlas.open", { view: "map" });
  assert.deepEqual(replies.at(-1)[0].start, handoff);
  location.pathname = "/p/study/models/";
  say("ci.atlas.open", { view: "map" });
  assert.equal(replies.at(-1)[0].start, null);
  location.pathname = "/p/other/";
  say("ci.atlas.open", { view: "map" });
  assert.equal(replies.at(-1)[0].start, null);
});

test("pages name their place in the tab by address", () => {
  const { context } = shell();
  assert.equal(context.earthPage("/p/lightning/"), "lightning");
  assert.equal(context.earthPage("/p/lightning/models/"), "lightning/models");
  assert.equal(context.earthPage("/soh/60133/"), "soh/60133");
});

test("a tab without storage keeps its views for the page", () => {
  const { context } = shell();
  const tab = context.earthTab({ getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); } });
  tab.write({ overview: { lat: 1 } });
  assert.deepEqual(plain(tab.read().overview), { lat: 1 });
});

// The Earth view's side, in a frame below the notebook and the shell.
function earthView({ token = "t", stored = null } = {}) {
  const listeners = [], posted = [];
  // A clock that moves only when a test says so, and the timers due on it.
  let clock = 0, timers = [], serial = 0;
  const shellWindow = { name: "shell", postMessage: (data, target) => posted.push(["shell", plain(data), target]) };
  shellWindow.parent = shellWindow;
  const notebook = { name: "notebook", parent: shellWindow, postMessage: (data, target) => posted.push(["notebook", plain(data), target]) };
  const session = storage(stored && { "ci.atlas.view.map": JSON.stringify(stored) });
  const self = {};
  const context = vm.createContext({
    URL, JSON, Map, Set, Promise,
    document: { baseURI: "http://localhost/notebooks/study/@file/view.html" },
    sessionStorage: session, parent: notebook,
    performance: { now: () => clock },
    setTimeout: (fn, wait = 0) => { timers.push({ at: clock + wait, fn, id: ++serial }); return serial; },
    clearTimeout: (id) => { timers = timers.filter(t => t.id !== id); },
    addEventListener: (type, fn) => listeners.push([type, fn]),
    removeEventListener: (type, fn) => { const i = listeners.findIndex(([t, f]) => t === type && f === fn); if (i >= 0) listeners.splice(i, 1); },
  });
  Object.assign(self, { parent: notebook });
  context.window = self;
  vm.runInContext(asset("host.js") + asset("atlas-view.js"), context);
  // The script compares windows, so the view is its own global object.
  vm.runInContext("window = globalThis; globalThis.parent = parent;", context);
  const connection = context.connectEarthView({ id: "map", token });
  const deliver = event => { for (const [type, fn] of [...listeners]) if (type === "message") fn(event); };
  const advance = (ms) => {
    clock += ms;
    for (let due; (due = timers.filter(t => t.at <= clock)).length;) {
      timers = timers.filter(t => !due.includes(t));
      for (const t of due) t.fn();
    }
  };
  const flush = () => advance(1000);
  return { connection, posted, deliver, flush, advance, session, shellWindow, notebook, context };
}

function channel() {
  const sent = [];
  const port = { sent, onmessage: null, closed: false, postMessage: m => sent.push(plain(m)), close() { port.closed = true; } };
  return port;
}

test("one opening from Overview is used once; afterwards the view continues", () => {
  const { context } = earthView();
  const start = { id: "h1", lat: 1, lon: 2, zoom: 5, time: 10 };
  assert.deepEqual(plain(context.earthStart(null, start)), { begin: start, seed: "h1" });
  const saved = { lat: 9, lon: 9, seed: "h1" };
  assert.deepEqual(plain(context.earthStart(saved, start)), { restore: saved, seed: "h1" });
  // A new opening from Overview replaces what the view saved before.
  assert.deepEqual(plain(context.earthStart(saved, { ...start, id: "h2" })), { begin: { ...start, id: "h2" }, seed: "h2" });
  assert.deepEqual(plain(context.earthStart(saved, null)), { restore: saved, seed: "h1" });
  assert.deepEqual(plain(context.earthStart(null, null)), { restore: null, seed: null });
});

test("a changed authored focus fits the new replay instead of restoring the old camera", () => {
  const { context } = earthView();
  const start = { id: "h1", lat: 10, lon: 20, zoom: 3, time: 13.25 * 3600000 };
  const old = { lat: -10, lon: -70, zoom: 2, time: 13.25 * 3600000, seed: "h1" };
  assert.deepEqual(plain(context.earthStart(old, start, "storm-a")), { restore: null, seed: "h1" });
  const focused = { ...old, focus: "storm-a", zoom: 8 };
  assert.deepEqual(plain(context.earthStart(focused, start, "storm-a")), { restore: focused, seed: "h1" });
  assert.deepEqual(plain(context.earthStart(focused, start, "storm-b")), { restore: null, seed: "h1" });
  // Measurements fits the complete source again. Later pans in it are retained.
  assert.deepEqual(plain(context.earthStart(focused, start)), { restore: null, seed: "h1" });
});

test("focusing a selected measurement moves closer without undoing a closer camera", () => {
  const { context } = earthView();
  const moves = [];
  let zoom = 2;
  const view = { camera: () => ({ zoom }), focusPlace: (...args) => moves.push(args) };
  context.focusEarthRecord(view, { lat: -17, lon: -65 });
  assert.deepEqual(moves, [[-17, -65, 6]]);
  zoom = 8;
  context.focusEarthRecord(view, { lat: -18, lon: -66 });
  assert.deepEqual(moves.at(-1), [-18, -66, 8]);
  for (const row of [null, {}, { lat: NaN, lon: 2 }, { lat: 1, lon: "2" }])
    context.focusEarthRecord(view, row);
  assert.equal(moves.length, 2);
});

test("a linked measurement opts into focus only for a new selected record", () => {
  const { connection, deliver, notebook, context } = earthView();
  const moves = [];
  const view = { camera: () => ({ zoom: 3 }), focusPlace: (...args) => moves.push(args) };
  connection.onState(({ focus, state }, fresh) => {
    if (focus && fresh && state.status === "selected")
      context.focusEarthRecord(view, { lat: -17, lon: -65 });
  });
  const port = channel();
  deliver({ data: { v: 1, type: "ci.view.connect", name: "fire", layer: "detections", focus: true }, source: notebook, ports: [port] });
  const state = id => ({ data: { type: "state", name: "fire", layer: "detections", id, status: id ? "selected" : "empty" } });
  port.onmessage(state(null));
  port.onmessage(state("a"));
  port.onmessage(state("a"));
  port.onmessage(state(null));
  assert.deepEqual(moves, [[-17, -65, 6]]);
  // Reconnecting the link restores the same choice without another camera jump.
  const next = channel();
  deliver({ data: { v: 1, type: "ci.view.connect", name: "fire", layer: "detections", focus: true }, source: notebook, ports: [next] });
  next.onmessage(state(null));
  assert.equal(moves.length, 1);
  next.onmessage(state("b"));
  assert.equal(moves.length, 2);
});

test("a hosted view asks the shell, and believes only an ancestor at the application's origin", async () => {
  const { connection, posted, deliver, flush, shellWindow, notebook } = earthView();
  assert.deepEqual(posted.filter(([, m]) => m.type === "ci.atlas.open").map(([w, , t]) => [w, t]),
    [["notebook", home], ["shell", home]]);
  const answer = { v: 1, type: "ci.atlas.state", view: "map", saved: { lat: 3 }, start: null };
  deliver({ data: answer, source: { parent: null }, origin: home });
  deliver({ data: answer, source: shellWindow, origin: "null" });
  deliver({ data: { ...answer, view: "other" }, source: shellWindow, origin: home });
  deliver({ data: answer, source: shellWindow, origin: home });
  assert.deepEqual(plain(await connection.opened), { saved: { lat: 3 }, start: null });
  connection.save({ lat: 4 });
  connection.save({ lat: 5 });
  flush();
  const saved = posted.filter(([, m]) => m.type === "ci.atlas.save");
  // The first change goes at once, the next after the 150 ms limit.
  assert.deepEqual(saved, [4, 5].map(lat => ["shell", { v: 1, type: "ci.atlas.save", token: "t", view: "map", state: { lat } }, home]));
  assert.ok(notebook);
});

test("without a shell, as in the editor, the view keeps its state in this tab", async () => {
  const { connection, posted, flush, session } = earthView({ token: null, stored: { lat: 7 } });
  assert.deepEqual(plain(await connection.opened), { saved: { lat: 7 }, start: null });
  assert.equal(posted.filter(([, m]) => m.type?.startsWith("ci.atlas")).length, 0);
  connection.save({ lat: 8 });
  flush();
  assert.equal(session.items["ci.atlas.view.map"], '{"lat":8}');
});

test("linked selections arrive by port from the parent only, and a newer port replaces an older one", () => {
  const { connection, posted, deliver, notebook, shellWindow } = earthView();
  assert.ok(posted.some(([w, m]) => w === "notebook" && m.type === "ci.view.hello"));
  const seen = [];
  connection.onState((link, fresh) => seen.push([link.name, link.state.id, fresh]));
  const first = channel(), second = channel(), other = channel();
  const connect = (port, name, layer, source = notebook) =>
    deliver({ data: { v: 1, type: "ci.view.connect", name, layer }, source, ports: [port] });
  connect(other, "flash", "flashes", shellWindow);
  connect(first, "flash", "flashes");
  connect(second, "flash", "flashes");
  assert.equal(first.closed, true);
  assert.equal(other.onmessage, null);
  const state = (id, scope = "s1") => ({ type: "state", name: "flash", layer: "flashes", scope, revision: 1, id, status: id ? "selected" : "empty" });
  second.onmessage({ data: state("a") });
  second.onmessage({ data: state("b") });
  // The first state was chosen before the page loaded. Only a later change moves time.
  assert.deepEqual(seen, [["flash", "a", false], ["flash", "b", true]]);
  assert.deepEqual([...connection.marks().get("flashes")], ["b"]);
  // Choosing the chosen record clears it. Another layer has no selection to ask.
  assert.equal(connection.select("flashes", "b"), true);
  assert.equal(connection.select("flashes", "c"), true);
  assert.equal(connection.select("cells", "x"), false);
  assert.deepEqual(second.sent, [{ type: "select", scope: "s1", id: null }, { type: "select", scope: "s1", id: "c" }]);
  connection.cursor(5);
  assert.deepEqual(second.sent.at(-1), { type: "cursor", time: 5 });
});

test("two selections link one view, and the parent's ready gets a new hello", () => {
  const { connection, posted, deliver, notebook } = earthView();
  const flash = channel(), cell = channel();
  for (const [port, name, layer] of [[flash, "flash", "flashes"], [cell, "cell", "cells"]])
    deliver({ data: { v: 1, type: "ci.view.connect", name, layer }, source: notebook, ports: [port] });
  flash.onmessage({ data: { type: "state", name: "flash", layer: "flashes", scope: "f", id: "a", status: "selected" } });
  cell.onmessage({ data: { type: "state", name: "cell", layer: "cells", scope: "c", id: "x", status: "selected" } });
  assert.deepEqual(Object.fromEntries([...connection.marks()].map(([k, v]) => [k, [...v]])), { flashes: ["a"], cells: ["x"] });
  connection.select("cells", "y");
  assert.deepEqual(cell.sent, [{ type: "select", scope: "c", id: "y" }]);
  assert.deepEqual(flash.sent, []);
  const hellos = () => posted.filter(([, m]) => m.type === "ci.view.hello").length;
  const before = hellos();
  deliver({ data: { v: 1, type: "ci.view.ready" }, source: notebook });
  assert.equal(hellos(), before + 1);
});

const saves = posted => posted.filter(([, m]) => m.type === "ci.atlas.save").map(([, m]) => m.state);

test("a change after a pause is saved at once, and the end of a gesture sends what was held", async () => {
  const { connection, posted, deliver, advance, shellWindow } = earthView();
  deliver({ data: { v: 1, type: "ci.atlas.state", view: "map", saved: null, start: null }, source: shellWindow, origin: home });
  await connection.opened;
  advance(1000);
  // A rerun or a reload can follow a click at once. Nothing may wait for a timer.
  connection.save({ lat: 1 });
  assert.deepEqual(saves(posted), [{ lat: 1 }]);
  // Continuous motion sends at most every 150 ms.
  advance(50);
  connection.save({ lat: 2 });
  connection.save({ lat: 3 });
  assert.deepEqual(saves(posted), [{ lat: 1 }]);
  advance(100);
  assert.deepEqual(saves(posted), [{ lat: 1 }, { lat: 3 }]);
  // The map reports the end of a pan or zoom, and the last position goes then.
  advance(20);
  connection.save({ lat: 4 });
  connection.settle();
  assert.deepEqual(saves(posted), [{ lat: 1 }, { lat: 3 }, { lat: 4 }]);
  advance(1000);
  assert.equal(saves(posted).length, 3);
});

test("a view with too many layers to remember still keeps its camera and time", async () => {
  const { connection, posted, deliver, shellWindow } = earthView();
  deliver({ data: { v: 1, type: "ci.atlas.state", view: "map", saved: null, start: null }, source: shellWindow, origin: home });
  await connection.opened;
  const visible = Object.fromEntries(Array.from({ length: 130 }, (_, i) => ["layer-" + String(i).padStart(58, "0"), true]));
  connection.save({ view: "tiles", lat: 5, lon: 6, zoom: 4, time: 10, hours: 6, visible });
  assert.deepEqual(saves(posted), [{ view: "tiles", lat: 5, lon: 6, zoom: 4, time: 10, hours: 6 }]);
});

test("an opening from Overview of the wrong form is not used", async () => {
  const { connection, deliver, shellWindow, context } = earthView();
  const good = { id: "h1", address: "study", lat: 5, lon: 5, zoom: 4, time: 10 };
  for (const start of [{ ...good, id: { x: 1 } }, { ...good, id: "x".repeat(65) }, { ...good, lat: "5" },
    { ...good, address: 3 }, { ...good, zoom: "4" }, { ...good, time: NaN }, [good], "h1"])
    assert.equal(context.earthHandoff(start), null, JSON.stringify(start));
  assert.deepEqual(plain(context.earthHandoff({ ...good, zoom: null, time: null, extra: "x".repeat(9000) })),
    { ...good, zoom: null, time: null });
  deliver({ data: { v: 1, type: "ci.atlas.state", view: "map", saved: null, start: { ...good, id: { x: 1 } } }, source: shellWindow, origin: home });
  assert.deepEqual(plain(await connection.opened), { saved: null, start: null });
});

test("the tab ignores a saved Overview or handoff of the wrong form or size", () => {
  const { context } = shell();
  const overview = { view: "globe", lat: -17, lon: -65, zoom: 5, time: 10, hours: 6, visible: { a: true } };
  const handoff = { id: "h1", address: "study", lat: -17, lon: -65, zoom: 5, time: 10 };
  const read = saved => plain(context.earthTab(storage({ "ci.atlas.tab.1": JSON.stringify(saved) })).read());
  assert.deepEqual(read({ overview, handoff, views: {} }), { overview, handoff, views: {} });
  for (const bad of [{ ...overview, pad: "x".repeat(1e6) }, { ...overview, view: "orbit" },
    { ...overview, lat: "abc" }, { ...overview, lon: null }, "globe", [overview]])
    assert.equal(read({ overview: bad, handoff: null, views: {} }).overview, null, JSON.stringify(bad).slice(0, 80));
  assert.equal(read({ overview, handoff: { ...handoff, id: { x: 1 } }, views: {} }).handoff, null);
  assert.deepEqual(read({ overview, handoff: null, views: [] }), { overview: null, handoff: null, views: {} });
  // A saved view that grew too large is not handed back.
  const { say, replies } = shell({ saved: { overview: null, handoff: null, views: { "study/map": { pad: "x".repeat(9000) } } } });
  say("ci.atlas.open", { view: "map" });
  assert.equal(replies.at(-1)[0].saved, null);
});

test("the workspace cursor ends at the view's last time, and a new port starts there", () => {
  const { connection, deliver, advance, notebook } = earthView();
  const port = channel();
  deliver({ data: { v: 1, type: "ci.view.connect", name: "flash", layer: "flashes" }, source: notebook, ports: [port] });
  const cursors = p => p.sent.filter(m => m.type === "cursor").map(m => m.time);
  connection.cursor(1);
  advance(30);
  connection.cursor(2);
  connection.cursor(3);
  assert.deepEqual(cursors(port), [1]);
  advance(70);
  assert.deepEqual(cursors(port), [1, 3]);
  // The same time again is not news.
  advance(500);
  connection.cursor(3);
  assert.deepEqual(cursors(port), [1, 3]);
  const later = channel();
  deliver({ data: { v: 1, type: "ci.view.connect", name: "cell", layer: "cells" }, source: notebook, ports: [later] });
  assert.deepEqual(cursors(later), [3]);
});

test("a selection that arrived before the view listened still marks it", () => {
  const { connection, deliver, notebook } = earthView();
  const port = channel();
  deliver({ data: { v: 1, type: "ci.view.connect", name: "flash", layer: "flashes" }, source: notebook, ports: [port] });
  port.onmessage({ data: { type: "state", name: "flash", layer: "flashes", scope: "s", revision: 1, id: "f2", status: "selected" } });
  const seen = [];
  connection.onState((link, fresh) => seen.push([link.layer, link.state.id, fresh]));
  assert.deepEqual(seen, [["flashes", "f2", false]]);
});
