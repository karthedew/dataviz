const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

test("Leaflet uses the shared Sentinel mosaic and credits it while detail tiles are present", () => {
  const events = {}, elements = {};
  let imagery;
  const L = {
    map: () => ({ setView() { return this; }, on() { return this; }, getPane() {} }),
    gridLayer: () => ({ addTo() {} }),
    tileLayer(url, options) {
      imagery = { url, ...options };
      return { on(name, fn) { events[name] = fn; }, addTo() {} };
    },
    DomEvent: { disableClickPropagation() {} },
    DomUtil: {
      create(tag, name) {
        return elements[name] = { style: {}, getContext() {} };
      },
    },
  };
  const context = vm.createContext({
    L, Image: class {}, Path2D: class {}, ResizeObserver: class { observe() {} },
    navigator: { onLine: true }, window: { addEventListener() {} },
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/tiles.js"), "utf8"), context);
  const shared = vm.runInContext("earthTiles", context);
  context.createTiles({ style: {}, clientHeight: 500 }, { lat: 40, lon: -105, zoom: 8 });
  assert.equal(imagery.url, shared.url);
  assert.match(imagery.url, /s2cloudless_3857\/default\/g\/\{z\}\/\{y\}\/\{x\}\.jpg$/);
  assert.equal(imagery.minZoom, shared.minZoom);
  assert.equal(imagery.maxZoom, shared.maxZoom);

  const credit = elements["tile-credit"];
  const tile = {};
  events.tileload({ tile });
  assert.equal(credit.innerHTML, shared.credit);
  assert.match(credit.innerHTML, /Copernicus Sentinel data 2016 &amp; 2017/);
  assert.match(credit.innerHTML, /CC BY 4\.0/);
  credit.textContent = "";
  events.tileunload({ tile });
  assert.match(credit.textContent, /NASA Blue Marble/);
});

// Leaflet objects that accept any call, keep their event handlers and say which layers are on the map.
function leaflet() {
  const grids = [], onMap = new Set();
  const any = (own = {}) => {
    const handlers = {};
    const self = new Proxy(own, { get(target, name) {
      if (name in target) return target[name];
      if (name === "then" || typeof name === "symbol") return undefined;
      return () => self;
    } });
    Object.assign(own, {
      handlers,
      on(names, fn) { for (const n of names.split(" ")) (handlers[n] ??= []).push(fn); return self; },
      fire(name, event = {}) { for (const fn of handlers[name] ?? []) fn(event); },
    });
    return self;
  };
  const map = any({ hasLayer: layer => onMap.has(layer), project: () => ({ x: 0, y: 0 }), getZoom: () => 3 });
  const grid = () => {
    const layer = any();
    layer.addTo = () => { onMap.add(layer); layer.fire("add"); return layer; };
    layer.remove = () => { onMap.delete(layer); layer.fire("remove"); return layer; };
    grids.push(layer);
    return layer;
  };
  return { map, grids, L: { map: () => map, gridLayer: grid, tileLayer: grid, latLngBounds: () => any(), DomEvent: any(), DomUtil: any({ create: () => any({ style: {} }) }) } };
}

test("a map is drawn once its base has arrived and no layer still waits for a tile", () => {
  const { L, grids } = leaflet();
  const images = [];
  const context = vm.createContext({
    L, navigator: { onLine: false }, Path2D: class { moveTo() {} lineTo() {} },
    Image: class { constructor() { images.push(this); } }, ResizeObserver: class { observe() {} },
    window: { addEventListener() {} }, regionalImagery: { url: null }, blueMarble: null,
    document: { createElement: () => ({ getContext: () => null, style: {} }) },
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/tiles.js"), "utf8"), context);
  const reports = [];
  context.createTiles({ style: {}, clientHeight: 500 }, { lat: 0, lon: 0, zoom: 3, onSettled: drawn => reports.push(drawn) });
  const [base] = grids;
  const tile = name => ({ name });
  // Before the base image arrives nothing is drawn, whatever its tiles do.
  const early = tile("early");
  base.fire("tileloadstart", { tile: early });
  base.fire("tileload", { tile: early });
  assert.equal(reports.at(-1), false);
  images[0].onload();
  assert.equal(reports.at(-1), true);
  const [a, b] = [tile("a"), tile("b")];
  base.fire("tileloadstart", { tile: a });
  base.fire("tileloadstart", { tile: b });
  base.fire("tileload", { tile: a });
  assert.equal(reports.at(-1), false);
  // A tile that fails, or that the view drops before it arrives, no longer counts.
  base.fire("tileunload", { tile: b });
  assert.equal(reports.at(-1), true);
  base.fire("tileloadstart", { tile: a });
  base.fire("tileerror", { tile: a });
  assert.equal(reports.at(-1), true);
  // Another watched layer that waits keeps the map unfinished.
  const other = grids.slice(1).find(g => g.handlers.tileloadstart);
  assert.ok(other, "a second layer is watched");
  other.fire("tileloadstart", { tile: tile("c") });
  assert.equal(reports.at(-1), false);
});
