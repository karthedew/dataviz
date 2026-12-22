// Run with node --test tests/replay.test.cjs. Exercise the browser's time
// selection code directly without a WebGL context or a browser dependency.
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const context = vm.createContext({});
vm.runInContext(
  fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/replay.js"), "utf8"),
  context,
);
const slice = context.timeSlice;
const hour = 3600000;
function layer(mode) {
  return {
    mode,
    rows: [
      { time: 0, label: "A", value: 0 },
      { time: hour, label: "A", value: 1 },
      { time: hour, label: "B", value: 2 },
      { time: hour * 2, label: "A", value: 3 },
      { time: hour * 4, label: "C", value: 4 },
    ],
  };
}
const values = (l, h, window = 3) => Array.from(slice(l, h * hour, window), (r) => r.value);

test("event windows exclude the lower boundary, include ties at the cursor, and support rewind", () => {
  const l = layer("events");
  assert.deepEqual(values(l, 1), [0, 1, 2]);
  assert.deepEqual(values(l, 4), [3, 4]);
  assert.deepEqual(values(l, 4, 1), [4]);
  assert.deepEqual(values(l, 0), [0]);
  assert.deepEqual(values(l, 8), []);
});

test("each station reports only its newest eligible sample", () => {
  const l = layer("stations");
  assert.deepEqual(values(l, 2), [3, 2]);
  assert.deepEqual(values(l, 2, 1), [3]);
  assert.deepEqual(values(l, 1, 1), [1, 2]);
});

test("solar measurements never look ahead or persist through an empty window", () => {
  const l = layer("series");
  assert.deepEqual(values(l, -1), []);
  assert.deepEqual(values(l, 1.5), [2]);
  assert.deepEqual(values(l, 3, 1), []);
  assert.deepEqual(values(l, 4), [4]);
});

const areas = {
  geometry: "outlines", mode: "events", visible: true, available: true, title: "Storm cells", color: "#b29aff",
  source: { unit: "flashes" }, coverage: [[2 * hour, 3 * hour]],
  rows: [
    { key: "a", label: "A", value: 120, time: 2 * hour, end: 3 * hour, outline: [[0, 179], [0, -179], [2, 180]] },
    { key: "b", label: "B", value: 100, time: 2.5 * hour, end: 2.6 * hour, outline: [[5, 5], [5, 6], [6, 5]] },
  ],
};
const flashes = {
  key: "flashes", mode: "events", visible: true, title: "Flashes", symbol: "flash",
  color: "#b29aff", source: { unit: "fJ" }, timeScale: [0, hour],
  rows: [0, 0.5 * hour, hour].map((time, key) => ({ time, key: String(key), value: 1, lat: 1, lon: 2 })),
};
// The replay writes one reading per layer. Collect them instead of a page.
function replay(...layers) {
  const readings = layers.map(() => ({ textContent: "", closest: () => ({ querySelector: () => null }) }));
  Object.assign(context, {
    $: selector => readings[selector.match(/data-reading="(\d+)"/)?.[1]],
    number: String, dateLabel: String, esc: String, icon: () => "",
    clamp: (value, low, high) => Math.max(low, Math.min(high, value)),
  });
  const result = context.createReplay({ start: 0, end: 12 * hour, hours: 3, layers });
  const at = h => {
    const points = [], shapes = [];
    result.append(points, h * hour, shapes);
    return { points, shapes, readings: readings.map(r => r.textContent) };
  };
  return { result, at };
}

test("flash colors encode fixed occurrence time, independent of playback age and display filtering", () => {
  const { result, at } = replay(flashes);
  const original = at(1).points.map(p => ({ ...p }));
  assert.equal(new Set(original.map(p => p.color)).size, 3);
  assert.ok(original.every(p => Number.isFinite(p.radius)));
  assert.deepEqual(at(2).points.map(p => p.color), original.map(p => p.color));
  assert.equal(replay({ ...flashes, rows: flashes.rows.slice(1) }).at(1).points[0].color, original[1].color);
  assert.match(result.legend(), /Minutes since first flash/);
  assert.match(result.legend(), /60/);
  assert.match(result.legend(), /UTC/);
});

test("native replay pulses only arrivals and clears pulses on a seek without changing colors", () => {
  const { result, at } = replay(flashes);
  at(0.5 - 100 / hour);
  result.advance(0.5 * hour - 100, 0.5 * hour, 100, 1);
  const arrived = { ...at(0.5).points[1] };
  assert.equal(arrived.pulse, 1);
  result.advance(0.5 * hour, 0.5 * hour + 600, 600, 1);
  const faded = at(0.5 + 600 / hour).points[1];
  assert.equal(faded.pulse, 0.5);
  assert.equal(faded.color, arrived.color);
  assert.equal(at(1).points[1].pulse, 0);
  assert.equal(at(0.5).points[1].pulse, 0);
  result.advance(12 * hour, 0, 100, 1);
  assert.equal(at(0).points[0].pulse, 1, "the first strike flashes again when playback loops");
});

test("the shared map/globe painter draws the arrival outline around a flash", () => {
  const arcs = [], strokes = [];
  const pen = {
    beginPath() {}, arc: (...args) => arcs.push(args), fill() {},
    stroke() { strokes.push({ color: this.strokeStyle, alpha: this.globalAlpha }); },
  };
  context.drawObservation(pen, { symbol: "flash", radius: 4, color: "#f7ab66", opacity: 1, pulse: 1 }, 10, 20);
  assert.deepEqual(arcs.map(args => args[2]), [6, 4]);
  assert.deepEqual(strokes[0], { color: "#fff6c9", alpha: 0.72 });
});

