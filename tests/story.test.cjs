const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const context = vm.createContext({ number: String, dateLabel: String });
vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/story.js"), "utf8"), context);
const { storyScope, storyAxes } = context;

test("map and comparison use the original indices and peak within a group", () => {
  const rows = [{ value: 10 }, { value: 8 }, { value: 5 }, { value: 9 }];
  const scope = storyScope(rows, { value: 2, indices: [2, 3, 1] });
  assert.deepEqual([...scope.group], [2, 3, 1]);
  assert.equal(scope.peak, 3);
  assert.equal(storyScope(rows, null).peak, 0);
  assert.equal(storyScope(rows, null).visible.length, 4);
});

test("depth increases downward, including shallow negative USGS values", () => {
  const rows = [
    { value: 4, depth_km: -1.95 },
    { value: 3, depth_km: 0 },
    { value: 5, depth_km: 601.711 },
  ];
  const axes = storyAxes({ kind: "earthquake", rows });
  assert.ok(axes.points[0][1] >= 0 && axes.points[0][1] < axes.points[1][1]);
  assert.ok(axes.points[1][1] < axes.points[2][1] && axes.points[2][1] <= 1);
  assert.ok(axes.points[0][0] > axes.points[1][0]);
  assert.match(axes.describe(rows[2]), /601.711 km/);
});

test("older earthquakes use latitude, positive powers use log axes, singletons are finite", () => {
  const source = { variable: "Power", unit: "MW" };
  const rows = [1, 10, 100].map((value, i) => ({ value, lat: i * 90 - 90 }));
  const legacy = storyAxes({ kind: "earthquake", rows, source });
  assert.match(legacy.title, /latitude/);
  assert.equal(legacy.points[1][0], 0.5);
  const thermal = storyAxes({ kind: "fire", rows, source });
  assert.equal(thermal.points[1][1], 0.5);
  assert.equal(thermal.yTick(0), "100");
  const solar = storyAxes({ kind: "space_weather", rows: [{ time: 200, value: 0 }], source });
  assert.ok(solar.points[0].every(Number.isFinite));
  assert.doesNotMatch(solar.title, /log scale/);
});
