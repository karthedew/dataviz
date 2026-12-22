const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/tiles.js"), "utf8");
function month(m, maxZoom = 8) {
  return { url: "/blue-marble/" + m + "/{z}/{x}/{y}", credit: "NASA month " + m, minZoom: 0, maxZoom };
}
const december = month(12), february = month(2);
const months = { 12: december, 2: february };

function setup({ blueMarble, regionalImagery, onLine = true }) {
  const layers = [], listeners = {}, elements = {};
  const frame = vm.createContext({
    blueMarble, regionalImagery, navigator: { onLine },
    Image: class {}, Path2D: class {}, ResizeObserver: class { observe() {} },
    window: { addEventListener(name, fn) { listeners[name] = fn; } },
    L: {
      map: () => ({ setView() { return this; }, on() { return this; }, getPane() {} }),
      gridLayer: () => ({ addTo() {} }),
      tileLayer(url, options) {
        const tile = { style: {} };
        const layer = {
          url, ...options, events: {},
          on(event, fn) { this.events[event] = fn; },
          addTo() { this.active = true; this.events.tileload({ tile }); },
          remove() { this.active = false; this.events.tileunload({ tile }); },
        };
        layers.push(layer);
        return layer;
      },
      DomEvent: { disableClickPropagation() {} },
      DomUtil: { create: (_, name) => elements[name] = { style: {}, getContext() {} } },
    },
  });
  vm.runInContext(script, frame);
  function start(time) {
    return frame.createTiles({ style: {}, clientHeight: 480 }, { lat: 0, lon: 0, zoom: 5, time });
  }
  return { frame, layers, listeners, elements, start };
}

test("Blue Marble selects a UTC month, preferring the previous month for year-end ties", () => {
  const { frame } = setup({ blueMarble: months });
  const select = frame.blueMarbleFor;
  assert.equal(select(Date.parse("2024-02-01T00:30:00+01:00")), december);
  assert.equal(select(Date.UTC(2024, 1, 1)), february);
  assert.equal(select(Date.UTC(2024, 2, 1)), february);
  assert.equal(select(Date.UTC(2024, 10, 1)), december);
  assert.equal(select(0), december);
  assert.equal(setup({ blueMarble: { 12: december } }).frame.blueMarbleFor(Date.UTC(2024, 5)), december);
  for (const blueMarble of [undefined, null, {}]) assert.equal(setup({ blueMarble }).frame.blueMarbleFor(0), null);
});

test("monthly map reuses one layer across frames and replaces only that layer on a source change", () => {
  const regional = { url: "/imagery/{z}/{x}/{y}", minZoom: 8, maxZoom: 18, credit: "Denver", online: true };
  const { layers, listeners, elements, frame, start } = setup({ blueMarble: months, regionalImagery: regional });
  const view = start(Date.UTC(2024, 11, 31));
  const [base, global, local] = [...layers].sort((a, b) => a.zIndex - b.zIndex);
  assert.equal(base.url, december.url);
  assert.equal(base.maxNativeZoom, 8);
  assert.equal(base.maxZoom, 18);
  assert.match(global.url, /tiles\.maps\.eox\.at/);
  assert.equal(global.minZoom, 9);
  assert.equal(local.url, regional.url);
  assert.match(elements["tile-credit"].innerHTML, /NASA month 12.*EOxCloudless.*Denver/s);
  for (let i = 0; i < 120; i++) view.setTime(Date.UTC(2025, 0, 1) + i * 3600000);
  assert.equal(layers.length, 3);
  view.setTime(Date.UTC(2025, 1, 1));
  assert.equal(layers.length, 4);
  assert.equal(base.active, false);
  const replacement = layers[3];
  assert.equal(replacement.url, february.url);
  assert.equal(replacement.zIndex, base.zIndex);
  frame.navigator.onLine = false;
  listeners.offline();
  assert.equal(global.active, false);
  assert.ok(local.active && replacement.active);
  assert.equal(elements["tile-credit"].innerHTML, "NASA month 2 · Denver");
  frame.navigator.onLine = true;
  listeners.online();
  assert.ok(global.active && local.active && replacement.active);
});

test("an offline-only configuration uses Blue Marble without constructing a public tile layer", () => {
  const { start, layers } = setup({ blueMarble: months, regionalImagery: { url: null } });
  const view = start(Date.UTC(2024, 11));
  view.setTime(Date.UTC(2025, 1));
  assert.deepEqual(layers.map(layer => layer.url), [december.url, february.url]);
});

test("EOX starts where the least detailed installed month ends", () => {
  const { start, layers } = setup({ blueMarble: { 12: december, 2: month(2, 6) } });
  start(Date.UTC(2024, 11));
  assert.equal(layers.find(layer => layer.url.includes("eox.at")).minZoom, 7);
});
