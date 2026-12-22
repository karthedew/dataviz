const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const assets = path.join(__dirname, "../src/constellation_insights/assets");
const source = fs.readFileSync(path.join(assets, "places.js"), "utf8");
const createIndex = vm.runInNewContext(source + "\ncreatePlaceIndex");
const bundled = createIndex(require(path.join(assets, "places.json")));

test("offline search resolves GeoNames IDs, accented names, and geographic qualifiers", () => {
  for (const query of ["Denver, CO", "denver colorado", "Denver, Colorado, United States", "DENVER CO US"]) {
    const first = bundled.search(query)[0];
    assert.equal(first.id, 5419384);
    assert.equal(first.label, "Denver, Colorado, United States");
    assert.equal(bundled.get(String(first.id)).name, "Denver");
  }
  assert.equal(bundled.get("unknown"), undefined);
  assert.equal(bundled.search("sao paulo, br")[0].name, "São Paulo");
  assert.equal(bundled.search("PARIS")[0].country, "France");
  assert.equal(bundled.search("Paris, TX")[0].region, "Texas");
  assert.equal(bundled.search("New York, NY")[0].country, "United States");
  assert.equal(bundled.search("St John's, Canada")[0].name, "St. John's");
});

test("whole names outrank prefixes and words, then ties use population order", () => {
  const index = createIndex({
    countries: { FJ: "Fiji" }, regions: {}, cities: [
      [1, "West Coast", 1, 2, 100000, "FJ.", 0],
      [2, "Coastview", 3, 4, 90000, "FJ.", 0],
      [3, "Coast", 5, 6, 80000, "FJ.", 0],
      [4, "Cøast", 7, 8, 70000, "FJ.", 0, "Coast"],
    ],
  });
  assert.deepEqual(Array.from(index.search("coast"), p => p.id), [3, 4, 2, 1]);
  assert.deepEqual(Array.from(index.search("coa", 2), p => p.id), [2, 3]);
  assert.equal(index.search("coast", 0).length, 0);
});

test("coordinates produce a pin without matching GeoNames, with strict range checks", () => {
  for (const [query, lat, lon] of [[" +39.7, -104.99 ", 39.7, -104.99], ["0 0", 0, 0], ["-90 180", -90, 180]]) {
    const [point] = bundled.search(query);
    assert.equal(point.id, null);
    assert.equal(point.lat, lat);
    assert.equal(point.lon, lon);
    assert.equal(point.name, point.label);
  }
  for (const query of ["", ",", "   ", "!!!", "0, -181", "91, 1", "1e3, 0"]) {
    assert.equal(bundled.search(query).length, 0, query);
  }
});

const view = { width: 600, height: 240, zoom: 8, measure: text => text.length * 8 };
const index = createIndex({
  countries: { FJ: "Fiji" }, regions: {}, cities: [
    [1, "City", 0, -170, 4000000, "FJ.", 0],
    [2, "Town", 0, -169, 30000, "FJ.", 0],
    [3, "East", 0, 170, 20000, "FJ.", 0],
    [4, "Outside", -40, 14, 17000, "FJ.", 0],
  ],
});

test("a selected place wins collisions and survives hidden labels and coarse zoom", () => {
  const project = lon => ({ x: lon + 300, y: 80, visible: lon !== 14 });
  const ids = options => Array.from(index.labels({ ...view, project, ...options }), p => p.place.id);
  assert.deepEqual(ids({ zoom: 2 }), [1]);
  assert.deepEqual(ids({}), [1, 3]);
  const selected = index.get(2);
  assert.deepEqual(ids({ selected }), [2, 3]);
  assert.deepEqual(ids({ selected, zoom: 2 }), [2]);
  assert.deepEqual(ids({ showLabels: false }), []);
  assert.deepEqual(ids({ selected, showLabels: false }), [2]);
  assert.deepEqual(ids({ selected: index.get(4), showLabels: false }), []);
  assert.deepEqual(ids({ selected: index.search("0, -170")[0], showLabels: false }), [null]);
});

test("bounds crossing the dateline prune before projection and pick the visible map copy", () => {
  for (const bounds of [[160, -5, -160, 5], [160, -5, 200, 5], [-200, -5, -160, 5]]) {
    const projected = [];
    const labels = index.labels({
      ...view, bounds, worldWidth: 3600,
      project(lon) {
        projected.push(lon);
        return { x: lon * 10 - 1500, y: 60 };
      },
    });
    assert.deepEqual(projected, [-170, -169, 170]);
    assert.deepEqual(Array.from(labels, label => label.x), [400, 200]);
  }
});

test("only visible, finite points receive labels and edge labels face inward", () => {
  const positions = new Map([
    [-170, { x: 598, y: 1 }], [-169, null], [170, { x: NaN, y: 30 }], [14, { x: 45, y: 245 }],
  ]);
  const labels = index.labels({ ...view, project: lon => positions.get(lon) });
  assert.equal(labels.length, 1);
  const [label] = labels;
  assert.ok(label.textX + view.measure(label.place.name) < label.x);
  assert.ok(label.textY >= 10);
});

test("a wide selected coordinate on a phone keeps its anchor and fits above the pin", () => {
  const selected = index.search("-32.889123, -119.876543")[0];
  const [label] = index.labels({
    ...view, selected, width: 300, showLabels: false, project: () => ({ x: 150, y: 120 }),
  });
  assert.equal(label.x, 150);
  assert.equal(label.y, 120);
  assert.ok(label.textX >= 0 && label.textX + view.measure(label.place.name) < 300);
  assert.ok(label.textY < label.y - 12);
});

test("place names move to the other side of a pin to avoid map controls", () => {
  const [pin] = index.labels({
    ...view, selected: index.get(1), showLabels: false, project: () => ({ x: 100, y: 80 }),
    avoid: [{ left: 110, right: 170, top: 60, bottom: 120 }],
  });
  assert.ok(pin.textX < pin.x);
});
