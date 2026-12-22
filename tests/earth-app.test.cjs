const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const asset = name => fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets", name), "utf8");
const plain = value => JSON.parse(JSON.stringify(value));
const hour = 3600000;
const start = Date.parse("2026-12-15T07:00:00Z");

function model(view = "globe") {
  return {
    kind: "replay", view, embed: { id: "observations", token: null },
    center: [-17, -65], zoom: 3, time: start + hour,
    replay: { start, end: start + hour, hours: 1, speed: 60, layers: [{
      key: "detections", title: "Detections", mode: "events", visible: true,
      symbol: "dot", color: "#ff985d", icon: "flame", labelled: true,
      source: { variable: "Radiative power", unit: "MW", description: "Test sample" },
      rows: [
        { key: "a", lat: -17, lon: -65, time: start + 5 * 60000, value: 10, label: "First" },
        { key: "b", lat: -18, lon: -66, time: start + 55 * 60000, value: 20, label: "Last" },
      ],
    }] },
  };
}

// Run the real app, replay index and frame connection. Only DOM/canvas and the GPU
// renderer are substitutes; interactions go through app.js's actual event handlers.
async function harness(spec = model(), saved = null) {
  const elements = new Map(), events = [], timers = new Map(), frames = new Map();
  let drawn = [];
  let serial = 0, clock = 0;
  function element(selector) {
    if (!elements.has(selector)) elements.set(selector, {
      listeners: new Map(), dataset: {}, clientWidth: 800, clientHeight: 600,
      classList: { toggle() {}, remove() {}, contains() { return false; } },
      style: { setProperty() {} }, attributes: {},
      setAttribute(name, value) { this.attributes[name] = value; },
      addEventListener(name, listener) {
        const listeners = this.listeners.get(name) || [];
        listeners.push(listener);
        this.listeners.set(name, listeners);
      },
      dispatch(name, event) { for (const listener of this.listeners.get(name) || []) listener(event); },
      getBoundingClientRect: () => ({ left: 0, top: 0 }),
      querySelector: selector => selector === ".spark span" ? null : element(selector),
      closest() { return this; },
    });
    return elements.get(selector);
  }
  const document = {
    baseURI: "http://localhost/notebooks/fire/", addEventListener() {},
    querySelector: element, querySelectorAll: () => [], getElementById: () => null,
  };
  const pen = Object.fromEntries(["clearRect", "beginPath", "arc", "fill", "stroke", "save", "restore", "moveTo", "lineTo", "closePath", "setLineDash"].map(key => [key, () => {}]));
  pen.clearRect = () => { drawn = []; };
  let camera, mapOptions;
  function renderer(options) {
    let lat = options.center?.[0] ?? options.lat, lon = options.center?.[1] ?? options.lon, zoom = options.zoom ?? 3;
    const moves = [];
    return camera = {
      moves, paths: { width: 800, height: 600, getContext: () => pen },
      project: (lon, lat) => ({ visible: true, x: lon + 180, y: 90 - lat }),
      camera: () => ({ lat, lon, zoom }),
      focusPlace(a, b, level) { [lat, lon, zoom] = [a, b, level]; moves.push([a, b, level]); options.change?.(); },
      setView(a, b) { [lat, lon] = [a, b]; options.change?.(); },
      clouds() {}, update: () => options.change?.(), setTime() {},
      draw(points) { this.points = points; drawn = points.map(p => ({ ...p })); }, onViewChange() {}, onViewSettled() {},
      placeView() { return { project: this.project, worldWidth: 800 }; },
    };
  }
  const parent = { postMessage() {} };
  parent.parent = parent;
  const store = new Map(saved ? [["ci.atlas.view.observations", JSON.stringify(saved)]] : []);
  const context = vm.createContext({
    document, URL, URLSearchParams, JSON, Map, Set, Promise, icons: {}, pages: null, textures: {},
    location: { search: "" }, parent,
    // Defer the automatic page boot; this test calls the real Earth boot explicitly.
    initial: { application: { load: () => new Promise(() => {}), active: () => false } },
    performance: { now: () => clock },
    sessionStorage: { getItem: key => store.get(key) ?? null, setItem: (key, value) => store.set(key, value) },
    localStorage: { getItem: () => null },
    addEventListener: (name, handler) => events.push([name, handler]),
    removeEventListener: (name, handler) => { const index = events.findIndex(([n, h]) => n === name && h === handler); if (index >= 0) events.splice(index, 1); },
    setTimeout: (callback, wait) => { const id = ++serial; timers.set(id, [clock + wait, callback]); return id; },
    clearTimeout: id => timers.delete(id),
    requestAnimationFrame: callback => { const id = ++serial; frames.set(id, callback); return id; },
    cancelAnimationFrame: id => frames.delete(id),
    createSpaceView: (_, options) => renderer(options),
    createTiles: (_, options) => { mapOptions = options; return renderer(options); },
    // These controls only open menus and don't affect the tested selection/replay path.
    bindClearView() {}, mapSettings: () => "", bindMapMenus() {}, bindMapSettings() {},
  });
  vm.runInContext("window = globalThis", context);
  for (const name of ["globe.js", "host.js", "atlas-view.js", "replay.js", "app.js"])
    vm.runInContext(asset(name), context);
  const draw = context.drawObservation;
  context.drawObservation = (ctx, point, x, y) => { drawn.push({ ...point }); draw(ctx, point, x, y); };
  await context.mountEarthView(spec);
  function connect(focus = true) {
    const sent = [], port = { postMessage: message => sent.push(plain(message)), close() {} };
    for (const [name, handler] of events) if (name === "message") handler({
      data: { v: 1, type: "ci.view.connect", name: "anomaly", layer: "detections", focus }, source: parent, ports: [port],
    });
    return {
      sent,
      state(id) { port.onmessage({ data: { type: "state", scope: "fire", id, status: id ? "selected" : "empty" } }); },
    };
  }
  function advance(ms) {
    clock += ms;
    const pending = [...frames.values()];
    frames.clear();
    for (const frame of pending) frame(clock);
    for (const [id, [at, callback]] of [...timers]) if (at <= clock) { timers.delete(id); callback(); }
  }
  function pick(row) {
    if (spec.view === "tiles") return mapOptions.onSelect("sample:0:" + row);
    const item = spec.replay.layers[0].rows[row];
    const event = { clientX: item.lon + 180, clientY: 90 - item.lat, button: 0, pointerId: 1, target: { closest: () => null } };
    for (const name of ["pointerdown", "pointerup", "click"]) element("#space").dispatch(name, event);
  }
  return { element, camera, connect, advance, pick, drawn: () => drawn, handle: context.earthView };
}