test("an outline stays for as long as its interval overlaps the trailing window", () => {
  const { at } = replay(areas);
  assert.deepEqual(at(1.9).readings, ["No coverage at this time"]);
  assert.equal(at(2).shapes.length, 1);
  assert.deepEqual(at(2.5).readings, ["2 areas"]);
  assert.deepEqual(at(5.8).readings, ["1 area"]);
  assert.equal(at(6).shapes.length, 0);
  assert.ok(at(5.8).shapes[0].opacity < at(3).shapes[0].opacity);
});

test("a layer tells missing coverage from zero events and from being hidden", () => {
  const points = { ...layer("events"), visible: true, title: "Quakes", symbol: "dot", source: { unit: "M" } };
  const reading = (changes, h = 8) => replay({ ...points, ...changes }).at(h).readings[0];
  assert.equal(reading({ available: true, coverage: [[0, 12 * hour]] }), "0 events");
  assert.equal(reading({ available: false, coverage: null }), "No coverage in this time range");
  assert.equal(reading({ available: false, visible: false }), "No coverage in this time range");
  assert.equal(reading({ available: true, coverage: null }), "No samples");
  assert.equal(reading({ available: true, visible: false }), "Hidden");
  assert.equal(reading({}), "No samples"); // the weekly Overview
  assert.equal(reading({}, 4), "2 events");
});

test("only a layer without coverage loses its switch", () => {
  const { result } = replay({ ...areas, available: false }, areas);
  const [first, second] = result.controls().match(/<button role="switch"[^>]*>/g);
  assert.match(first, /\bdisabled\b.*aria-checked="false"/);
  assert.doesNotMatch(second, /disabled/);
  assert.match(second, /aria-checked="true"/);
});

test("selecting an outline marks that one until it is cleared", () => {
  const { result, at } = replay(areas);
  const [, b] = at(2.55).shapes;
  assert.equal(result.sample(b.id).row.key, "b");
  result.pick(b.id);
  assert.deepEqual(at(2.55).shapes.map(s => s.picked), [false, true]);
  result.pick(null);
  assert.deepEqual(at(2.55).shapes.map(s => s.picked), [false, false]);
});

test("outline edges are subdivided the short way across the antimeridian", () => {
  const ring = replay(areas).at(2).shapes[0].ring;
  const longitudes = Array.from(ring, p => p[1]);
  assert.ok(ring.length > 3);
  assert.equal(Math.min(...longitudes), 179);
  assert.equal(Math.max(...longitudes), 181);
  const square = [[0, 0], [10, 0], [10, 10], [0, 10]].map(([x, y]) => ({ x, y }));
  assert.ok(context.insideRing(square, 5, 5));
  assert.ok(!context.insideRing(square, 15, 5));
});

test("a 2D outline around a pole closes through it, and one elsewhere is unchanged", () => {
  const ring = context.denseRing([[80, 0], [80, 90], [80, 180], [80, -90]]);
  const flat = context.flatRing(ring);
  // The unwrapped ring runs once around the world. On the plane it needs the polar edge.
  assert.deepEqual(Array.from(flat.slice(-3), p => Array.from(p)), [[80, 360], [85.0511, 360], [85.0511, 0]]);
  const south = context.flatRing(context.denseRing([[-70, 10], [-70, 130], [-70, -110]]));
  assert.deepEqual(Array.from(south.at(-1)), [-85.0511, 10]);
  // Fiji's ring crosses 180 degrees but goes around nothing.
  const fiji = context.denseRing([[-16, 178], [-17, -179], [-19, 179]]);
  assert.equal(context.flatRing(fiji), fiji);
});

test("the edge added around a pole fills the cap but draws no line along a meridian", () => {
  const calls = [];
  const ctx = new Proxy({}, { get: (_, name) => typeof name === "string" && /^(beginPath|moveTo|lineTo|closePath|fill|stroke)$/.test(name)
    ? (...args) => calls.push([name, ...args]) : undefined, set: () => true });
  const ring = [{ x: 0, y: 10 }, { x: 50, y: 10 }, { x: 100, y: 10 }, { x: 100, y: 0 }, { x: 0, y: 0 }];
  context.drawOutline(ctx, { color: "#ffd27a", opacity: 1 }, ring, 3);
  const fill = calls.slice(0, calls.findIndex(([name]) => name === "fill") + 1);
  assert.deepEqual(fill.map(([name]) => name), ["beginPath", "moveTo", "lineTo", "lineTo", "lineTo", "lineTo", "closePath", "fill"]);
  const stroke = calls.slice(fill.length);
  assert.deepEqual(stroke.map(c => c.join()), ["beginPath", "moveTo,0,10", "lineTo,50,10", "lineTo,100,10", "stroke"]);
  // An ordinary outline is stroked closed, as before.
  calls.length = 0;
  context.drawOutline(ctx, { color: "#ffd27a", opacity: 1 }, ring.slice(0, 3));
  assert.deepEqual(calls.map(([name]) => name), ["beginPath", "moveTo", "lineTo", "lineTo", "closePath", "fill", "stroke"]);
});
