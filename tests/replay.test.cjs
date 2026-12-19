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