test("Fire's globe hit test sends the selection and its reply zooms the real app camera", async () => {
  const app = await harness();
  const link = app.connect();
  link.state(null);
  app.camera.moves.length = 0;
  app.pick(0);
  assert.deepEqual(link.sent.at(-1), { type: "select", scope: "fire", id: "a" });
  link.state("a");
  assert.deepEqual(app.camera.moves, [[-17, -65, 6]]);
  assert.deepEqual([...app.handle.marks().get("detections")], ["a"]);
  // A repeated state/rerender must not undo a subsequent pan.
  link.state("a");
  assert.equal(app.camera.moves.length, 1);
});

test("a linked table selection brings a future point into view and stops replay", async () => {
  const app = await harness({ ...model(), time: start });
  const link = app.connect();
  link.state(null);
  app.element("#play").onclick();
  app.advance(100);
  link.state("b");
  assert.equal(app.handle.capture().time, start + 55 * 60000);
  assert.deepEqual(app.camera.moves.at(-1), [-18, -66, 6]);
  app.advance(100);
  assert.equal(app.handle.capture().time, start + 55 * 60000);
});

test("an inherited 13:15 cursor cannot blank a Measurements replay ending at 08:00", async () => {
  const app = await harness(model("tiles"), {
    view: "tiles", lat: -17, lon: -65, zoom: 3, time: start + 6.25 * hour, hours: 1,
  });
  assert.equal(app.handle.capture().time, start + hour);
  assert.equal(app.camera.points.length, 2);
  assert.equal(app.element(".map-coverage").hidden, true);
  // The first opening handed off by Overview follows the same bounds.
  app.handle.begin({ lat: -17, lon: -65, zoom: 3, time: start + 6.25 * hour });
  assert.equal(app.handle.capture().time, start + hour);
  assert.equal(app.camera.points.length, 2);
});

