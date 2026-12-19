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
