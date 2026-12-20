const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const pack = {
  url: "/imagery/{z}/{x}/{y}",
  bounds: [-105.1, 39.6, -104.9, 39.8],
  minZoom: 8,
  maxZoom: 18,
  credit: "USGS &amp; USDA",
};

function views(regionalImagery, onLine, blueMarble) {
  const layers = [], requests = [], overlays = [];
  const frame = vm.createContext({
    regionalImagery, blueMarble, navigator: {onLine}, textures: {day: "day.webp"}, terrainCredit: "terrain",
    document: {createElement: () => ({})},
    Image: class {}, Path2D: class {}, ResizeObserver: class { observe() {} },
    window: {addEventListener() {}},
    L: {
      map: () => ({setView() {return this;}, on() {return this;}, getPane() {}}),
      gridLayer: () => ({addTo() {}}),
      tileLayer: (url, options) => ({
        on() {}, addTo() { layers.push({url, ...options}); }, remove() {},
      }),
      DomEvent: {disableClickPropagation() {}},
      DomUtil: {create: () => ({style: {}, getContext() {}})},
    },
  });
  for (const name of ["tiles.js", "cesium-globe.js"]) {
    const file = path.join(__dirname, "../src/constellation_insights/assets", name);
    vm.runInContext(fs.readFileSync(file, "utf8"), frame);
  }
  frame.createTiles({style: {}, clientHeight: 500}, {lat: 40, lon: -105, zoom: 10});
  const globe = {
    imageryLayers: {
      addImageryProvider() {},
      // The bundled texture occupies Cesium layer zero.
      add(layer, index) { overlays.splice(index === undefined ? overlays.length : index - 1, 0, layer); },
      remove(layer) { overlays.splice(overlays.indexOf(layer), 1); },
    },
  };
  const C = {
    Credit: class {constructor(html) { this.html = html; }},
    SingleTileImageryProvider: class {},
    WebMercatorTilingScheme: class {},
    Rectangle: {fromDegrees(...args) { return args; }},
    UrlTemplateImageryProvider: class {
      errorEvent = {addEventListener() {}};
      constructor(options) { Object.assign(this, options); }
      requestImage(...coords) { requests.push(coords); }
    },
    ImageryLayer: class {
      constructor(source, options) { Object.assign(this, options, {source}); }
    },
  };
  const detail = frame.createEarthImagery(globe, C);
  const setTime = frame.seasonalSurface(globe, C);
  return {layers, detail, requests, overlays, setTime};
}

test("the globe swaps only its NASA layer across UTC month changes, including rewind", () => {
  const months = Object.fromEntries(Array.from({length: 12}, (_, i) => [
    i + 1, {url: "/blue-marble/" + (i + 1), credit: "NASA " + (i + 1), minZoom: 0, maxZoom: 8},
  ]));
  const {overlays, setTime} = views({...pack, online: true}, true, months);
  const [online, regional] = overlays;
  for (const month of [11, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 0]) {
    const time = Date.UTC(2025, month, 1);
    setTime(time);
    const layer = overlays[0];
    assert.equal(layer.source.url, months[month + 1].url);
    assert.equal(layer.source.getTileCredits(0, 0, 0)[0].html, "NASA " + (month + 1));
    setTime(time + 60000);
    assert.equal(overlays[0], layer);
    assert.deepEqual(overlays.slice(1), [online, regional]);
  }
  const offline = views({url: null}, false, months);
  offline.setTime(Date.UTC(2024, 1, 29));
  assert.equal(offline.overlays.length, 1);
  assert.equal(offline.overlays[0].source.url, months[2].url);
  assert.ok(offline.overlays[0].show);
});

test("online coverage continues beyond a regional archive on the map and globe", () => {
  const hybrid = {...pack, online: true};
  const {layers, overlays, detail} = views(hybrid, true);
  assert.equal(layers.length, 2);
  assert.equal(overlays.length, 2);
  assert.match(layers[0].url, /tiles\.maps\.eox\.at/);
  assert.equal(layers[0].bounds, undefined);
  assert.equal(layers[0].maxNativeZoom, 14);
  assert.equal(layers[1].url, pack.url);
  assert.ok(layers[1].zIndex > layers[0].zIndex);
  assert.equal(detail, overlays[0]);
  assert.equal(detail.source.url, layers[0].url);
  assert.equal(detail.source.rectangle, undefined);
  assert.equal(overlays[1].source.url, pack.url);
  assert.deepEqual(overlays[1].source.rectangle, pack.bounds);
  const offline = views(hybrid, false);
  assert.deepEqual(offline.layers.map(layer => layer.url), [pack.url]);
  assert.deepEqual(offline.overlays.map(layer => layer.show), [false, true]);
});

test("both earth views honor regional bounds and zoom levels with or without internet", () => {
  for (const online of [false, true]) {
    const {layers, detail, requests} = views(pack, online);
    assert.equal(layers.length, 1);
    assert.equal(layers[0].url, pack.url);
    assert.equal(layers[0].maxNativeZoom, 18);
    assert.deepEqual(Array.from(layers[0].bounds, pair => [...pair]), [[39.6, -105.1], [39.8, -104.9]]);
    assert.ok(detail.show);
    assert.deepEqual(detail.source.rectangle, pack.bounds);
    assert.equal(detail.source.url, pack.url);
    assert.equal(detail.source.maximumLevel, 18);
    detail.source.requestImage(0, 0, 7);
    detail.source.requestImage(53, 97, 8);
    assert.deepEqual(requests, [[53, 97, 8, undefined]]);
    const credits = detail.source.getTileCredits(53, 97, 8);
    assert.equal(credits.length, 1);
    assert.equal(credits[0].html, pack.credit);
  }
});

test("embedded local figures never construct detail tile providers", () => {
  for (const online of [false, true]) {
    const {layers, detail} = views({url: null}, online);
    assert.equal(layers.length, 0);
    assert.equal(detail, null);
  }
});