test("restoring a selected point keeps the camera, and point focus remains opt-in", async () => {
  const app = await harness(model("tiles"), { view: "tiles", lat: -19, lon: -67, zoom: 7, time: start + hour, hours: 1 });
  const link = app.connect();
  app.camera.moves.length = 0;
  link.state("a");
  assert.equal(app.camera.moves.length, 0, "the initial selection does not replace the reader's camera");
  assert.equal(app.handle.capture().zoom, 7);
  const passive = app.connect(false);
  passive.state("a");
  app.pick(1);
  assert.deepEqual(passive.sent.at(-1), { type: "select", scope: "fire", id: "b" });
  passive.state("b");
  assert.equal(app.camera.moves.length, 0, "an ordinary linked map still just marks the selected point");
});

test("a new cluster fits its authored extent while a rerun of that cluster keeps its camera", async () => {
  const cluster = { ...model("tiles"), center: [-17, -65], zoom: 8 };
  cluster.embed.focus = "run:storm-a";
  const old = { view: "tiles", lat: 10, lon: 20, zoom: 2, time: start + 6.25 * hour, hours: 1 };
  const fresh = await harness(cluster, old);
  assert.deepEqual(plain(fresh.handle.capture()), {
    view: "tiles", lat: -17, lon: -65, zoom: 8, time: start + hour, hours: 1, visible: { detections: true },
  });
  const retained = await harness(cluster, { ...old, focus: "run:storm-a", lat: -18, lon: -66, zoom: 7, time: start + 0.5 * hour });
  assert.equal(retained.handle.capture().zoom, 7);
  assert.equal(retained.handle.capture().time, start + 0.5 * hour);
});

test("Play restarts an ended source hour and advances one minute per real second", async () => {
  const app = await harness(model("tiles"));
  app.element("#play").onclick();
  for (let i = 0; i < 10; i++) app.advance(100);
  assert.equal(app.handle.capture().time, start + 60000);
  assert.equal(app.camera.points.length, 0);
  for (let i = 0; i < 41; i++) app.advance(100);
  assert.equal(app.camera.points.length, 1, "a flash appears when the replay reaches its acquisition time");
  app.element("#play").onclick();
  const paused = app.handle.capture().time;
  app.advance(100);
  assert.equal(app.handle.capture().time, paused);
});

for (const view of ["tiles", "globe"]) test(`${view}: Lightning arrivals flash once, with stable elapsed-occurrence colors through pause and seek`, async () => {
  const spec = model(view), layer = spec.replay.layers[0];
  layer.symbol = "flash";
  layer.timeScale = [layer.rows[0].time, layer.rows[1].time];
  const app = await harness(spec);
  const colors = app.drawn().map(point => point.color);
  assert.notEqual(colors[0], colors[1]);
  assert.ok(app.drawn().every(point => point.pulse === 0));
  app.element("#play").onclick();
  for (let i = 0; i < 50; i++) app.advance(100);
  assert.equal(app.drawn().length, 1);
  assert.equal(app.drawn()[0].pulse, 1);
  assert.equal(app.drawn()[0].color, colors[0]);
  app.advance(600);
  assert.equal(app.drawn()[0].pulse, 0.5);
  app.element("#play").onclick();
  app.advance(10000);
  assert.equal(app.drawn()[0].pulse, 0.5, "pause retains the display age");
  app.element("#speed").onchange({ target: { value: 1 } });
  app.element("#play").onclick();
  app.advance(600);
  assert.equal(app.drawn()[0].pulse, 0, "a speed change does not stretch the outline");
  assert.equal(app.drawn()[0].color, colors[0]);
  app.element("#time").oninput({ target: { value: 55 } });
  assert.deepEqual(app.drawn().map(point => point.color), colors);
  assert.ok(app.drawn().every(point => point.pulse === 0), "a seek does not flash the whole tail");
});
